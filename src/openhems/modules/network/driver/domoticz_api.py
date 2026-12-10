#!/usr/bin/env python3
"""
This HomeStateUpdater is based on Domoticz software.
It access to this by the JSON API using URL and user/password (or access token).
Doc : https://wiki.domoticz.com/Domoticz_API/JSON_URL%27s

In the configuration, a device is referenced by it's name (exp: "Water heater")
 or by it's index (exp: "idx:12"). Any other value is considered as a constant.
Need Domoticz 2023.2 or newer.
"""

import re
import time
import json
import requests
from openhems.modules.network import (
	HomeStateUpdater, HomeStateUpdaterException
)
from openhems.modules.network.feeder import Feeder, SourceFeeder, ConstFeeder
from openhems.modules.util.cast_utility import CastUtililty, CastException
from openhems.modules.util.configuration_manager import ConfigurationManager, ConfigurationException

# First number of a value with unit. Exp: "-12.5 Watt", "55%"
REGEXP_NUMBER = re.compile(r"^\s*(-?[0-9]+(?:\.[0-9]+)?)")
# Commands used by notify() : Do not notify their errors (infinite loop).
NOTIFY_COMMANDS = ["sendnotification", "addlogmessage"]

class DomoticzAPI(HomeStateUpdater):
	"""
	This HomeStateUpdater is based on Domoticz software.
	It access to this by the JSON API using URL and user/password (or access token).

	Other home automation software which could be supported:
	* Jeedom/Nextdom : PHP implementation
	https://doc.jeedom.com/fr_FR/core/4.2/api_http

	* OpenHAB : Java implementation
	https://www.openhab.org/docs/configuration/restdocs.html
	"""
	def __init__(self, conf:ConfigurationManager) -> None:
		super().__init__(conf)
		url = conf.get("api.url").rstrip("/")
		self.apiUrl = url.removesuffix("/json.htm") + "/json.htm"
		# Without user/password nor token, Domoticz must trust our network.
		self.username = conf.get("api.username")
		self.password = conf.get("api.password")
		self.token = conf.get("api.long_lived_token")
		self.cachedIds = {}
		# Time to sleep after wrong Domoticz call
		self.sleepDurationOnerror = 2
		self.network = None
		self.devices = {} # idx => device
		self.names = {} # name => list of idx

	def initNetwork(self, network):
		"""
		Get all devices known by Domoticz
		"""
		self.devices = self._getAllDevices()
		self.names = {}
		for idx, device in self.devices.items():
			self.names.setdefault(device.get("Name"), []).append(idx)
		self.network = network

	def _getAllDevices(self) -> dict:
		"""
		Return all used devices, indexed by idx.
		"""
		response = self.callAPI("getdevices",
			{"filter": "all", "used": "true", "displayhidden": "1"})
		if response.get("status") != "OK":
			raise ConfigurationException(
				"Fail get devices of Domoticz. "
				"Check the Domoticz server is up and check 'Api' tab's parameters."
			)
		return {str(device["idx"]): device for device in response.get("result", [])}

	def _getIdx(self, nameid):
		"""
		Return the idx of a device from it's name or "idx:<number>".
		Return None if there is no such device.
		"""
		if nameid.startswith("idx:"):
			idx = nameid[len("idx:"):].strip()
			if idx not in self.devices:
				raise ConfigurationException(f"No used Domoticz device with '{nameid}'.")
			return idx
		matches = self.names.get(nameid, [])
		if len(matches)>1:
			# Never guess : we could switch the wrong device.
			raise ConfigurationException(
				f"Many Domoticz devices are named '{nameid}', use one of : "
				+", ".join("idx:"+idx for idx in matches))
		return matches[0] if matches else None

	def getFeeder(self, value,
			   *, expectedType=None, defaultValue=None, nameid="", node=None
			   ) -> Feeder:
		"""
		Return a feeder considering
		 if the "value" can be a Domoticz device name or "idx:<number>".
		 Otherwise, it consider it as constant.
		"""
		del nameid, node
		feeder = None
		if value is not None:
			if isinstance(value, str) and self._getIdx(value) is not None:
				self.logger.debug("SourceFeeder(%s)", value)
				feeder = SourceFeeder(value, self, expectedType)
			else:
				if expectedType=="bool" and isinstance(value, str):
					# Any string is a valid bool: a typo would be silently considered as "off".
					raise ConfigurationException(f"Unknown Domoticz device '{value}'.")
				feeder = ConstFeeder(value, None, expectedType)
		elif defaultValue is not None:
			feeder = ConstFeeder(defaultValue, None, expectedType)
		return feeder

	def registerEntity(self, nameid, typename):
		"""
		Register a Domoticz device for the cache.
		"""
		if self.cachedIds.get(nameid, None) is None:
			self.cachedIds[nameid] = [None, typename]

	@staticmethod
	def _readValue(device, typename):
		"""
		Extract from a Domoticz device the value according to the expected type.
		Domoticz return values with units, and not always on the same key.
		"""
		# Switches are never considered in timeout by Domoticz
		if device.get("HaveTimeout"):
			raise CastException("'unavailable' (sensor timeout)", CastException.UNAVAILABLE)
		data = device.get("Data")
		if typename=="bool":
			state = str(device.get("Status", data))
			if state.lower().startswith("set level"): # Dimmer which is on
				return True
			return CastUtililty.toTypeBool(state)
		if typename not in ["int", "float"]:
			return CastUtililty.toType(typename, data)
		usage = str(device.get("Usage", ""))
		if usage=="Invalid":
			raise CastException("'unavailable' (invalid usage)", CastException.UNAVAILABLE)
		if usage.endswith("Watt"):
			# Instant power: For energy meters, "Data" is the total energy.
			# P1 Smart Meter also give the power returned to the grid.
			value = (DomoticzAPI._toNumber(usage)
				- DomoticzAPI._toNumber(device.get("UsageDeliv", "0")))
		elif "Temp" in device:
			value = DomoticzAPI._toNumber(device["Temp"])
		else:
			value = DomoticzAPI._toNumber(data)
		return CastUtililty.toType(typename, value)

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
				"Domoticz device '"+nameid+"' : "+e.message, e.defaultValue
			) from e

	def _getDevice(self, nameid) -> dict:
		"""
		Return the current state of one device.
		"""
		idx = self._getIdx(nameid)
		if idx is not None:
			response = self.callAPI("getdevices", {"rid": idx})
			if response.get("status") == "OK" and response.get("result"):
				return response["result"][0]
		raise HomeStateUpdaterException(f"Unable to get Domoticz device '{nameid}'.")

	def getEntityValue(self, entityId):
		"""
		Return a device value from its name or "idx:<number>"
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
			self.logger.warning("DomoticzAPI.updateNetwork() : "
				"No entities to update.")
			return True
		devices = self._getAllDevices()
		for nameid, cache in self.cachedIds.items():
			device = devices.get(self._getIdx(nameid))
			if device is None:
				raise HomeStateUpdaterException(f"Domoticz device '{nameid}' disappeared.")
			cache[0] = self._toValue(nameid, device, cache[1])
			self.logger.info("DomoticzAPI.updateNetwork(%s) = %s", nameid, cache[0])
		return True

	def listComponents(self):
		"""
		Return Domoticz devices names list (Used by the configuration assistant).
		Homonyms are returned as "idx:<number>".
		"""
		devices = self._getAllDevices()
		names = [device.get("Name") for device in devices.values()]
		return [
			device.get("Name") if names.count(device.get("Name"))==1 else "idx:"+idx
			for idx, device in devices.items()
		]

	def switchOn(self, isOn, node):
		"""
		return: True if the switch is after on, False else
		"""
		rIsOn = node.isOn()
		if isOn!=rIsOn and node.isSwitchable():
			self.logger.debug("switchOn(%s, %s)", isOn, node)
			expectStr = "On" if isOn else "Off"
			# pylint: disable=protected-access
			nameid = node._isOn.getNameId() # (Should do in an other way?)
			response = self.callAPI("switchlight",
				{"idx": self._getIdx(nameid), "switchcmd": expectStr})
			if response.get("status") != "OK":
				self.logger.warning("Fail to switch %s '%s' : %s",
					expectStr, nameid, response.get("message", ""))
				return not isOn
			return isOn
		return rIsOn

	def notify(self, message):
		"""
		Send a notification to Domoticz. The end-user will see it.
		"""
		title = "Notification from OpenHEMS."
		try:
			# Always visible on Domoticz log.
			self.callAPI("addlogmessage", {"message": title+" "+message})
			# Sent to notification systems enabled on Domoticz (mail, mobile...)
			self.callAPI("sendnotification", {"subject": title, "body": message})
		except HomeStateUpdaterException as e:
			self.logger.error("Fail to notify : %s", e.message)

	def getValue(self, entityId, key="Data"):
		"""
		Return a raw device attribute from its name or "idx:<number>"
		"""
		return self._getDevice(entityId).get(key, None)

	def callAPI(self, command: str, params:dict=None) -> dict:
		"""
		Call Domoticz JSON API. Return {} if it fail.
		"""
		params = {"type": "command", "param": command, **(params or {})}
		headers = {}
		auth = None
		if self.username:
			auth = (self.username, self.password or "")
		elif self.token:
			headers["Authorization"] = "Bearer " + self.token
		self.logger.debug("callAPI(%s)", params)
		try:
			response = requests.get(self.apiUrl, params=params,
				headers=headers, auth=auth, timeout=5 if command=="getdevices" else 15)
		except (requests.exceptions.ReadTimeout,
				requests.exceptions.ConnectTimeout,
				requests.exceptions.ConnectionError) as error:
			msg = ("Unable to access Domoticz instance, check URL "
				f": {self.apiUrl} ({command}) : {error}")
			self.logger.error(msg)
			raise HomeStateUpdaterException(msg) from error
		if response.status_code!=200:
			errCodeMsg = {
				401 : "Unable to access Domoticz instance, check username/password or token",
				403 : "Access forbidden by Domoticz, check the rights of the user",
				404 : "Invalid URL"
			}
			errMsg = errCodeMsg.get(response.status_code, "Request Get Error")
			errMsg = f"{errMsg} ({self.apiUrl}, {command}) : status_code={response.status_code}"
			self.logger.error(errMsg)
			# Maybe is the server overload,
			# overwise it's better to slow down to avoid useless
			# infinite loop on errors.
			time.sleep(self.sleepDurationOnerror)
			self.sleepDurationOnerror = min(self.sleepDurationOnerror*2, 64)
			if command not in NOTIFY_COMMANDS:
				self.notify("Error callAPI() : "+errMsg)
			return {}
		self.sleepDurationOnerror = max(self.sleepDurationOnerror/2, 1)
		try:  # Sometimes when there are connection problems we need to catch empty retrieved json
			return response.json()
		except (json.decoder.JSONDecodeError, requests.exceptions.JSONDecodeError):
			self.logger.error("Fail parse response '%s'", response)
			return {}
