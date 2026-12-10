#!/usr/bin/env python3
"""
Common part of HomeStateUpdater which poll a home automation server
 where devices have a numeric id and a name (Domoticz, Jeedom).
"""

import re
import time
from openhems.modules.network import (
	HomeStateUpdater, HomeStateUpdaterException
)
from openhems.modules.network.feeder import Feeder, SourceFeeder, ConstFeeder
from openhems.modules.util.cast_utility import CastException
from openhems.modules.util.configuration_manager import ConfigurationManager, ConfigurationException

# First number of a value with unit. Exp: "-12.5 Watt", "55%"
REGEXP_NUMBER = re.compile(r"^\s*(-?[0-9]+(?:\.[0-9]+)?)")

class PollingAPI(HomeStateUpdater):
	"""
	Abstract class: Sub-classes should implement
	 _find(), _fetchAll(), _fetchOne(), _readValue(), _sendSwitch(), notify() and listComponents().
	"""
	# Name of the home automation software, for messages.
	SOFTWARE = ""

	def __init__(self, conf:ConfigurationManager) -> None:
		super().__init__(conf)
		self.cachedIds = {}
		# Time to sleep after wrong call
		self.sleepDurationOnerror = 2

	def _find(self, nameid:str):
		"""
		Return the id of the device referenced by nameid, None if there is no such device.
		"""
		raise NotImplementedError

	def _fetchAll(self) -> dict:
		"""
		Return all devices, indexed by id.
		"""
		raise NotImplementedError

	def _fetchOne(self, deviceId):
		"""
		Return one device, None if it fail.
		"""
		raise NotImplementedError

	def _readValue(self, device, typename):
		"""
		Extract from a device the value according to the expected type.
		Raise CastException if it is impossible.
		"""
		raise NotImplementedError

	def _sendSwitch(self, nameid:str, isOn:bool) -> bool:
		"""
		Order to switch on/off, return True on success.
		"""
		raise NotImplementedError

	def _checkSwitch(self, deviceId, nameid:str):
		"""
		Can be overiden to raise ConfigurationException if the device can't be switched.
		"""

	def getFeeder(self, value,
			   *, expectedType=None, defaultValue=None, nameid="", node=None
			   ) -> Feeder:
		"""
		Return a feeder considering
		 if the "value" can reference a device.
		 Otherwise, it consider it as constant.
		"""
		del nameid, node
		feeder = None
		if value is not None:
			deviceId = self._find(value) if isinstance(value, str) else None
			if deviceId is not None:
				if expectedType=="bool": # The "isOn" of a switch
					self._checkSwitch(deviceId, value)
				self.logger.debug("SourceFeeder(%s)", value)
				feeder = SourceFeeder(value, self, expectedType)
			else:
				if expectedType=="bool" and isinstance(value, str):
					# Any string is a valid bool: a typo would be silently considered as "off".
					raise ConfigurationException(f"Unknown {self.SOFTWARE} device '{value}'.")
				feeder = ConstFeeder(value, None, expectedType)
		elif defaultValue is not None:
			feeder = ConstFeeder(defaultValue, None, expectedType)
		return feeder

	def registerEntity(self, nameid, typename):
		"""
		Register a device for the cache.
		"""
		if self.cachedIds.get(nameid, None) is None:
			self.cachedIds[nameid] = [None, typename]

	@staticmethod
	def _toNumber(value) -> float:
		"""
		Convert a value with an optional unit to a number.
		"""
		match = REGEXP_NUMBER.match(str(value))
		if match is None:
			raise CastException(f"No number in value '{value}'", 0)
		return float(match[1])

	def _toValue(self, nameid, device, typename):
		"""
		Same as _readValue() but raise HomeStateUpdaterException.
		"""
		try:
			return self._readValue(device, typename)
		except CastException as e:
			raise HomeStateUpdaterException(
				f"{self.SOFTWARE} device '{nameid}' : {e.message}", e.defaultValue
			) from e

	def _getDevice(self, nameid):
		"""
		Return the current state of one device.
		"""
		deviceId = self._find(nameid)
		device = None if deviceId is None else self._fetchOne(deviceId)
		if device is None:
			raise HomeStateUpdaterException(f"Unable to get {self.SOFTWARE} device '{nameid}'.")
		return device

	def getEntityValue(self, entityId):
		"""
		Return a device value from its name or id
		 (Without cache and not limited to a pre-selected devices)
		"""
		entity = self.cachedIds.get(entityId, None)
		if entity is not None and entity[0] is not None:
			return entity[0]
		typename = entity[1] if entity is not None else None
		return self._toValue(entityId, self._getDevice(entityId), typename)

	def updateNetwork(self, cycleDuration:int=30, now=None):
		"""
		Update network, but as we ever know it's architecture,
		 we just have to update few values.
		"""
		super().updateNetwork(cycleDuration, now)
		if len(self.cachedIds) == 0:
			self.logger.warning("%sAPI.updateNetwork() : No entities to update.", self.SOFTWARE)
			return True
		devices = self._fetchAll()
		for nameid, cache in self.cachedIds.items():
			device = devices.get(self._find(nameid))
			if device is None:
				raise HomeStateUpdaterException(f"{self.SOFTWARE} device '{nameid}' disappeared.")
			cache[0] = self._toValue(nameid, device, cache[1])
			self.logger.info("%sAPI.updateNetwork(%s) = %s", self.SOFTWARE, nameid, cache[0])
		return True

	def switchOn(self, isOn, node):
		"""
		return: True if the switch is after on, False else
		"""
		rIsOn = node.isOn()
		if isOn!=rIsOn and node.isSwitchable():
			self.logger.debug("switchOn(%s, %s)", isOn, node)
			# pylint: disable=protected-access
			nameid = node._isOn.getNameId() # (Should do in an other way?)
			return isOn if self._sendSwitch(nameid, isOn) else (not isOn)
		return rIsOn

	def _slowDown(self):
		"""
		To call after an error: Maybe is the server overload,
		 overwise it's better to slow down to avoid useless infinite loop on errors.
		"""
		time.sleep(self.sleepDurationOnerror)
		self.sleepDurationOnerror = min(self.sleepDurationOnerror*2, 64)

	def _speedUp(self):
		"""
		To call after a success.
		"""
		self.sleepDurationOnerror = max(self.sleepDurationOnerror/2, 1)
