"""
Represent device of home network
"""

import dataclasses
import logging
from enum import Enum
from typing import Final
import threading
from collections import OrderedDict # , deque
from openhems.modules.util import CastUtililty, ConfigurationException, OpenHEMSException, \
	RECOVERABLE_ERRORS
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

class ConstraintsException(OpenHEMSException):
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
	min_on: int
	min_off: int
	max_on: int
	max_off: int
	def __init__(self, configuration:dict):
		self.min_on = configuration.get('minDurationOn', None)
		self.min_off = configuration.get('minDurationOff', None)
		self.max_on = configuration.get('maxDurationOn', None)
		self.max_off = configuration.get('maxDurationOff', None)

class ApplianceConstraints():
	"""
	Appliance constraints : Constraints to always chek when the appliance is on
	or before switching on/off.
	"""
	def __init__(self, configuration:dict):
		self.min_power = configuration.get('minPower', None)
		self.min_power_delay = configuration.get('minPowerDelay', None)
		self._min_power_duration = 0
		self.max_power = configuration.get('maxPower', None)
		# durations are in seconds
		self.duration_constraint = DurationConstraint(configuration)
		self._duration = 0
		self._is_on = None # Feeder to test if switch is on.
		self.node = None

	def set_node(self, node):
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
			self.node.switch_on(on, reason=reason)

	def check(self, time:int) -> bool:
		"""
		:return: max power of the appliance
		"""
		# logger.debug("ApplianceConstraints.check(%s)", self.node.id)
		# TODO : need a warning on HA network.notify()?
		message = f"For node {self.node.name} : "
		self._is_on = self.node.is_on()
		if self._is_on and (self.min_power is not None or self.max_power is not None):
			logger.debug("Check power constraints for node %s witch is on ", self.node.name)
			current_power = self.node.get_current_power()
			if current_power is None:
				logger.error("Unable to get currentPower (None) for node %s.", self.node.name)
			else:
				self._check_min_power(current_power, time)
				if self.max_power is not None and current_power>self.max_power:
					message += f"Offending maxPower ({self.max_power}) < currentPower ({current_power})"
					self._order(False, "Offending maxPower")
					raise ConstraintsException(message, ConstraintsType.MAX_POWER)
		if self._is_on:
			# logger.debug("Check duration constraints for node %s witch is on", self.node.name)
			if (self.duration_constraint.max_on is not None
				and self._duration>self.duration_constraint.max_on):
				message += ("Offending maxDurationOn "
					f"({self.duration_constraint.max_on}) < currentDuration ({self._duration})")
				self._order(False, "Offending maxDurationOn")
				raise ConstraintsException(message, ConstraintsType.MAX_DURATION_ON)
		else:
			# logger.debug("Check duration constraints for node %s witch is off", self.node.name)
			self._min_power_duration = 0
			if (self.duration_constraint.max_off is not None
				and self._duration>self.duration_constraint.max_off):
				message += ("Offending maxDurationOff "
					f"({self.duration_constraint.max_off}) < currentDuration ({self._duration})")
				self._order(True, "Offending maxDurationOff")
				raise ConstraintsException(message, ConstraintsType.MAX_DURATION_OFF)
		return True

	def _check_min_power(self, current_power, time:int):
		"""
		Count time spent under minPower and raise once minPowerDelay is reached.
		The device stays on: switching it off may offend minDurationOn if it is just starting.
		"""
		if self.min_power is None or current_power>=self.min_power:
			self._min_power_duration = 0
			return
		self._min_power_duration += time
		if self.is_under_min_power():
			# Keep this message constant: NotificationManager uses it to avoid repetitions.
			message = (f"For node {self.node.name} : Offending minPower ({self.min_power}),"
				" device stays on but its remaining time is paused.")
			raise ConstraintsException(message, ConstraintsType.MIN_POWER)
		logger.debug("Current power (%s) < minPower (%s) for %s seconds, need %s seconds for alert",
			current_power, self.min_power, self._min_power_duration, self.min_power_delay)

	def is_under_min_power(self) -> bool:
		"""
		Return True if power is under minPower for at least minPowerDelay.
		"""
		return (self._min_power_duration>0
			and (self.min_power_delay is None or self._min_power_duration>=self.min_power_delay))

	def switch(self, on):
		"""
		Check durations constraints and reset durations
		"""
		if self._is_on:
			if (self.duration_constraint.min_on is not None \
				and self._duration<self.duration_constraint.min_on and not on):
				message = ("Offending minDurationOn "
					f"({self.duration_constraint.min_on}) > currentDuration ({self._duration}).")
				raise ConstraintsException(message, ConstraintsType.MIN_DURATION_ON)
		else:
			if (self.duration_constraint.min_off is not None \
					and self._duration<self.duration_constraint.min_off and on):
				message = ("Offending minDurationOff "
					f"({self.duration_constraint.min_off}) > currentDuration ({self._duration}).")
				raise ConstraintsException(message, ConstraintsType.MIN_DURATION_OFF)
		self._is_on = on
		self._duration = 0
		self._min_power_duration = 0
		return True

	def decrement_time(self, time:int):
		"""
		Decrease time of schedule and return remaining time.
		"""
		self._duration += time
		self.check(time)

	def __str__(self):
		ret_value = "ApplianceConstraints("
		sep =""
		if self.min_power is not None:
			ret_value += sep+f"minPower={self.min_power}"
			sep=", "
		if self.max_power is not None:
			ret_value += sep+f"maxPower={self.max_power}"
			sep=", "
		if self.duration_constraint.min_on is not None:
			ret_value += sep+f"minDurationOn={self.duration_constraint.min_on}"
			sep=", "
		if self.duration_constraint.min_off is not None:
			ret_value += sep+f"minDurationOff={self.duration_constraint.min_off}"
			sep=", "
		if self.duration_constraint.max_on is not None:
			ret_value += sep+f"maxDurationOn={self.duration_constraint.max_on}"
			sep=", "
		if self.duration_constraint.max_off is not None:
			ret_value += sep+f"maxDurationOff={self.duration_constraint.max_off}"
			sep=", "
		ret_value += ")"
		if self._is_on is not None:
			ret_value += f" _isOn={self._is_on}"
		ret_value += f" for node={self.node.id}"
		return ret_value

class OnNodeManager:
	"""
	Manage node on/off state

	The goal is to detect if the user manually switch on/off
	  the node and to avoid to switch on/off too often.
	"""
	def __init__(self, node, feeder:Feeder):
		self._node = node
		self._is_on:Feeder = feeder
		self._was_on:bool = False # Used to detect change of state
		self._was_on_cycle_id:int = -1

	def get_name_id(self):
		"""
		Return node nameId from _isOn feeder
		"""
		return self._is_on.get_name_id()

	def get_value(self):
		"""
		Return if node is on or off.
		Detect if .
		"""
		ret_value = self._is_on.get_value()
		if ret_value!=self._was_on and self._was_on_cycle_id!=self._node.network.get_cycle_id():
			logger.debug(
				"Node.isOn(%s) = %s witch was not expected : A user manually changed the state.",
				self._node.id, ret_value)
			self._was_on = ret_value
			self._was_on_cycle_id = self._node.network.get_cycle_id()
			self._node.record_switch(ret_value, "State changed outside of OpenHEMS", "external")
			if ret_value:
				self._node.network.server.register_decrement_time(self._node, True)
		return ret_value

	def set_value(self, value):
		"""
		Set node on or off.
		"""
		self._is_on.set_value(value)

	def switch_on(self, connect:bool):
		"""
		Switch on/off the node.
		"""
		self._was_on = connect
		self._was_on_cycle_id = self._node.network.get_cycle_id()

class PowerControler:
	"""
	Manage node power control
	"""
	def __init__(self, feeder, values=None, node=None):
		self._feeder:Feeder = feeder
		self._values = values # dict of urrentPower from asked controlled power (level).
		self._node = node
		self._init()

	def get_value(self):
		"""
		Return current wanted controlled power for node with controlable power.
		!!! Warning maybe we don't get power but an abstract value (like power from 0 to 6). !!!
		"""
		value = self._feeder.get_value()
		return value

	def set_value(self, value):
		"""
		Set wanted controlled power for node with controlable power.
		!!! Warning maybe we don't set power but an abstract value. !!!
		"""
		self._feeder.set_value(value)

	def get_values(self):
		"""
		Return possible values for on/off node.
		"""
		return self._values

	def update(self, new_value):
		"""
		Update current wanted controlled power for node with controlable power.
		!!! Warning maybe we don't get power but an abstract value (like power from 0 to 6). !!!
		"""
		value = self.get_value()
		power = self.get_values().get(value)
		if power is None:
			self._values[value] = new_value
		elif new_value!=value: # Choice the most coherent value
			keys = list(self._values)
			index = keys.index(value)
			# Neighbours (in the order of control values), unbounded at the edges.
			prev_value = self._values[keys[index-1]] if index>0 else float("-inf")
			next_value = self._values[keys[index+1]] if index<len(keys)-1 else float("inf")
			# check that power values are ordered (like control value)
			coherent = prev_value<value<next_value
			coherent_new = prev_value<new_value<next_value
			if coherent and coherent_new:
				old = max(value-prev_value, next_value-value)
				new = max(new_value-prev_value, next_value-new_value)
				if new<old:
					self._values[value] = new_value
				# else nothing to do, that was the "best"
			elif coherent:
				pass
			elif coherent_new:
				self._values[value] = new_value
			# else: uncoherent values, the error is probably elsewhere
		return value

	def set_node(self, node):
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
			controlled_power_values = {}
			for k, v in self._values.items():
				if k=="range":
					myrange=v
				elif k=="step":
					step=v
				else:
					controlled_power_values[k]=v
			if (myrange is not None or step is not None) \
					or len(controlled_power_values)==0:
				if step is None:
					step=1
				if myrange is None:
					myrange=[0, self._node.get_max_power()]
				elif isinstance(myrange, str):
					myrange = CastUtililty.to_type_list(myrange)
				keys = range(myrange[0], myrange[1], step)
				values = [None for _ in keys]
				controlled_power_values = controlled_power_values | dict(zip(keys, values))
			self._values = OrderedDict(sorted(controlled_power_values))

class Node:
	"""
	Represent device of home network
	"""
	MAXNUM_CONTROLED_POWER_VALUES = 256
	def set_id(self, ha_id):
		"""
		Set Home-Assistant id
		"""
		self.name = ha_id
		self.id = ha_id.strip().replace(" ", "_")

	def __init__(self, name_id, current_power, max_power, *, is_on_feeder:Feeder=None,
			  powerController:PowerControler=None, network=None):
		self.id = ""
		self.set_id(name_id)
		self.network = network
		if powerController is not None:
			powerController.set_node(self)
		self._power_controller = powerController
		# dict of currentPower from asked controlled power (level).
		self._current_power:Feeder = current_power
		self._max_power:Feeder = max_power
		self._is_on:OnNodeManager = (OnNodeManager(self, is_on_feeder)
			if is_on_feeder is not None else None)
		# To try predict power. Useless today.
		# self._previousPower = deque()
		# Security
		self._is_activate = True # Can inactivate node for security reasons.
		self._constraints = None
		self.lock = threading.Lock() # Used to avoid concurrency pb on schedule and constraints
		try: # Test if currentPower is well configured
			self.get_current_power()
		except TypeError as e:
			raise ConfigurationException(str(e)) from e

	def get_name_id(self):
		"""
		Return node nameId
		"""
		return self.name

	def get_feeder(self, source_type):
		"""
		:sourceType: Availables are "isOn", "currentPower"
		"""
		if source_type=="currentPower":
			return self._current_power
		return None

	def get_time(self):
		"""
		Get current time
		"""
		return self.network.get_time()

	# def _setCurrentPower(self, currentPower):
	# 	"""
	# 	Set current power.
	# 	"""
	# 	if len(self._previousPower)>=CYCLE_HISTORY:
	# 		self._previousPower.popleft()
	# 	self._previousPower.append(self._currentPower)
	# 	self._currentPower = currentPower

	def get_current_power(self):
		"""
		Get current power 
		"""
		current_power = self._current_power.get_value()
		if current_power is None or not isinstance(current_power, (int, float)):
			error_msg = (f"Invalid currentPower ({current_power}) for node '{self.id}'. "
			   "Usual causes are Home-Assistant service is not ready (restart latter),"
			   " or it is a wrong configuration.")
			logger.error(error_msg)
			raise TypeError(error_msg)
		if self.is_switchable() and current_power!=0 and not self.is_on():
			logger.warning("'%s' is off but current power=%d", self.id, current_power)
		# logger.debug("Node.getCurrentPower(%s) = %s", self.id, currentPower)
		return current_power

	def get_max_power(self):
		""" 
		Get max power in Kwh
		"""
		return self._max_power.get_value()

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

	def is_controlled_power(self):
		"""
			Return true if this Node can be switch on/off.
		"""
		return self._power_controller is not None

	def get_controlled_power_values(self):
		"""
		Get a dict matching possible command with possible power.
		"""
		if self._power_controller is not None: # Fist call, init values
			return self._power_controller.get_values()
		return None


	def get_controlled_power(self):
		"""
		Get current wanted controlled power for node with controlable power.
		!!! Warning maybe we don't get power but an abstract value (like power from 0 to 6). !!!
		"""
		if self._power_controller is not None:
			new_value = self.get_current_power()
			return self._power_controller.update(new_value)
		return None

	def set_controlled_power(self, power):
		"""
		Set wanted controlled power for node with controlable power.
		!!! Warning maybe we don't set power but an abstract value. !!!
		"""
		if self._power_controller is not None:
			return self._power_controller.set_value(power)
		return None

	def set_activate(self, value:bool):
		"""
		Used to inhibate node when it is risking over-load electrical network.
		"""
		self._is_activate = value

	def is_activate(self):
		"""
		:return bool: False if node is deactivate due to risk of over-load 
		 electrical network if we switch on it.
		"""
		return self._is_activate

	def is_switchable(self):
		"""
			Return true if this Node can be switch on/off.
		"""
		return self._is_on is not None

	def is_on(self):
		"""
		Return true if the node is not switchable or is switch on.
		"""
		# print("Node.isOn(",self.id,")")
		if self._is_on is None:
			logger.error("'%s' unable to know if on.", self.id)
			return False
		ret_value = self._is_on.get_value()
		return ret_value

	def get_is_on_name_id(self):
		"""
		Return the name id of the feeder which tells if the node is on (None if not switchable).
		"""
		return None if self._is_on is None else self._is_on.get_name_id()

	def set_is_on_value(self, value):
		"""
		Set the value of the feeder which tells if the node is on, without any other action.
		"""
		self._is_on.set_value(value)

	def record_switch(self, connect:bool, reason:str=None, source:str=None):
		"""
		Record in history that the device has been switched on/off (Never raise).
		"""
		server = getattr(self.network, "server", None)
		if server is None:
			return
		try:
			if source is None:
				source = server.get_source()
			server.get_bd_server().raise_event(EventDB(
				None, server.get_time(), EventType.SWITCH_ON if connect else EventType.SWITCH_OFF,
				self.id, f"SWITCH({'on' if connect else 'off'})", source, reason))
		# History is useful but never vital.
		except RECOVERABLE_ERRORS as e:
			logger.debug("Fail to record switch of '%s' : %s", self.id, e)

	def switch_on(self, connect:bool, register:bool=None, reason:str=None) -> bool:
		"""
		May not work if it is impossible (No relay) or if it failed.

		:param reason: Why we switch (Recorded in history, with the strategy who ask).
		return bool: False if fail to switchOn/switchOff
		"""
		if self.is_switchable() and self._is_activate:
			constraints = self.get_constraints()
			if constraints is not None:
				try:
					constraints.switch(connect)
				except ConstraintsException as e:
					logger.warning("Cancel switch %s '%s' due to constraints : %s",
						"on" if connect else "off", self.id, e.message)
					return not connect
			was_on = self.is_on()
			turning_on = connect and not was_on
			if turning_on:
				self.network.get_margin_power_on() # Compute it before the device is counted as on
			ok = self.network.network_updater.switch_on(connect, self)
			if turning_on and ok:
				self.network.reserve_margin_power_on(self.get_max_power())
			if ok==connect:
				self._is_on.switch_on(ok)
				if turning_on or (not connect and was_on):
					self.record_switch(connect, reason)
			if ok and register is not None:
				self.network.server.register_decrement_time(self, register)
			return ok
		logger.warning("Try to switchOn/Off a not switchable device : %s", self.id)
		return connect # Consider node is always on network

	def get_constraints(self):
		"""
		Return schedule
		"""
		return self._constraints

	def set_constraints(self, constraints:ApplianceConstraints):
		"""
		Set constraints to the device.
		"""
		self._constraints = constraints
		if constraints is not None:
			constraints.set_node(self)
		return constraints
