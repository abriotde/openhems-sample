"""
This module aim to comunicate what devices user want to schedule to the OpenHEMS core server.
The web server is the UI used to that.

There is one class by way to program a device, all inherit from OpenHEMSSchedule :
 - DurationSchedule : run during a given time
 - EnergySchedule   : run until the device has consumed a given energy
 - CycleSchedule    : run until the device stops consuming by itself
 - CheapestSchedule : run whenever electricity is the cheapest or there is solar surplus
Programming a device creates a new schedule, which becomes the current one of the device.
"""
import abc
import logging
import dataclasses
import math
import datetime
import threading
from enum import Enum
from typing import Any
from jinja2 import Template
from openhems.modules.util import (
	CastUtililty, ConfigurationException, OpenHEMSException, safe_eval
)

logger = logging.getLogger(__name__)


class ScheduleMode(str, Enum):
	"""
	The ways to program a device.
	"""
	DURATION = "duration"
	ENERGY = "energy"
	CYCLE = "cycle"
	CHEAPEST = "cheapest"


class ScheduleException(OpenHEMSException):
	"""
	The asked programming is not valid.
	"""
	def __init__(self, message):
		super().__init__(message)
		self.message = message


@dataclasses.dataclass
class _Device:
	"""
	What belongs to the device and doesn't change when it is programmed again.
	Shared by all the successive schedules of the device.
	"""
	id: str
	name: str
	node: Any
	lock: Any
	current: Any = None # The schedule in use
	condition: str = None
	# Modes the strategy of the device can manage (Set by the server)
	modes: list = dataclasses.field(default_factory=lambda: [ScheduleMode.DURATION])


class OpenHEMSSchedule(abc.ABC):
	"""
	How a device is programmed. Base class of all the ways to program a device.

	'duration' is the number of seconds the device still has to run (an estimation for some
	 sub-classes), and 'timeout' the deadline. Strategies mostly need only that.
	"""
	mode: ScheduleMode = None
	# Is the current power of the device needed to know the progress?
	uses_power = False
	# Is the progress paused while the device is under its minPower constraint?
	pauses_under_min_power = True
	# Can the planner choose time slots for it?
	is_planned = True

	def __init__(self, ha_id: str, name:str, node=None,*, duration:int=0, timeout:datetime=None,
			device:_Device=None):
		"""
		:param device: to create another schedule for an existing device.
		"""
		if device is None:
			lock = node.lock if node is not None and node.lock is not None else threading.Lock()
			device = _Device(ha_id, name, node, lock, current=self)
		self._device = device
		self.timeout:datetime = timeout
		self.duration:int = duration
		self.strategy_cache = {}

	def _successor(self, schedule_class, duration, timeout):
		"""
		A new schedule for the same device. It is not yet the current one.
		"""
		return schedule_class(self.id, self.name,
			duration=duration, timeout=timeout, device=self._device)

	def current(self) -> "OpenHEMSSchedule":
		"""
		The schedule in use for the device (self, if it has not been programmed again since).
		"""
		return self._device.current

	@property
	def id(self):
		"""Id of the device"""
		return self._device.id

	@property
	def name(self):
		"""Name of the device"""
		return self._device.name

	@property
	def node(self):
		"""The device"""
		return self._device.node

	@property
	def lock(self):
		"""Lock of the device"""
		return self._device.lock

	@property
	def modes(self) -> list:
		"""Modes available for the device"""
		return self._device.modes

	@modes.setter
	def modes(self, modes:list):
		self._device.modes = modes

	# ----- What each sub-class defines
	def configure(self, *, duration:int, energy:float, idle_delay:int, idle_power:int):
		"""
		Validate the parameters of a new programming and init the schedule with them.
		Raise ScheduleException if they are not valid.
		"""
		del duration, energy, idle_delay, idle_power

	@abc.abstractmethod
	def _advance(self, elapsed, power) -> int:
		"""
		Take in account that the device has been on during 'elapsed' seconds, consuming 'power' W.
		:return: the new remaining seconds, 0 if it's finished
		"""

	def is_expired(self) -> bool:
		"""
		Return True if the programming is over even if it has remaining time.
		"""
		return False

	def json_fields(self) -> dict:
		"""
		Values specific to the sub-class, for the JSON export.
		"""
		return {}

	def must_stay_on(self) -> bool:
		"""
		Return True if the device should not be switched off now (except for safety).
		"""
		return False

	def get_min_run(self) -> int:
		"""
		Seconds the device has to run without interruption.
		"""
		return 0

	# ----- Programming
	def _activate(self, schedule):
		with self.lock:
			self._device.current = schedule
		return schedule

	def _default_idle_power(self) -> int:
		"""
		Threshold of "no power" configured for the device (idlePower).
		"""
		return getattr(self.node, "idle_power", 5)

	def _default_idle_delay(self) -> int:
		"""
		Seconds without power which end a cycle, configured for the device (idleDelay).
		"""
		return getattr(self.node, "idle_delay", 600)

	def program(self, mode, *, timeout:datetime=None, duration:int=0, energy:float=0,
			idle_delay:int=None, idle_power:int=None) -> "OpenHEMSSchedule":
		"""
		Program the device.
		:param mode: a ScheduleMode (or its value)
		:param timeout: deadline. For 'cheapest', the end of the programming.
		:param duration: seconds to run ('duration'), or estimated duration of a 'cycle'
		:param energy: kWh to consume ('energy')
		:param idle_delay: seconds without power which end a 'cycle'.
		  None : the value configured for the device.
		:param idle_power: W, at or under it, there is "no power" ('cycle').
		  None : the value configured for the device.
		:return: the new schedule of the device
		"""
		if idle_delay is None:
			idle_delay = self._default_idle_delay()
		if idle_power is None:
			idle_power = self._default_idle_power()
		try:
			mode = ScheduleMode(mode)
			params = {"duration": int(duration), "energy": float(energy),
				"idle_delay": int(idle_delay), "idle_power": int(idle_power)}
		except (ValueError, TypeError) as e:
			raise ScheduleException(f"Invalid programming : {e}") from e
		if mode not in self.modes:
			raise ScheduleException(f"'{self.id}' can't be programmed with mode '{mode.value}'.")
		schedule = self._successor(SCHEDULE_CLASSES[mode], 0, timeout)
		schedule.configure(**params)
		logger.info("Program '%s' : %s", self.id, schedule)
		return self._activate(schedule)

	def set_schedule(self, duration:int=None, timeout:datetime=None) -> "OpenHEMSSchedule":
		"""
		Set device duration to be on
		 AND timeout until witch all duration should be elapsed
		:return: the new schedule of the device
		"""
		current = self.current()
		msg = ("OpenHEMSSchedule.set_schedule("
			f"{duration} seconds, timeout={timeout})")
		if duration is None:
			duration = current.duration
		if duration!=current.duration or current.timeout!=timeout:
			logger.info(msg)
		else:
			logger.debug("%s (no change)", msg)
		if timeout is not None and not isinstance(timeout, datetime.datetime):
			timeout = CastUtililty.to_type_datetime(timeout)
		if not isinstance(duration, int):
			duration = CastUtililty.to_type_int(duration)
		return self._activate(self._successor(DurationSchedule, duration, timeout))

	# ----- Condition
	def _get_val(self, ha_id):
		"""
		Method used (as get_val) when evaluating the condition to get HA value of an HA id.
		"""
		return self.node.network.network_updater.get_entity_value(ha_id)

	def set_val(self, ha_id, typename="str"):
		"""
		Method used with Jinja2 to register an HA id for later call _get_val().
		Like an __init__()
		"""
		if self.node is not None:
			self.node.network.network_updater.register_entity(ha_id, typename)
			return "get_val("+repr(ha_id)+")"
		raise ConfigurationException(
			f"A node is necessary to register an HA id ({ha_id}, {typename})")

	def set_condition(self, condition):
		"""
		Set a condition to switch on device.
		Exp: "{{ getVal('sensor.carcharge') }}<80"
		"""
		if condition is not None:
			template = Template(condition)
			condition = template.render(get_val=self.set_val)
		self._device.condition = condition
		return condition

	# ----- Use
	def is_scheduled(self):
		"""
		Return True, if device is schedule to be on
		"""
		condition = self._device.condition
		try:
			if condition is not None and safe_eval(condition, {"get_val": self._get_val}):
				return True
		except NameError as e:
			logger.error("is_scheduled(%s) = ERROR : %s : Ignore this condition.",
							  condition, str(e))
			raise ConfigurationException(e) from e
		if self.is_expired():
			return False
		with self.lock:
			logger.debug("OpenHEMSSchedule.is_scheduled(%s) : duration = %s",
					self.id, self.duration)
		return self.duration is not None and self.duration>0

	def get_strategy_cache(self, strategy_id):
		"""
		Return cache used by a strategy_id ()
		"""
		return self.strategy_cache.get(strategy_id, None)

	def set_strategy_cache(self, strategy_id, value):
		"""
		Set cache for a strategy_id    
		"""
		with self.lock:
			self.strategy_cache[strategy_id] = value

	def decrement_time(self, duration, power=0):
		"""
		Update the remaining time, after the device has been on.
		:param duration: elapsed seconds
		:param power: W consumed by the device
		"""
		with self.lock:
			if (self.duration or 0)>0:
				self.duration = self._advance(duration, power)
				if self.duration<=0 and self._device.current is self \
						and not isinstance(self, DurationSchedule):
					# Finished : the device is back to an empty default schedule
					finished = self._successor(DurationSchedule, 0, self.timeout)
					finished.strategy_cache = self.strategy_cache
					self._device.current = finished
		return self.duration

	def __json__(self):
		"""
		Export the current schedule of the device as JSON.
		"""
		schedule = self.current()
		expired = schedule.is_expired()
		with self.lock:
			timeout = schedule.timeout
			data = {"name":self.name,
				"duration":0 if expired else schedule.duration,
				"mode":(ScheduleMode.DURATION if expired else schedule.mode).value,
				"modes":[mode.value for mode in self.modes],
				"energy":0.0, "idle_delay":0, "idle_power":self._default_idle_power(),
				"timeout":timeout.strftime("%H:%M") if timeout is not None else "0",
				"timeout_dt":timeout.strftime("%Y-%m-%d %H:%M") if timeout is not None else None}
			if not expired:
				data |= schedule.json_fields()
			return data

	def __str__(self):
		timeout = self.timeout.strftime("%Y-%m-%d %H:%M:%S") if self.timeout is not None else ""
		return f"{type(self).__name__}({self.name}, duration:{self.duration}, timeout:{timeout})"


class DurationSchedule(OpenHEMSSchedule):
	"""
	Run during a given time. It's the default schedule of a device (with a duration of 0).
	"""
	mode = ScheduleMode.DURATION

	def configure(self, *, duration, energy, idle_delay, idle_power):
		if duration<0:
			raise ScheduleException("The duration can't be negative.")
		self.duration = duration

	def _advance(self, elapsed, power):
		return max(self.duration - elapsed, 0)


class EnergySchedule(OpenHEMSSchedule):
	"""
	Run until the device has consumed a given energy.
	'duration' is the time it would take at the maxPower of the device.
	"""
	mode = ScheduleMode.ENERGY
	uses_power = True
	energy = 0.0 # Wh still to consume
	max_power = 0 # W

	def configure(self, *, duration, energy, idle_delay, idle_power):
		if not 0<energy<math.inf:
			raise ScheduleException("The energy (kWh) must be positive.")
		max_power = self.node.get_max_power()
		if not max_power or max_power<=0:
			raise ScheduleException(f"'{self.id}' needs a positive maxPower.")
		self.energy, self.max_power = energy * 1000, max_power
		self.duration = self._estimate()

	def _estimate(self) -> int:
		return math.ceil(self.energy * 3600 / self.max_power)

	def _advance(self, elapsed, power):
		self.energy = max(0.0, self.energy - max(power, 0) * elapsed / 3600)
		return self._estimate()

	def json_fields(self):
		return {"energy": round(self.energy/1000, 2)}


class CycleSchedule(OpenHEMSSchedule):
	"""
	Run until the device stops consuming by itself (Washing machine...).
	'duration' is an estimation, used to choose when to start.
	"""
	mode = ScheduleMode.CYCLE
	uses_power = True
	pauses_under_min_power = False # Being without power is what we watch
	idle_delay = 0 # Seconds without power which end the cycle
	idle_power = 0 # W, at or under it, the device is considered without power
	idle = 0 # Seconds without power until now

	def configure(self, *, duration, energy, idle_delay, idle_power):
		if duration<=0 or idle_delay<=0 or idle_power<0:
			raise ScheduleException(
				"A cycle needs an estimated duration and a delay without power.")
		self.duration = duration
		self.idle_delay, self.idle_power = idle_delay, idle_power

	def _advance(self, elapsed, power):
		self.idle = self.idle + elapsed if power<=self.idle_power else 0
		if self.idle>=self.idle_delay:
			return 0
		# Only the end of consumption finishes a cycle, even if it's longer than estimated.
		return max(self.duration - elapsed, 60)

	def json_fields(self):
		return {"idle_delay": self.idle_delay, "idle_power": self.idle_power}

	def must_stay_on(self):
		return self.duration>0

	def get_min_run(self):
		return self.duration


class CheapestSchedule(OpenHEMSSchedule):
	"""
	Run whenever electricity is the cheapest or there is solar surplus,
	until it is cancelled or until the timeout.
	"""
	mode = ScheduleMode.CHEAPEST
	is_planned = False # The strategy decides live

	def configure(self, *, duration, energy, idle_delay, idle_power):
		self.duration = 1 # No quantity : just "scheduled"

	def _advance(self, elapsed, power):
		return self.duration

	def is_expired(self):
		return (self.timeout is not None and self.node is not None
			and self.node.get_time()>=self.timeout)


SCHEDULE_CLASSES = {schedule.mode: schedule for schedule in
	(DurationSchedule, EnergySchedule, CycleSchedule, CheapestSchedule)}
