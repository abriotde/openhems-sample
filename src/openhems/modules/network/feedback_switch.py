"""
Represent appliance of home network: Devices consumming electricity.
"""
from enum import Enum
import logging
import datetime
import numpy as np
from openhems.modules.network.feeder import Feeder
from openhems.modules.util import (
	HoursRanges,
	ConfigurationException
)
from openhems.modules.persistence import (
	Recorder
)
from .outnode import Node, Switch

logger = logging.getLogger(__name__)

class TimeModelization:
	"""
	This is the most simple modelization of the feeedbackSensor.
	We use a polynomial regression from numpy (No IA nor genetics).
	The X is the time, Y is the sensor value. But 
	- All don't start at the same sensor value. So readjust it.
	- It doesn't take in account the latency at the begenning/end
	- It would be better to set time in X (for possibly duplicate sensor value (like boiling water))
	but this would be more difficult to do the reverse for getTime().
	"""
	def __init__(self):
		self._model = {}
		self._datas = {}
		self._degree = 1
		self._tmp = {}

	def plot(self, step):
		"""
		Display a popup with the curve. Usefull for manual DEBUG (And for demo ;) ).
		"""
		# pylint: disable=import-outside-toplevel
		import matplotlib.pyplot as plt # pylint: disable=import-outside-toplevel, import-error # because not used on prod
		axes = plt.axes()
		axes.grid()
		plt.xlabel('Time')
		plt.ylabel('Sensor value')
		plt.scatter(self._datas[step][0], self._datas[step][1])
		mymin = min(self._datas[step][0])*0.9
		mymax = max(self._datas[step][0])*1.1
		xp = np.linspace(mymin, mymax, 100)
		plt.plot(xp, self.apply_model(step, xp), c='r')
		plt.show()

	def apply_model(self, step, x, model=None):
		"""
		Function 'reverse' of generateModel()
		"""
		if model is None:
			model = self._model[step]
		value = 0
		degree = len(model)
		for deg,coef in enumerate(model):
			p = degree-deg
			x_vals = pow(x, p)
			# print("applyModel() : ",coef," x ",x,"^",p)
			value += coef * x_vals
		# print("applyModel(",step,",",x,") : ",value)
		return value

	def get_cost(self, step, model):
		"""
		:return: an abstract number representing the cost of a model choice
		Use the square distance. Greater is the number, worst is the model.
		But too hight is not so good if it reproduce source datas errors.
		"""
		cost = 0
		datas = self._datas[step]
		for i,x in enumerate(datas[0]): # For all X
			y0 = self.apply_model("", x, model=model)
			y1 = datas[1][i]
			cost += pow(y0-y1, 2)
		logger.debug("getCost(%s, %s) : %s", step, model, cost)
		return cost

	def generate_model(self, step):
		"""
		Here it is a polynomial regression.
		https://mrmint.fr/regression-polynomiale

		:degree: The degree of final polynom
		"""
		lowest_cost = 2**32
		for degree in range(1, 5):
			model = np.poly1d(np.polyfit(self._datas[step][0], self._datas[step][1], degree))
			cost = self.get_cost(step, model)
			if cost<lowest_cost:
				self._degree = degree
				self._model[step] = model
				lowest_cost = cost
		# TODO : Check for greater _degree if they better fit datas
		logger.debug("Model : %s", self._model[step])
		# For DEBUG but mannually self.plot(step)

	def _store_record(self, record_list):
		"""
		Store a record. But as a record not always start from the same sensor value,
		we don't always start at '0'.
		"""
		datas_x = []
		datas_y = []
		time_start = record_list[0][0]
		delta_time = 0
		# Find the "time" i.e. the i to start from.
		closest_dist = 2**32
		value0 = record_list[0][1]
		for value1,time_start1 in self._tmp.items():
			dist = pow(value1-value0, 2)
			if dist<closest_dist:
				delta_time=time_start1-time_start
				# print("deltaTime:",deltaTime, dist, " for value=",value0)
				closest_dist=dist

		for time,value in record_list:
			time += delta_time
			if self._tmp.get(value) is None:
				self._tmp[value] = time
			datas_x.append(time)
			datas_y.append(value)
		# print("DatasX : ", datasX); print("DatasY : ", datasY)
		return datas_x, datas_y

	def store_datas(self, step, datas):
		"""
		try remove some latency?
		Exp datas = [ [(0,0),(1,1),(2,2)],
					  [(0,1),(1,2),(2, 3),(3,3.5)]]
		"""
		datas_x = []
		datas_y = []
		first_record = datas[0]
		first = first_record[0][1]
		last = first_record[len(first_record)-1][1]
		self._tmp = {}
		if first<last:# Growing list
			# print("growing list")
			datas.sort(key=lambda x: x[0][1]) # Sort record list by first sensor value
		else: # going down list
			# print("descending list")
			datas.sort(reverse=True, key=lambda x: x[0][1]) # Sort record list by first sensor value
		for record_list in datas:
			dx, dy = self._store_record(record_list)
			datas_x += dx
			datas_y += dy
		logger.debug("DatasX : %s", datas_x)
		logger.debug("DatasY : %s", datas_y)
		self._datas[step] = (datas_y, datas_x)

# class SpeedModelization:
# 	"""
# 	The X is the sensor value, Y is the slope of the function wich give the time
# 	(Skip first, ignore latency).
# 	TODO
# 	"""

class FeedbackModelizer:
	"""
	The goal is to be able to keep a indicator between to values
	  (Like temperature) and maybe not the same range depending of energy availability.
	We need to predict futur value of the sensor in function the device is on/off.
	"""
	EVAL_NUM_CYCLES = 4
	class Mode(Enum):
		"""
		Represent recording mode of the FeedbackSwitch
		"""
		EVAL = 1 # Evaluate the parameters
		RUN = 2 # Standard run mode
		ON = 3 # Device is on and try to reach a target: Evaluate it
		OFF = 4 # Device is off and record the behavior Evaluate it

	def __init__(self, switch, tablename):
		self._mode = FeedbackModelizer.Mode.EVAL # Mode used to evaluate the characterisctics.
		self._recorder:Recorder = Recorder(tablename)
		self._was_on:bool = switch.is_on()
		self.node:Node = switch
		self._model:TimeModelization = TimeModelization()

	def __del__(self):
		self._recorder.close()

	def get_mode(self) -> Mode:
		"""
		:return: the current mode of the modelizer.
		"""
		return self._mode

	def record(self, sensor_value, now=None):
		"""
		Record the sensor value in a database. Used to evaluate the FeedbackSwitch capacities.

		:param sensorValue: value of the sensor
		"""
		if self._mode != FeedbackModelizer.Mode.RUN:
			if now is None:
				now = self.node.network.server.get_time()
			self._recorder.record(sensor_value, now)

	def switch(self, connect):
		"""
		Switch on the device. Add a registration (to get devices caracteristics).
		"""
		if self._mode!=FeedbackModelizer.Mode.RUN and self._was_on!=connect:
			sensor_value = self.node.get_sensor_value()
			self.record(sensor_value)
			self._was_on = connect
			# Determine if we stop EVAL
			match self._mode:
				case FeedbackModelizer.Mode.ON:
					ok = not connect # It was one (or 2 if on/off) shot
				case FeedbackModelizer.Mode.OFF:
					ok = connect # It was one (or 2 if on/off) shot
				case FeedbackModelizer.Mode.EVAL:
					ok = self._recorder.getId()>=self.EVAL_NUM_CYCLES
				case _:
					ok = False
			if ok: # stop EVAL
				logger.info("FeedbackModelizer : DB trace : inactivation, use Mode.RUN")
				if self._mode==FeedbackModelizer.Mode.EVAL:
					logger.info("FeedbackModelizer : DB trace : analyze datas")
					self.analyze_datas()
				self._mode = FeedbackModelizer.Mode.RUN
			else: # self._mode==FeedbackModelizer.Mode.EVAL
				step = "ON" if connect else "OFF"
				logger.info("FeedbackModelizer : DB trace : new step '%s' (%s)", step, self._recorder.getId())
				self._recorder.newStep(self.node.id, step)
				self.record(sensor_value)

	def get_time_to_reach(self, from_value:float, to_value:float) -> float:
		"""
		Estimate time to switchOn device to go from fromValue to toValue.
		Use statistics

		:fromValue float: Value of the sensor at the begenning
		:toValue float: Value of the sensor at the end
		:return: time in seconds
		"""
		if from_value==to_value:
			return 0
		step = "ON" if from_value<to_value else "OFF"
		t0 = self._model.apply_model(step, from_value)
		t1 = self._model.apply_model(step, to_value)
		return t1-t0

	def analyze_datas(self):
		"""
		Difficult part ;)
		"""
		for step in ["ON", "OFF"]:
			datas = self._recorder.getDatas(self.node.id, step)
			# print(datas)
			self._model.store_datas(step, datas)
			self._model.generate_model(step)

class FeedbackSwitch(Switch):
	"""
	Electricity consumer (hotwater tank, pump)
	wich are controled by a sensor.

	:param direction: Direction.UP if the sensor is increasing
		when the device is on, Direction.DOWN if decreasing
	"""
	class Direction(Enum):
		"""
		Represent the direction in witch the sensor value is going when the device is on
		"""
		UP = 1
		DOWN = -1
		TWICE = 0 # case available : TODO

	class MinMax():
		"""
		minmax tuple but need operators gt/lt for use in HoursRanges
		"""
		def __init__(self, mymin, mymax, direction=None):
			"""
			:param mymin: min value of the sensor
			:param mymax: max value of the sensor
			:param direction: Direction.UP if the sensor is increasing
				when the device is on, Direction.DOWN if decreasing
			"""
			assert mymin<mymax
			self.min = mymin
			self.max = mymax
			if direction is None:
				direction = FeedbackSwitch.Direction.UP
			self._direction = direction

		def __gt__(self, other):
			return self.min>other.min if self._direction==FeedbackSwitch.Direction.UP else self.max<other.max

		def __lt__(self, other):
			return self.min<other.min if self._direction==FeedbackSwitch.Direction.UP else self.max>other.max
		def __str__(self):
			return f"MinMax({self.min},{self.max})"

	DEFAULT_MAX = 2**32 # Default max value of the sensor
	DEFAULT_MIN = -2**32 # Default min value of the sensor

	def __init__(self, switch:Switch,
			sensorFeeder=None, targeter=None,
			*, direction:Direction=Direction.UP, tablename="FeedbackSwitch"):
		"""
		:param targeter HoursRanges: Define min/max range of sensor target.
			Should be a HoursRanges with tuple (min/max) sit in place of cost.
		TODO : direction=Direction.TWICE when the sensor can increase
		 	 or decrease value when the device is on.
		"""
		if sensorFeeder is None:
			raise ConfigurationException("Declare a FeedbackSwitch() but without seting sensor.")
		super().__init__(switch,
			is_on_feeder=switch._is_on, strategy_id=switch.strategy_id, priority=switch._priority)
		if targeter is None:
			minmax = FeedbackSwitch.MinMax(
				FeedbackSwitch.DEFAULT_MIN, FeedbackSwitch.DEFAULT_MAX, direction)
			targeter = HoursRanges(out_range_cost=minmax)
		elif isinstance(targeter, tuple):
			minmax = FeedbackSwitch.MinMax(targeter[0],targeter[1], direction)
			targeter = HoursRanges(out_range_cost=minmax)
		elif isinstance(targeter, (float, int)):
			targeter = HoursRanges(out_range_cost=targeter)
		elif not isinstance(targeter, HoursRanges):
			raise ConfigurationException(
				"targeter should be a HoursRanges(of tuple) or tuple of 2 int or int.")
		self._targeter:HoursRanges = targeter
		self._sensor:Feeder = sensorFeeder
		# Offpeak and wanted taget can change during the day.
		# This allow to wait for the next range
		self._range_end = datetime.datetime(2024, 5, 28) # First commit date ;)
		self._minmax = None # The required min/max value.
		self._min = None # Current min value. Should be in [self._minmax.min; self._minmax.max[
		self._max = None # Current max value. Should be in ]self._minmax.min; self._minmax.max]
		# Represent the direction in witch the sensor value is going when the device is on
		self._direction:FeedbackSwitch.Direction = direction
		self._sensor_min_step = 1 # The minimal step between a min and max value
		# Variables to store the sensor value (To eval caracteristics)
		self._model = FeedbackModelizer(self, tablename)
		self._next_targets = []

	def get_feeder(self, source_type):
		"""
		:sourceType: Availables are "isOn", "currentPower", "sensor"
		"""
		if source_type=="sensor":
			return self._sensor
		return super().get_feeder(source_type)

	def __del__(self):
		if hasattr(self, '_model'):
			del self._model

	def switch_on(self, connect, register=None, reason=None):
		"""
		Switch on the device. Add a registration (to get devices caracteristics).
		"""
		self._model.switch(connect)
		super().switch_on(connect, register, reason)
		return True

	def check(self) -> bool:
		"""
		Function to check if we should swith on/off the device. Should be called at each loop.

		:return: True if we switch on successfully the device false else
		TODO set a level in constraints to avoid break device:
			exp: duration<minDurationOn but sensorValue>self._minmax.max
		"""
		sensor_value = self._sensor.get_value()
		now = self.network.server.get_time()
		self._model.record(sensor_value, now)
		self.check_target(now)
		if now>self._range_end:
			self.define_optimums()
		ret_value = False
		if sensor_value>self._max:
			logger.info(
				"FeedbackSwitch.check() : Switch '%s' due to MAX (%s>%s).",
				self.id, sensor_value, self._max)
			ret_value = self.network.arbiter.force(
				self, self._direction==FeedbackSwitch.Direction.DOWN, "feedback", "Sensor over max")
			ret_value = ret_value and self._direction==FeedbackSwitch.Direction.DOWN
		elif sensor_value<self._min:
			logger.info(
				"FeedbackSwitch.check() : Switch '%s' due to MIN (%s<%s).",
				self.id, sensor_value, self._min)
			ret_value = self.network.arbiter.force(
				self, self._direction==FeedbackSwitch.Direction.UP, "feedback", "Sensor under min")
			ret_value = ret_value and self._direction==FeedbackSwitch.Direction.UP
		return ret_value

	def decrement_time(self, time:int=0) -> bool:
		"""
		Decrease time of schedule and return remaining time.
		"""
		del time
		self.check()
		return 0

	def is_scheduled(self):
		return False

	def get_min_max_range(self):
		"""
		:return: minmax range of the sensor for current time-slot
		"""
		return self._minmax

	def set_min_max_range(self, mymin=None, mymax=None):
		"""
		:return: minmax range of the sensor for current time-slot
		"""
		if mymin is not None:
			self._min = mymin
		if mymax is not None:
			self._max = mymax
		assert self._minmax.min<=self._min<self._max<=self._minmax.max

	def set_lowest_min_max(self):
		"""
		Set target to use the minimum amount of energy.
		"""
		if self._direction==FeedbackSwitch.Direction.UP:
			self.set_min_max_range(self._minmax.min, self._minmax.min + 1)
		else:
			self.set_min_max_range(self._minmax.max - 1, self._minmax.max)

	def set_to_min(self):
		"""
		Considering we are in a starving energy state
		"""
		if self._direction==FeedbackSwitch.Direction.UP:
			mymin = self._minmax.min
			mymax = self._minmax.min + self._sensor_min_step
		else:
			mymin = self._minmax.max - self._sensor_min_step
			mymax = self._minmax.max
		self._min = mymin
		self._max = mymax

	def set_to_max(self, at_end=True):
		"""
		Considering we are in a aboundant energy state
		Set target to use the maximum amount of energy to use it as "battery"
		 - only at range end if 'atEnd' (For offpeak) Forcing high energy always 
		 will switch on/off often the device witch could damage it.
		 - Else now (With solar panel, we don't know when it will end)
		"""
		if self._direction==FeedbackSwitch.Direction.UP:
			mymin = self._minmax.max - self._sensor_min_step
			mymax = self._minmax.max
			from_value = mymin
			to_value = mymax
		else:
			mymin = self._minmax.min
			mymax = self._minmax.min + self._sensor_min_step
			from_value = mymax
			to_value = mymin
		if at_end:
			self._min = self._minmax.min
			self._max = self._minmax.max
			time = self._model.get_time_to_reach(from_value, to_value)
			time *= 1.1 # a 10% margin
			reach_mode_time = self._range_end - datetime.timedelta(seconds=time)
			self.add_nex_target(reach_mode_time, FeedbackSwitch.MinMax(mymin, mymax))
		else:
			self._min = mymin
			self._max = mymax

	def add_nex_target(self, reach_mode_time, minmax):
		"""
		Add a targeting min/max wich occured at reachModeTime
		"""
		if self.network.server.get_time()>reach_mode_time:
			self._min = minmax.min
			self._max = minmax.max
		else:
			self._next_targets.append((reach_mode_time, minmax))
			# Sort by reachModeTime
			self._next_targets.sort(key=lambda x:x[0])

	def check_target(self, now=None):
		"""
		Check if time elapsed and we reach a target (self._nextTargets).
		"""
		if len(self._next_targets)>0:
			reach_mode_time, minmax = self._next_targets[0]
			if now is None:
				now = self.network.server.get_time()
			if now>reach_mode_time:
				self._min = minmax.min
				self._max = minmax.max
				self._next_targets.pop(0)



	def define_optimums(self):
		"""
		define min/max and rangeEnd according to min/max allowed and strategy.
		"""
		now = self.network.server.get_time()
		_, self._range_end, self._minmax = self._targeter.check_range(now)
		if isinstance(self._minmax, (float, int)):
			if self._direction==FeedbackSwitch.Direction.UP:
				mymin = self._minmax
				mymax = FeedbackSwitch.DEFAULT_MAX
			else: # if self._direction==FeedbackSwitch.Direction.DOWN:
				mymin = FeedbackSwitch.DEFAULT_MIN
				mymax = self._minmax
			self._minmax = FeedbackSwitch.MinMax(mymin, mymax, self._direction)
		self._min = self._minmax.min
		self._max = self._minmax.max
		prices = self.network.get_hours_ranges()
		if prices is not None and not prices.is_empty():
			_, range_end, cost = prices.check_range(now)
			self._range_end = min(range_end, self._range_end)
			mynext = now + datetime.timedelta(seconds=10)
			_, _, next_cost = prices.check_range(mynext)
			if cost<next_cost: # Should switch on on this range
				self.set_lowest_min_max()
				self.define_optimum_target4_range_end(cost, next_cost)

	def define_optimum_target4_range_end(self, cost, next_cost):
		"""
		Set target to use the maximum amount of energy to preserve next range.
		Default for just offpeak strategy.
		"""
		if cost<next_cost:
			self.set_to_max()

	def __str__(self):
		return (f"FeedbackSwitch(name={self.name}, strategy={self.strategy_id}, priority={self._priority}"
			f" currentPower={self._current_power}, maxPower={self._max_power}, isOn={self.is_on()},"
			f" sensor={self._sensor}, targeter={self._targeter}, constraints={self._constraints})")

	def get_sensor_value(self):
		"""
		:return: The value of the feedback sensor.
		"""
		return self._sensor.get_value()

class HeatingSystem(FeedbackSwitch):
	"""
	Electricity consumer (like heater, fridge, hotwater tank)
	wich are controled by a sensor.
	"""
	def __init__(self, node:FeedbackSwitch):
		super().__init__(node,
			sensorFeeder=node._sensor, targeter=node._targeter, direction=node._direction,
			tablename="HeatingSystem")

	def __str__(self):
		return (f"HeatingSystem(name={self.name}, strategy={self.strategy_id}, priority={self._priority}"
			f" currentPower={self._current_power}, maxPower={self._max_power}, isOn={self.is_on()},"
			f" sensor={self._sensor}, targeter={self._targeter}, constraints={self._constraints})")
