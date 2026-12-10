"""
Represent device of home network
"""

import dataclasses
import logging
from enum import Enum
from typing import Final
import threading
from collections import OrderedDict # , deque
from openhems.modules.util import CastUtililty, ConfigurationException
from openhems.modules.persistence import EventDB, EventType
from .feeder import Feeder

CYCLE_HISTORY: Final[int] = 10 # Number of cycle we keep history
logger = logging.getLogger(__name__)

class ConstraintsType(Enum):
	"""
	List of implemented constraints types.
	"""
	MIN_POWER = 1
	MAX_POWER = 2
	MIN_DURATION_ON = 3
	MIN_DURATION_OFF = 4
	MAX_DURATION_ON = 5
	MAX_DURATION_OFF = 6

class ConstraintsException(Exception):
	"""
	Custom constraints exception to be catch by server (notify user).
	"""
	def __init__(self, message, code:ConstraintsType=0):
		self.message = message
		self.code = code

@dataclasses.dataclass
class DurationConstraint:
	"""
	Duration constraint for the appliance.
	"""
	minOn: int
	minOff: int
	maxOn: int
	maxOff: int
	def __init__(self, configuration:dict):
		self.minOn = configuration.get('minDurationOn', None)
		self.minOff = configuration.get('minDurationOff', None)
		self.maxOn = configuration.get('maxDurationOn', None)
		self.maxOff = configuration.get('maxDurationOff', None)

class ApplianceConstraints():
	"""
	Appliance constraints : Constraints to always chek when the appliance is on
	or before switching on/off.
	"""
	def __init__(self, configuration:dict):
		self.minPower = configuration.get('minPower', None)
		self.minPowerDelay = configuration.get('minPowerDelay', None)
		self._minPowerDuration = 0
		self.maxPower = configuration.get('maxPower', None)
		# durations are in seconds
		self.durationConstraint = DurationConstraint(configuration)
		self._duration = 0
		self._isOn = None # Feeder to test if switch is on.
		self.node = None

	def setNode(self, node):
		"""
		Set the parent node
		"""
		self.node = node

	def _order(self, on:bool, reason:str):
		"""
		Order the node to switch on/off, now (Safety), through the arbiter.
		"""
		network = self.node.network
		if network is not None and getattr(network, "arbiter", None) is not None:
			network.arbiter.force(self.node, on, "constraint", reason)
		else:
			self.node.switchOn(on, reason=reason)

	def check(self, time:int) -> bool:
		"""
		:return: max power of the appliance
		"""
		# logger.debug("ApplianceConstraints.check(%s)", self.node.id)
		# TODO : need a warning on HA network.notify()?
		message = f"For node {self.node.name} : "
		self._isOn = self.node.isOn()
		if self._isOn and (self.minPower is not None or self.maxPower is not None):
			logger.debug("Check power constraints for node %s witch is on ", self.node.name)
			currentPower = self.node.getCurrentPower()
			if currentPower is None:
				logger.error("Unable to get currentPower (None) for node %s.", self.node.name)
			else:
				self._checkMinPower(currentPower, time)
				if self.maxPower is not None and currentPower>self.maxPower:
					message += f"Offending maxPower ({self.maxPower}) < currentPower ({currentPower})"
					self._order(False, "Offending maxPower")
					raise ConstraintsException(message, ConstraintsType.MAX_POWER)
		if self._isOn:
			# logger.debug("Check duration constraints for node %s witch is on", self.node.name)
			if self.durationConstraint.maxOn is not None and self._duration>self.durationConstraint.maxOn:
				message += ("Offending maxDurationOn "
					f"({self.durationConstraint.maxOn}) < currentDuration ({self._duration})")
				self._order(False, "Offending maxDurationOn")
				raise ConstraintsException(message, ConstraintsType.MAX_DURATION_ON)
		else:
			# logger.debug("Check duration constraints for node %s witch is off", self.node.name)
			self._minPowerDuration = 0
			if self.durationConstraint.maxOff is not None and self._duration>self.durationConstraint.maxOff:
				message += ("Offending maxDurationOff "
					f"({self.durationConstraint.maxOff}) < currentDuration ({self._duration})")
				self._order(True, "Offending maxDurationOff")
				raise ConstraintsException(message, ConstraintsType.MAX_DURATION_OFF)
		return True

	def _checkMinPower(self, currentPower, time:int):
		"""
		Count time spent under minPower and raise once minPowerDelay is reached.
		The device stays on: switching it off may offend minDurationOn if it is just starting.
		"""
		if self.minPower is None or currentPower>=self.minPower:
			self._minPowerDuration = 0
			return
		self._minPowerDuration += time
		if self.isUnderMinPower():
			# Keep this message constant: NotificationManager uses it to avoid repetitions.
			message = (f"For node {self.node.name} : Offending minPower ({self.minPower}),"
				" device stays on but its remaining time is paused.")
			raise ConstraintsException(message, ConstraintsType.MIN_POWER)
		logger.debug("Current power (%s) < minPower (%s) for %s seconds, need %s seconds for alert",
			currentPower, self.minPower, self._minPowerDuration, self.minPowerDelay)

	def isUnderMinPower(self) -> bool:
		"""
		Return True if power is under minPower for at least minPowerDelay.
		"""
		return (self._minPowerDuration>0
			and (self.minPowerDelay is None or self._minPowerDuration>=self.minPowerDelay))

	def switch(self, on):
		"""
		Check durations constraints and reset durations
		"""
		if self._isOn:
			if (self.durationConstraint.minOn is not None \
				and self._duration<self.durationConstraint.minOn and not on):
				message = ("Offending minDurationOn "
					f"({self.durationConstraint.minOn}) > currentDuration ({self._duration}).")
				raise ConstraintsException(message, ConstraintsType.MIN_DURATION_ON)
		else:
			if (self.durationConstraint.minOff is not None \
					and self._duration<self.durationConstraint.minOff and on):
				message = ("Offending minDurationOff "
					f"({self.durationConstraint.minOff}) > currentDuration ({self._duration}).")
				raise ConstraintsException(message, ConstraintsType.MIN_DURATION_OFF)
		self._isOn = on
		self._duration = 0
		self._minPowerDuration = 0
		return True

	def decrementTime(self, time:int):
		"""
		Decrease time of schedule and return remaining time.
		"""
		self._duration += time
		self.check(time)

	def __str__(self):
		retValue = "ApplianceConstraints("
		sep =""
		if self.minPower is not None:
			retValue += sep+f"minPower={self.minPower}"
			sep=", "
		if self.maxPower is not None:
			retValue += sep+f"maxPower={self.maxPower}"
			sep=", "
		if self.durationConstraint.minOn is not None:
			retValue += sep+f"minDurationOn={self.durationConstraint.minOn}"
			sep=", "
		if self.durationConstraint.minOff is not None:
			retValue += sep+f"minDurationOff={self.durationConstraint.minOff}"
			sep=", "
		if self.durationConstraint.maxOn is not None:
			retValue += sep+f"maxDurationOn={self.durationConstraint.maxOn}"
			sep=", "
		if self.durationConstraint.maxOff is not None:
			retValue += sep+f"maxDurationOff={self.durationConstraint.maxOff}"
			sep=", "
		retValue += ")"
		if self._isOn is not None:
			retValue += f" _isOn={self._isOn}"
		retValue += f" for node={self.node.id}"
		return retValue

class OnNodeManager:
	"""
	Manage node on/off state

	The goal is to detect if the user manually switch on/off
	  the node and to avoid to switch on/off too often.
	"""
	def __init__(self, node, feeder:Feeder):
		self._node = node
		self._isOn:Feeder = feeder
		self._wasOn:bool = False # Used to detect change of state
		self._wasOnCycleId:int = -1

	def getNameId(self):
		"""
		Return node nameId from _isOn feeder
		"""
		return self._isOn.getNameId()

	def getValue(self):
		"""
		Return if node is on or off.
		Detect if .
		"""
		retValue = self._isOn.getValue()
		if retValue!=self._wasOn and self._wasOnCycleId!=self._node.network.getCycleId():
			logger.debug(
				"Node.isOn(%s) = %s witch was not expected : A user manually changed the state.",
				self._node.id, retValue)
			self._wasOn = retValue
			self._wasOnCycleId = self._node.network.getCycleId()
			# pylint: disable=protected-access
			self._node._recordSwitch(retValue, "State changed outside of OpenHEMS", "external")
			if retValue:
				self._node.network.server.registerDecrementTime(self._node, True)
		return retValue

	def setValue(self, value):
		"""
		Set node on or off.
		"""
		self._isOn.setValue(value)

	def switchOn(self, connect:bool):
		"""
		Switch on/off the node.
		"""
		self._wasOn = connect
		self._wasOnCycleId = self._node.network.getCycleId()

class PowerControler:
	"""
	Manage node power control
	"""
	def __init__(self, feeder, values=None, node=None):
		self._feeder:Feeder = feeder
		self._values = values # dict of urrentPower from asked controlled power (level).
		self._node = node
		self._init()

	def getValue(self):
		"""
		Return current wanted controlled power for node with controlable power.
		!!! Warning maybe we don't get power but an abstract value (like power from 0 to 6). !!!
		"""
		value = self._feeder.getValue()
		return value

	def setValue(self, value):
		"""
		Set wanted controlled power for node with controlable power.
		!!! Warning maybe we don't set power but an abstract value. !!!
		"""
		self._feeder.setValue(value)

	def getValues(self):
		"""
		Return possible values for on/off node.
		"""
		return self._values

	def update(self, newValue):
		"""
		Update current wanted controlled power for node with controlable power.
		!!! Warning maybe we don't get power but an abstract value (like power from 0 to 6). !!!
		"""
		value = self.getValue()
		power = self.getValues().get(value)
		if power is None:
			self._values[value] = newValue
		elif newValue!=value: # Choice the most coherent value
			# pylint: disable=protected-access
			linkPrev, linkNext, _ = self._values._OrderedDict__map[value]
			prevValue = self._values[linkPrev[2]]
			nextValue = self._values[linkNext[2]]
			# check that power values are ordered (like control value)
			coherent = prevValue<value<nextValue
			coherentNew = prevValue<newValue<nextValue
			if coherent and coherentNew:
				old = max(value-prevValue, nextValue-value)
				new = max(newValue-prevValue, nextValue-newValue)
				if new<old:
					self._values[value] = newValue
				# else nothing to do, that was the "best"
			elif coherent:
				pass
			elif coherentNew:
				self._values[value] = newValue
			# else: uncoherent values, the error is probably elsewhere
		return value

	def setNode(self, node):
		"""
		Set the parent node
		"""
		self._node = node


	def _init(self):
		"""
		Allow to define controlledPowerValues as
		- {range: [0, 10], step: 2}
		- {0: 0, 1: 100, 2: 400, 3: 1000}
		- [0, 1, 2, 3, 4, 5]
		"""
		if isinstance(self._values, list):
			values = [None for _ in self._values]
			self._values = dict(zip(self._values, values))
		elif isinstance(self._values, dict):
			myrange = None
			step = None
			controlledPowerValues = {}
			for k, v in self._values.items():
				if k=="range":
					myrange=v
				elif k=="step":
					step=v
				else:
					controlledPowerValues[k]=v
			if (myrange is not None or step is not None) \
					or len(controlledPowerValues)==0:
				if step is None:
					step=1
				if myrange is None:
					myrange=[0, self._node.getMaxPower()]
				elif isinstance(myrange, str):
					myrange = CastUtililty.toTypeList(myrange)
				keys = range(myrange[0], myrange[1], step)
				values = [None for _ in keys]
				controlledPowerValues = controlledPowerValues | dict(zip(keys, values))
			self._values = OrderedDict(sorted(controlledPowerValues))

class Node:
	"""
	Represent device of home network
	"""
	MAXNUM_CONTROLED_POWER_VALUES = 256
	def setId(self, haId):
		"""
		Set Home-Assistant id
		"""
		self.name = haId
		self.id = haId.strip().replace(" ", "_")

	def __init__(self, nameId, currentPower, maxPower, *, isOnFeeder:Feeder=None,
			  powerController:PowerControler=None, network=None):
		self.id = ""
		self.setId(nameId)
		self.network = network
		if powerController is not None:
			powerController.setNode(self)
		self._powerController = powerController
		# dict of currentPower from asked controlled power (level).
		self._currentPower:Feeder = currentPower
		self._maxPower:Feeder = maxPower
		self._isOn:OnNodeManager = OnNodeManager(self, isOnFeeder) if isOnFeeder is not None else None
		# To try predict power. Useless today.
		# self._previousPower = deque()
		# Security
		self._isActivate = True # Can inactivate node for security reasons.
		self._constraints = None
		self.lock = threading.Lock() # Used to avoid concurrency pb on schedule and constraints
		try: # Test if currentPower is well configured
			self.getCurrentPower()
		except TypeError as e:
			raise ConfigurationException(str(e)) from e

	def getNameId(self):
		"""
		Return node nameId
		"""
		return self.name

	def getFeeder(self, sourceType):
		"""
		:sourceType: Availables are "isOn", "currentPower"
		"""
		if sourceType=="currentPower":
			return self._currentPower
		return None

	def getTime(self):
		"""
		Get current time
		"""
		return self.network.getTime()

	# def _setCurrentPower(self, currentPower):
	# 	"""
	# 	Set current power.
	# 	"""
	# 	if len(self._previousPower)>=CYCLE_HISTORY:
	# 		self._previousPower.popleft()
	# 	self._previousPower.append(self._currentPower)
	# 	self._currentPower = currentPower

	def getCurrentPower(self):
		"""
		Get current power 
		"""
		currentPower = self._currentPower.getValue()
		if currentPower is None or not isinstance(currentPower, (int, float)):
			errorMsg = (f"Invalid currentPower ({currentPower}) for node '{self.id}'. "
			   "Usual causes are Home-Assistant service is not ready (restart latter),"
			   " or it is a wrong configuration.")
			logger.error(errorMsg)
			raise TypeError(errorMsg)
		if self.isSwitchable() and currentPower!=0 and not self.isOn():
			logger.warning("'%s' is off but current power=%d", self.id, currentPower)
		# logger.debug("Node.getCurrentPower(%s) = %s", self.id, currentPower)
		return currentPower

	def getMaxPower(self):
		""" 
		Get max power in Kwh
		"""
		return self._maxPower.getValue()

	# def _estimateNextPower(self):
	# 	"""
	# 	Estimate what could be the next value of currentPower if there is no change
	#
	# 	This function would like to know if there is a constant
	# 	 growing/decreasing value or a random one or oscilating one...
	# 	:return list[int]: [minValue, bestBet, maxValue]
	# 	"""
	# 	p0 = self._currentPower
	# 	maxi = len(self._previousPower)
	# 	summ = 0
	# 	lastDiff = 0
	# 	maxDiff = 0
	# 	for i in reversed(range(0, maxi)):
	# 		p1 = self._previousPower[i]
	# 		diff = p1-p0
	# 		if i==maxi:
	# 			lastDiff = diff
	# 		maxDiff = max(maxDiff, abs(diff))
	# 		summ += diff
	# 		p0 = p1
	# 	avgDiff = summ/maxi
	# 	if avgDiff>0 and lastDiff>2*avgDiff \
	# 			or avgDiff<0 and lastDiff<2*avgDiff:
	# 		curDiff = lastDiff
	# 	else:
	# 		curDiff = avgDiff
	# 	return [self._currentPower-abs(maxDiff),\
	# 		self._currentPower+curDiff,\
	# 		self._currentPower+abs(maxDiff)]

	def isControlledPower(self):
		"""
			Return true if this Node can be switch on/off.
		"""
		return self._powerController is not None

	def getControlledPowerValues(self):
		"""
		Get a dict matching possible command with possible power.
		"""
		if self._powerController is not None: # Fist call, init values
			return self._powerController.getValues()
		return None


	def getControlledPower(self):
		"""
		Get current wanted controlled power for node with controlable power.
		!!! Warning maybe we don't get power but an abstract value (like power from 0 to 6). !!!
		"""
		if self._powerController is not None:
			newValue = self.getCurrentPower()
			return self._powerController.update(newValue)
		return None

	def setControlledPower(self, power):
		"""
		Set wanted controlled power for node with controlable power.
		!!! Warning maybe we don't set power but an abstract value. !!!
		"""
		if self._powerController is not None:
			return self._powerController.setValue(power)
		return None

	def setActivate(self, value:bool):
		"""
		Used to inhibate node when it is risking over-load electrical network.
		"""
		self._isActivate = value

	def isActivate(self):
		"""
		:return bool: False if node is deactivate due to risk of over-load 
		 electrical network if we switch on it.
		"""
		return self._isActivate

	def isSwitchable(self):
		"""
			Return true if this Node can be switch on/off.
		"""
		return self._isOn is not None

	def isOn(self):
		"""
		Return true if the node is not switchable or is switch on.
		"""
		# print("Node.isOn(",self.id,")")
		if self._isOn is None:
			logger.error("'%s' unable to know if on.", self.id)
			return False
		retValue = self._isOn.getValue()
		return retValue

	def _recordSwitch(self, connect:bool, reason:str=None, source:str=None):
		"""
		Record in history that the device has been switched on/off (Never raise).
		"""
		server = getattr(self.network, "server", None)
		if server is None:
			return
		try:
			if source is None:
				source = server.getSource()
			server.getBDServer().raise_event(EventDB(
				None, server.getTime(), EventType.SWITCH_ON if connect else EventType.SWITCH_OFF,
				self.id, f"SWITCH({'on' if connect else 'off'})", source, reason))
		# History is useful but never vital.
		except Exception as e: # pylint: disable=broad-exception-caught
			logger.debug("Fail to record switch of '%s' : %s", self.id, e)

	def switchOn(self, connect:bool, register:bool=None, reason:str=None) -> bool:
		"""
		May not work if it is impossible (No relay) or if it failed.

		:param reason: Why we switch (Recorded in history, with the strategy who ask).
		return bool: False if fail to switchOn/switchOff
		"""
		if self.isSwitchable() and self._isActivate:
			constraints = self.getConstraints()
			if constraints is not None:
				try:
					constraints.switch(connect)
				except ConstraintsException as e:
					logger.warning("Cancel switch %s '%s' due to constraints : %s",
						"on" if connect else "off", self.id, e.message)
					return not connect
			wasOn = self.isOn()
			turningOn = connect and not wasOn
			if turningOn:
				self.network.getMarginPowerOn() # Compute it before the device is counted as on
			ok = self.network.networkUpdater.switchOn(connect, self)
			if turningOn and ok:
				self.network.reserveMarginPowerOn(self.getMaxPower())
			if ok==connect:
				self._isOn.switchOn(ok)
				if turningOn or (not connect and wasOn):
					self._recordSwitch(connect, reason)
			if ok and register is not None:
				self.network.server.registerDecrementTime(self, register)
			return ok
		logger.warning("Try to switchOn/Off a not switchable device : %s", self.id)
		return connect # Consider node is always on network

	def getConstraints(self):
		"""
		Return schedule
		"""
		return self._constraints

	def setConstraints(self, constraints:ApplianceConstraints):
		"""
		Set constraints to the device.
		"""
		self._constraints = constraints
		if constraints is not None:
			constraints.setNode(self)
		return constraints
