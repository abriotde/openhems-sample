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
	CastException, CastUtililty, HoursRanges, OpenHEMSException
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

class HomeStateUpdaterException(OpenHEMSException):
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
		self.cached_ids = {}
		self.logger = logging.getLogger(__name__)
		self.network = None
		self.conf = conf
		self.tmp = None # Used to avoid method argument repeated.
		self.warning_messages = []
		# Time to sleep after wrong call
		self.sleep_duration_onerror = 2

	def get_cycle_id(self):
		"""
		Return the refresh Id of the network.
		"""
		return self.network.get_cycle_id()

	def notify(self, message):
		"""
		A function witch notify the Network,
		 this should be seen easily by the end user.
		"""
		self.logger.info(message)

	def init_network(self, network):
		"""
		Can be overiden by sub-class if neeeded.
		This function is called to initialyze network.
		"""
		self.network = network

	def list_components(self):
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

	def _is_device(self, value:str) -> bool:
		"""
		Return True if a configuration value reference a device, else it is a constant.
		"""
		return self._find(value) is not None

	def _fetch_all(self) -> dict:
		"""
		Return all devices, indexed by id.
		"""
		raise NotImplementedError

	def _fetch_one(self, device_id):
		"""
		Return one device, None if it fail.
		"""
		raise NotImplementedError

	def _read_value(self, device, typename):
		"""
		Extract from a device the value according to the expected type.
		Raise CastException if it is impossible.
		"""
		raise NotImplementedError

	def _send_switch(self, nameid:str, is_on:bool) -> bool:
		"""
		Order to switch on/off, return True on success.
		"""
		raise NotImplementedError

	def _check_switch(self, device_id, nameid:str):
		"""
		Can be overiden to raise ConfigurationException if the device can't be switched.
		"""

	def get_feeder(self, value,
			   *, expected_type=None, default_value=None, nameid="", node=None
			   ) -> Feeder:
		"""
		Return a feeder considering
		 if the "value" can reference a device.
		 Otherwise, it consider it as constant.
		"""
		del nameid, node
		feeder = None
		if value is not None:
			if isinstance(value, str) and self._is_device(value):
				if expected_type=="bool": # The "isOn" of a switch
					self._check_switch(self._find(value), value)
				self.logger.debug("SourceFeeder(%s)", value)
				feeder = SourceFeeder(value, self, expected_type)
			else:
				if expected_type=="bool" and isinstance(value, str):
					# Any string is a valid bool: a typo would be silently considered as "off".
					raise ConfigurationException(f"Unknown {self.SOFTWARE} device '{value}'.")
				feeder = ConstFeeder(value, None, expected_type)
		elif default_value is not None:
			feeder = ConstFeeder(default_value, None, expected_type)
		return feeder

	def register_entity(self, nameid, typename):
		"""
		Register a device for the cache.
		"""
		if self.cached_ids.get(nameid, None) is None:
			self.cached_ids[nameid] = [None, typename]

	@staticmethod
	def _to_number(value) -> float:
		"""
		Convert a value with an optional unit to a number.
		"""
		match = REGEXP_NUMBER.match(str(value))
		if match is None:
			raise CastException(f"No number in value '{value}'", 0)
		return float(match[1])

	def _to_value(self, nameid, device, typename):
		"""
		Same as _readValue() but raise HomeStateUpdaterException.
		"""
		try:
			return self._read_value(device, typename)
		except CastException as e:
			raise HomeStateUpdaterException(
				f"{self.SOFTWARE} device '{nameid}' : {e.message}", e.default_value
			) from e

	def get_value(self, entity_id, key=None):
		"""
		Return a raw device attribute (Without cache), VALUE_KEY by default.
		"""
		return self._get_device(entity_id).get(key or self.VALUE_KEY, None)

	def _get_device(self, nameid):
		"""
		Return the current state of one device.
		"""
		device_id = self._find(nameid)
		device = None if device_id is None else self._fetch_one(device_id)
		if device is None:
			raise HomeStateUpdaterException(f"Unable to get {self.SOFTWARE} device '{nameid}'.")
		return device

	def get_entity_value(self, entity_id):
		"""
		Return a device value from its name or id
		 (Without cache and not limited to a pre-selected devices)
		"""
		entity = self.cached_ids.get(entity_id, None)
		if entity is not None and entity[0] is not None:
			return entity[0]
		typename = entity[1] if entity is not None else None
		return self._to_value(entity_id, self._get_device(entity_id), typename)

	def update_network(self, cycle_duration:int=30, now=None):
		"""
		Update network, but as we ever know it's architecture,
		 we just have to update few values.
		"""
		del cycle_duration, now
		if len(self.cached_ids) == 0:
			self.logger.warning("%sAPI.updateNetwork() : No entities to update.", self.SOFTWARE)
			return True
		devices = self._fetch_all()
		for nameid, cache in self.cached_ids.items():
			device = devices.get(self._find(nameid))
			if device is None:
				# Forget the stale value: it will fail on next use, without blocking other devices.
				self.logger.error("%s device '%s' not found.", self.SOFTWARE, nameid)
				cache[0] = None
				continue
			cache[0] = self._to_value(nameid, device, cache[1])
			self.logger.info("%sAPI.updateNetwork(%s) = %s", self.SOFTWARE, nameid, cache[0])
		return True

	def switch_on(self, is_on, node):
		"""
		return: True if the switch is after on, False else
		"""
		r_is_on = node.is_on()
		if is_on!=r_is_on and node.is_switchable():
			self.logger.debug("switchOn(%s, %s)", is_on, node)
			nameid = node.get_is_on_name_id()
			return is_on if self._send_switch(nameid, is_on) else (not is_on)
		return r_is_on

	def _slow_down(self):
		"""
		To call after an error: Maybe is the server overload,
		 overwise it's better to slow down to avoid useless infinite loop on errors.
		"""
		time.sleep(self.sleep_duration_onerror)
		self.sleep_duration_onerror = min(self.sleep_duration_onerror*2, 64)

	def _speed_up(self):
		"""
		To call after a success.
		"""
		self.sleep_duration_onerror = max(self.sleep_duration_onerror/2, 1)

	def get_public_power_grid(self, nameid, node_conf):
		"""
		Return a PublicPowerGrid according nodeConf 
		"""
		self.tmp = "publicpowergrid"
		if node_conf.get("currentPower") in (None, "") and self.conf.get("driver.class"):
			# No instantaneous power (TIC) : the consumption given by the driver is used to plan.
			self.logger.warning("Grid '%s' has no currentPower : OpenHEMS can't see the real power "
				"of the house, so it can't protect from exceeding the subscribed power, nor "
				"detect a solar surplus. Plans use the consumption from the driver '%s'.",
				nameid, self.conf.get("driver.class"))
			current_power = ConstFeeder(0, nameid=self.tmp+".currentPower", expected_type="int")
		else:
			current_power = self._get_feeder(node_conf, "currentPower", "int")
		margin_power = self._get_feeder(node_conf, "marginPower", "int")
		max_power = self._get_feeder(node_conf, "maxPower", "int")
		min_power = self._get_feeder(node_conf, "minPower", "int")
		contract = node_conf.get("contract")
		# print("getPublicPowerGrid() : marginPower=", marginPower, nodeConf)
		node = PublicPowerGrid(nameid, current_power=current_power, max_power=max_power,
				min_power=min_power, margin_power=margin_power,
				contract=contract, network_updater=self)
		# self.logger.info(node)
		return node

	def get_solar_panel(self, nameid, node_conf):
		"""
		Return a SolarPanel according nodeConf 
		"""
		self.tmp = "solarpanel"
		current_power = self._get_feeder(node_conf, "currentPower", "int")
		margin_power = self._get_feeder(node_conf, "marginPower", "int")
		max_power = self._get_feeder(node_conf, "maxPower", "int")
		module_model = self._get_feeder(node_conf, "moduleModel", "str")
		inverter_model = self._get_feeder(node_conf, "inverterModel", "str")
		tilt = self._get_feeder(node_conf, "tilt", "float")
		azimuth = self._get_feeder(node_conf, "azimuth", "int")
		modules_per_string = self._get_feeder(node_conf, "modulesPerString", "int")
		strings_per_inverter = self._get_feeder(node_conf, "stringsPerInverter", "int")
		node = SolarPanel(nameid, current_power, max_power,
			module_model=module_model, inverter_model=inverter_model,
			tilt=tilt, azimuth=azimuth,
			modules_per_string=modules_per_string,
			strings_per_inverter=strings_per_inverter, margin_power=margin_power)
		# self.logger.info(str(node))
		return node

	def get_battery(self, nameid, node_conf):
		"""
		Return a Battery according nodeConf 
		"""
		self.tmp = "battery"
		current_power = self._get_feeder(node_conf, "currentPower", "int")
		capacity = self._get_feeder(node_conf, "capacity", "int")
		current_level = self._get_feeder(node_conf, "currentLevel", "float")
		low_level = self._get_feeder(node_conf, "lowLevel", "float")
		target_level = self._get_feeder(node_conf, "targetLevel", "float")
		high_level = self._get_feeder(node_conf, "highLevel", "float")
		efficiency_in = self._get_feeder(node_conf, "efficiencyIn", "float")
		max_power_in = self._get_feeder(node_conf, "maxPowerIn", "int")
		max_power_out = self._get_feeder(node_conf, "maxPowerOut", "int")
		efficiency_out = self._get_feeder(node_conf, "efficiencyOut", "float")
		node = Battery(nameid, capacity, current_power,
			max_power_out=max_power_out, max_power_in=max_power_in,
			current_level=current_level, low_level=low_level, high_level=high_level,
			target_level=target_level,
			efficiency_in=efficiency_in, efficiency_out=efficiency_out)
		# self.logger.info(node)
		return node

	def _get_feeder(self, conf, key, expected_type=None, node=None) -> Feeder:
		"""
		Return a feeder, search in configuration for default value if not set. 
		"""
		value = conf.get(key)
		if value is None\
			or value=='': # Like None but for not mandatory fields.
			value = self.conf.get( "default.node."+self.tmp+"."+key)
		try:
			feeder = self.get_feeder(value, expected_type=expected_type, nameid=self.tmp+"."+key, node=node)
		except ValueError as e:
			raise ConfigurationException(
				"Impossible to convert "+key+" = '"+value
				+"' to type "+expected_type
				+" for node '"+self.tmp+"'", 0
			) from e
		if feeder is None:
			msg = "Argument '"+key+"' is required for node '"+self.tmp+"'"
			self.logger.critical(msg)
			raise ConfigurationException(msg)
		return feeder

	def get_nodes(self, network_conf):
		"""
		Initialyze network according to it's configuration.
		"""
		# print("HomestateUpdater._getNodes()")
		i = 0
		for e in network_conf:
			# print("Node: ",e)
			try:
				classname = e.get("class", "unspecified").lower()
				node = None
				nameid = e.get("id", f"node_{i}")
				i += 1
				if classname == "switch":
					node = node = self.get_switch(nameid, e)
				elif classname == "publicpowergrid":
					node = self.get_public_power_grid(nameid, e)
				elif classname == "solarpanel":
					node = self.get_solar_panel(nameid, e)
				elif classname == "battery":
					node = self.get_battery(nameid, e)
				else:
					msg = f"HomeStateUpdater.getNodes : Unknown classname '{classname}'"
					self.logger.critical(msg)
					raise ConfigurationException(msg)
				self.network.add_node(node)
			except (ConfigurationException, CastException, HomeStateUpdaterException) as e:
				msg = f"Impossible to load {classname}({nameid}) due to "+str(e)
				self.logger.error(msg)
				self.warning_messages.append(msg)

	def _get_feedback_switch(self, node:Switch, node_conf):
		"""
		Return a FeedbackSwitch if configured in nodeConf.
		"""
		sensor = node_conf.get("sensor")
		if sensor is not None and sensor!='':
			sensor = self._get_feeder(node_conf, "sensor", "int")
			target = node_conf.get("target", None)
			direction = FeedbackSwitch.Direction.UP
			if target is not None:
				if isinstance(target, list) and len(target)==2 and isinstance(target[0], (int, float)):
					# case min/max couple : Exp: [16, 23]
					minmax = FeedbackSwitch.MinMax(target[0], target[1], direction)
					target = HoursRanges(hours_ranges_list=[], out_range_cost=minmax)
				elif isinstance(target, (int, float)):
					# case target value : Exp: 16
					target = HoursRanges(hours_ranges_list=[], out_range_cost=target)
				else:
					# case complex : [["16h-23h", 15], ["23h-16h", [16, 18]]]
					target = HoursRanges(target)
			node = FeedbackSwitch(node, sensorFeeder=sensor, targeter=target,
					direction=direction)
		return node

	def get_switch(self, nameid, node_conf):
		"""
		Return a Node representing a switch
		 according to it's YAML configuration.
		"""
		self.tmp = "switch"
		current_power = self._get_feeder(node_conf, "currentPower", "int")
		max_power = self._get_feeder(node_conf, "maxPower", "int")
		nb_cycle_without_power_for_off = CastUtililty.to_type_int(
			node_conf.get("nbCycleWithoutPowerForOff", 1))
		node = OutNode(nameid, current_power, max_power, network=self.network
				, nb_cycle_without_power_for_off=nb_cycle_without_power_for_off)
		is_on = node_conf.get("isOn")
		if is_on is not None and is_on!='':
			is_on = self._get_feeder(node_conf, "isOn", "bool", node=node)
			priority = node_conf.get("priority", 50)
			strategy_id = node_conf.get("strategy", None)
			if strategy_id is None:
				strategy_id = self.network.getDefaultStrategy().id
			node = Switch(node, is_on, strategy_id=strategy_id, priority=priority)
			surplus_power = node_conf.get("surplusPower")
			if surplus_power not in (None, ''):
				node.surplus_power = CastUtililty.to_type_int(surplus_power)
			idle_power = node_conf.get("idlePower")
			if idle_power not in (None, ''):
				node.idle_power = CastUtililty.to_type_int(idle_power)
				if node.idle_power<0:
					raise ConfigurationException("idlePower can't be negative.")
			idle_delay = node_conf.get("idleDelay")
			if idle_delay not in (None, ''):
				node.idle_delay = CastUtililty.to_type_int(idle_delay)*60
				if node.idle_delay<=0:
					raise ConfigurationException("idleDelay must be positive.")
			node = self._get_feedback_switch(node, node_conf)
			condition = node_conf.get('condition', None)
			if condition is not None:
				node.set_condition(condition)
			constraints = node_conf.get("constraints", None)
			if constraints is not None:
				constraints = ApplianceConstraints(constraints)
				node.set_constraints(constraints)
		# self.logger.info(node)
		return node
