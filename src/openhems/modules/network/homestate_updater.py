"""
This module aim to abstract home network of connected devices.
It is used to know devices and to switch on/off them.
"""

from typing import Final
import logging
import re
import time
from openhems.modules.util import (
	ConfigurationManager, ConfigurationException,
	CastException, CastUtililty, HoursRanges
)
from .node import ApplianceConstraints
from .outnode import (
	OutNode, Switch
)
from .feedback_switch import FeedbackSwitch
from .inoutnode import (
	PublicPowerGrid, SolarPanel, Battery
)
from .feeder import Feeder, SourceFeeder, ConstFeeder

POWER_MARGIN: Final[int] = 10 # Margin of power consumption for security
# First number of a value with unit. Exp: "-12.5 Watt", "55%"
REGEXP_NUMBER = re.compile(r"^\s*(-?[0-9]+(?:\.[0-9]+)?)")

class HomeStateUpdaterException(Exception):
	"""
	Custom Configuration exception.
	"""
	def __init__(self, message, code=0):
		self.message = message
		self.code = code

class HomeStateUpdater:
	"""
	This is an abstract class to update Network
	 ignoring the real source of the update.
	It poll a home automation server (Home-Assistant, Domoticz, Jeedom).

	Sub-classes should implement
	 _fetchAll(), _fetchOne(), _readValue(), _sendSwitch(), notify() and listComponents().
	"""
	# Name of the home automation software, for messages.
	SOFTWARE = ""
	# Key of the value on a device.
	VALUE_KEY = ""

	def __init__(self, conf:ConfigurationManager) -> None:
		self.cachedIds = {}
		self.logger = logging.getLogger(__name__)
		self.network = None
		self.conf = conf
		self.tmp = None # Used to avoid method argument repeated.
		self.warningMessages = []
		# Time to sleep after wrong call
		self.sleepDurationOnerror = 2

	def getCycleId(self):
		"""
		Return the refresh Id of the network.
		"""
		return self.network.getCycleId()

	def notify(self, message):
		"""
		A function witch notify the Network,
		 this should be seen easily by the end user.
		"""
		self.logger.info(message)

	def initNetwork(self, network):
		"""
		Can be overiden by sub-class if neeeded.
		This function is called to initialyze network.
		"""
		self.network = network

	def listComponents(self):
		"""
		Return the list of components (Used by the configuration assistant).
		"""
		self.logger.error("listComponents() should be implemented in sub-class.")
		raise NotImplementedError("listComponents() should be implemented in sub-class.")

	def _find(self, nameid:str):
		"""
		Return the id of the device referenced by nameid, None if there is no such device.
		By default, the name is the id.
		"""
		return nameid

	def _isDevice(self, value:str) -> bool:
		"""
		Return True if a configuration value reference a device, else it is a constant.
		"""
		return self._find(value) is not None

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
			if isinstance(value, str) and self._isDevice(value):
				if expectedType=="bool": # The "isOn" of a switch
					self._checkSwitch(self._find(value), value)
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

	def getValue(self, entityId, key=None):
		"""
		Return a raw device attribute (Without cache), VALUE_KEY by default.
		"""
		return self._getDevice(entityId).get(key or self.VALUE_KEY, None)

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
		del cycleDuration, now
		if len(self.cachedIds) == 0:
			self.logger.warning("%sAPI.updateNetwork() : No entities to update.", self.SOFTWARE)
			return True
		devices = self._fetchAll()
		for nameid, cache in self.cachedIds.items():
			device = devices.get(self._find(nameid))
			if device is None:
				# Forget the stale value: it will fail on next use, without blocking other devices.
				self.logger.error("%s device '%s' not found.", self.SOFTWARE, nameid)
				cache[0] = None
				continue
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

	def getPublicPowerGrid(self, nameid, nodeConf):
		"""
		Return a PublicPowerGrid according nodeConf 
		"""
		self.tmp = "publicpowergrid"
		currentPower = self._getFeeder(nodeConf, "currentPower", "int")
		marginPower = self._getFeeder(nodeConf, "marginPower", "int")
		maxPower = self._getFeeder(nodeConf, "maxPower", "int")
		minPower = self._getFeeder(nodeConf, "minPower", "int")
		contract = nodeConf.get("contract")
		# print("getPublicPowerGrid() : marginPower=", marginPower, nodeConf)
		node = PublicPowerGrid(nameid, currentPower=currentPower, maxPower=maxPower,
				minPower=minPower, marginPower=marginPower,
				contract=contract, networkUpdater=self)
		# self.logger.info(node)
		return node

	def getSolarPanel(self, nameid, nodeConf):
		"""
		Return a SolarPanel according nodeConf 
		"""
		self.tmp = "solarpanel"
		currentPower = self._getFeeder(nodeConf, "currentPower", "int")
		marginPower = self._getFeeder(nodeConf, "marginPower", "int")
		maxPower = self._getFeeder(nodeConf, "maxPower", "int")
		moduleModel = self._getFeeder(nodeConf, "moduleModel", "str")
		inverterModel = self._getFeeder(nodeConf, "inverterModel", "str")
		tilt = self._getFeeder(nodeConf, "tilt", "float")
		azimuth = self._getFeeder(nodeConf, "azimuth", "int")
		modulesPerString = self._getFeeder(nodeConf, "modulesPerString", "int")
		stringsPerInverter = self._getFeeder(nodeConf, "stringsPerInverter", "int")
		node = SolarPanel(nameid, currentPower, maxPower,
			moduleModel=moduleModel, inverterModel=inverterModel,
			tilt=tilt, azimuth=azimuth,
			modulesPerString=modulesPerString,
			stringsPerInverter=stringsPerInverter, marginPower=marginPower)
		# self.logger.info(str(node))
		return node

	def getBattery(self, nameid, nodeConf):
		"""
		Return a Battery according nodeConf 
		"""
		self.tmp = "battery"
		currentPower = self._getFeeder(nodeConf, "currentPower", "int")
		capacity = self._getFeeder(nodeConf, "capacity", "int")
		currentLevel = self._getFeeder(nodeConf, "currentLevel", "float")
		lowLevel = self._getFeeder(nodeConf, "lowLevel", "float")
		targetLevel = self._getFeeder(nodeConf, "targetLevel", "float")
		highLevel = self._getFeeder(nodeConf, "highLevel", "float")
		efficiencyIn = self._getFeeder(nodeConf, "efficiencyIn", "float")
		maxPowerIn = self._getFeeder(nodeConf, "maxPowerIn", "int")
		maxPowerOut = self._getFeeder(nodeConf, "maxPowerOut", "int")
		efficiencyOut = self._getFeeder(nodeConf, "efficiencyOut", "float")
		node = Battery(nameid, capacity, currentPower,
			maxPowerOut=maxPowerOut, maxPowerIn=maxPowerIn,
			currentLevel=currentLevel, lowLevel=lowLevel, highLevel=highLevel,
			targetLevel=targetLevel,
			efficiencyIn=efficiencyIn, efficiencyOut=efficiencyOut)
		# self.logger.info(node)
		return node

	def _getFeeder(self, conf, key, expectedType=None, node=None) -> Feeder:
		"""
		Return a feeder, search in configuration for default value if not set. 
		"""
		value = conf.get(key)
		if value is None\
			or value=='': # Like None but for not mandatory fields.
			value = self.conf.get( "default.node."+self.tmp+"."+key)
		try:
			feeder = self.getFeeder(value, expectedType=expectedType, nameid=self.tmp+"."+key, node=node)
		except ValueError as e:
			raise ConfigurationException(
				"Impossible to convert "+key+" = '"+value
				+"' to type "+expectedType
				+" for node '"+self.tmp+"'", 0
			) from e
		if feeder is None:
			msg = "Argument '"+key+"' is required for node '"+self.tmp+"'"
			self.logger.critical(msg)
			raise ConfigurationException(msg)
		return feeder

	def getNodes(self, networkConf):
		"""
		Initialyze network according to it's configuration.
		"""
		# print("HomestateUpdater._getNodes()")
		i = 0
		for e in networkConf:
			# print("Node: ",e)
			try:
				classname = e.get("class", "unspecified").lower()
				node = None
				nameid = e.get("id", f"node_{i}")
				i += 1
				if classname == "switch":
					node = node = self.getSwitch(nameid, e)
				elif classname == "publicpowergrid":
					node = self.getPublicPowerGrid(nameid, e)
				elif classname == "solarpanel":
					node = self.getSolarPanel(nameid, e)
				elif classname == "battery":
					node = self.getBattery(nameid, e)
				else:
					msg = f"HomeStateUpdater.getNodes : Unknown classname '{classname}'"
					self.logger.critical(msg)
					raise ConfigurationException(msg)
				self.network.addNode(node)
			except (ConfigurationException, CastException, HomeStateUpdaterException) as e:
				msg = f"Impossible to load {classname}({nameid}) due to "+str(e)
				self.logger.error(msg)
				self.warningMessages.append(msg)

	def _getFeedbackSwitch(self, node:Switch, nodeConf):
		"""
		Return a FeedbackSwitch if configured in nodeConf.
		"""
		sensor = nodeConf.get("sensor")
		if sensor is not None and sensor!='':
			sensor = self._getFeeder(nodeConf, "sensor", "int")
			target = nodeConf.get("target", None)
			direction = FeedbackSwitch.Direction.UP
			if target is not None:
				if isinstance(target, list) and len(target)==2 and isinstance(target[0], (int, float)):
					# case min/max couple : Exp: [16, 23]
					minmax = FeedbackSwitch.MinMax(target[0], target[1], direction)
					target = HoursRanges(hoursRangesList=[], outRangeCost=minmax)
				elif isinstance(target, (int, float)):
					# case target value : Exp: 16
					target = HoursRanges(hoursRangesList=[], outRangeCost=target)
				else:
					# case complex : [["16h-23h", 15], ["23h-16h", [16, 18]]]
					target = HoursRanges(target)
			node = FeedbackSwitch(node, sensorFeeder=sensor, targeter=target,
					direction=direction)
		return node

	def getSwitch(self, nameid, nodeConf):
		"""
		Return a Node representing a switch
		 according to it's YAML configuration.
		"""
		self.tmp = "switch"
		currentPower = self._getFeeder(nodeConf, "currentPower", "int")
		maxPower = self._getFeeder(nodeConf, "maxPower", "int")
		nbCycleWithoutPowerForOff = CastUtililty.toTypeInt(nodeConf.get("nbCycleWithoutPowerForOff", 1))
		node = OutNode(nameid, currentPower, maxPower, network=self.network
				, nbCycleWithoutPowerForOff=nbCycleWithoutPowerForOff)
		isOn = nodeConf.get("isOn")
		if isOn is not None and isOn!='':
			isOn = self._getFeeder(nodeConf, "isOn", "bool", node=node)
			priority = nodeConf.get("priority", 50)
			strategyId = nodeConf.get("strategy", None)
			if strategyId is None:
				strategyId = self.network.getDefaultStrategy().id
			node = Switch(node, isOn, strategyId=strategyId, priority=priority)
			node = self._getFeedbackSwitch(node, nodeConf)
			condition = nodeConf.get('condition', None)
			if condition is not None:
				node.setCondition(condition)
			constraints = nodeConf.get("constraints", None)
			if constraints is not None:
				constraints = ApplianceConstraints(constraints)
				node.setConstraints(constraints)
		# self.logger.info(node)
		return node
