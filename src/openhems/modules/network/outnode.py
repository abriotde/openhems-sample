"""
Represent appliance of home network: Devices consumming electricity.
"""

import logging
from openhems.modules.network.schedule import DurationSchedule
from openhems.modules.util import ConfigurationException
from .feeder import Feeder, FakeSwitchFeeder
from .node import Node

logger = logging.getLogger(__name__)

class GuessIsOnFeeder(Feeder):
	"""
	Guess if node is on with currentPower. Usefull for not home-automationable devices.
	We can just add a connected plug.
	"""
	def __init__(self, source, nb_cycle_without_power_for_off=1):
		"""
		:param source: The node source of power with network.getCycleId() and getCurrentPower().
		:param nbCycleWithoutPowerForOff:
			number of cycle without power before we consider the device is off
		"""
		super().__init__(source)
		self._value = source
		self._nb_cycle_without_power = 0
		self._last_cycle_id = -1
		# Number of cycle without power before we consider the device is off
		self.nb_cycle_without_power_for_off = nb_cycle_without_power_for_off

	def get_value(self):
		"""
		Return True if the device is on (consuming power).
		"""
		if self._value.get_current_power()>0:
			self._nb_cycle_without_power = 0
			return True
		cycle_id = self._value.network.get_cycle_id()
		if self._last_cycle_id!=cycle_id:
			self._nb_cycle_without_power += 1
			self._last_cycle_id=cycle_id
		return self._nb_cycle_without_power<self.nb_cycle_without_power_for_off

	def __str__(self):
		return (f"GuessIsOnFeeder(isOn={self.get_value()},"
			f"nbCycleWithoutPowerForOff={self.nb_cycle_without_power_for_off})")

	def __repr__(self):
		return str(self)

class OutNode(Node):
	"""
	Electricity consumer (like washing-machine, water-heater) that we can't switch on/off.
	We can just know if it has a power consumption. We deduce from it if it's on or off.
	This is usefull for appliances not switchable by home automation but wich can consum a lot.
	This is to take care of their max consumption in OpenHEMSServer.check() to avoid over-load.
	"""
	def __init__(self, name_id, current_power, max_power, *, network=None,
			nb_cycle_without_power_for_off=0):
		is_on = GuessIsOnFeeder(self, nb_cycle_without_power_for_off)
		super().__init__(name_id, current_power, max_power, network=network, is_on_feeder=is_on)

	def is_switchable(self):
		return False

	def get_feeder(self, source_type):
		"""
		:sourceType: Availables are "currentPower"
		"""
		if source_type=="currentPower":
			return self._current_power
		return super().get_feeder(source_type)

	def set_fake_switch_feeder(self, is_on_feeder):
		"""
		Function used in FakeNetwork.getFeeder()
		"""
		self._current_power = FakeSwitchFeeder(self._current_power, is_on_feeder)

	def __str__(self):
		return (f"OutNode(name={self.name}, currentPower={self._current_power},"
			f"maxPower={self._max_power}, isOn={self.is_on()})")

	def __repr__(self):
		return str(self)

class Switch(OutNode):
	"""
	Electricity consumer (like washing-machine, water-heater)
	wich can be switch on/off.
	"""
	def __init__(self, node, is_on_feeder=None, *, strategy_id=None, priority=50):
		if is_on_feeder is None:
			raise ConfigurationException("Declare a Switch() but without seting isOn.")
		super(OutNode, self).__init__(node.name, node._current_power, node._max_power,
								is_on_feeder=is_on_feeder, network=node.network)
		self.schedule = DurationSchedule(self.id, self.name, self)
		if strategy_id is None:
			strategy_id = self.network.getDefaultStrategy().id
		self.strategy_id = strategy_id
		self._priority = priority
		# W of solar surplus needed to run it outside of its plan. None : computed.
		self.surplus_power = None
		# W the device consumes when it does nothing (standby). Used to detect the end of a cycle.
		self.idle_power = 5
		# Seconds at or under idle_power which end a cycle.
		self.idle_delay = 600

	def get_feeder(self, source_type):
		"""
		:sourceType: Availables are "isOn", "currentPower"
		"""
		if source_type=="isOn":
			return self._is_on
		return super().get_feeder(source_type)

	def is_switchable(self):
		return True

	def is_on(self):
		"""
		Return True if the device is on (consuming power).
		"""
		# useless, but as GuessIsOnFeeder could be replace by overiding isOn() method
		return super(OutNode, self).is_on()

	def get_priority(self):
		"""
		:return int: number representing the level of priority
		"""
		return self._priority

	def get_schedule(self):
		"""
		Return the current schedule
		"""
		return self.schedule.current()

	def set_condition(self, condition):
		"""
		Set a condition to switchOn
		even if the node is  not manually schedule.
		"""
		self.schedule.set_condition(condition)
		return condition

	def is_scheduled(self):
		"""
		Return True, if device is schedule to be on
		"""
		sch = self.get_schedule()
		if sch is not None:
			return sch.is_scheduled()
		return False

	def decrement_time(self, time:int) -> int:
		"""
		Decrease time of schedule and return remaining time.
		"""
		sch = self.get_schedule()
		if sch is not None and self.is_on():
			constraints = self.get_constraints()
			if constraints is not None and constraints.is_under_min_power() \
					and sch.pauses_under_min_power:
				return sch.duration # Paused: the device is not really working
			power = self.get_current_power() if sch.uses_power else 0
			return sch.decrement_time(time, power)
		return 0

	def get_strategy_id(self):
		"""
		Return StrategyId
		"""
		return self.strategy_id

	def __str__(self):
		return (f"Switch(name={self.name}, strategy={self.strategy_id}, priority={self._priority}"
			f" currentPower={self._current_power},"
			f"maxPower={self._max_power}, isOn={self.is_on()})")
