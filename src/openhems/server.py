#!/usr/bin/env python3
"""
This is the server thread witch aim to centralize information and take right deccisions
"""
import time
import datetime
import logging
from openhems.modules.energy_strategy import (
	OffPeakStrategy, SwitchoffStrategy, SimulatedAnnealingStrategy, PlannerStrategy
)
from openhems.modules.network import HomeStateUpdaterException
from openhems.modules.util import (
	CastUtililty, ConfigurationManager, ConfigurationException,
	CastException, RECOVERABLE_ERRORS
)
from openhems.modules.network import (
	FeedbackSwitch, ConstraintsException
)
from openhems.modules.persistence import (
	OpenHEMSDBServer
)
from openhems.modules.persistence.models import EventType

# pylint: disable=too-many-instance-attributes
class OpenHEMSServer:
	"""
	This is the server thread witch aim to centralize information
	 and take right deccisions to optimize consumption
	"""

	def __init__(self, mylogger, network, server_conf:ConfigurationManager, allow_sleep=False) -> None:
		self.logger = mylogger
		self.network = network
		self.network.server = self
		self._loop_delay = server_conf.get("server.loopDelay")
		self.strategies = []
		self._cycle_id = -1 # used for cache (if loopNb didn't move, get from cache)
		self._allow_sleep = allow_sleep
		self._now = None # Current timestamp: Can be fake on simulation/tests mode.
		self._source = "openhems" # Who is acting: strategy id, "overload", "constraint"... (History)
		# "Nodes" to call decrementTime() to manage their time/constraints
		self.warning_messages = []
		self._decrement_time_callbacks = {}
		self._db_server = OpenHEMSDBServer(network, mylogger, server_conf)
		self._init_decrement_time_callbacks()
		self._init_strategies(mylogger, server_conf)
		# First strategies of the configuration have precedence when sources disagree.
		self.network.arbiter.set_precedence([strategy.strategy_id for strategy in self.strategies])

	def set_source(self, source):
		"""
		Set who is acting now (The arbiter does it while it executes a request).
		"""
		self._source = source

	def get_source(self):
		"""
		Return who is acting now (strategy id, 'overload'...). Recorded with switching decisions.
		"""
		return self._source

	def get_bd_server(self):
		"""
		Get DB server to get/update DB on precise cases.
		"""
		return self._db_server



	def _init_strategies(self, mylogger, server_conf):
		"""
		Initialize the strategies.
		"""
		for strategy_params in server_conf.get("server.strategies"):
			strategy = strategy_params.get("class", "").lower()
			strategy_id = strategy_params.get("id", strategy)
			throw_err = None
			try:
				if strategy=="offpeak":
					self.strategies.append(OffPeakStrategy(mylogger, self.network, strategy_id))
				elif strategy=="switchoff":
					offhoursrange = strategy_params.get('offhours', "[22h-6h]")
					condition = strategy_params.get('condition', True)
					reverse = CastUtililty.to_type_bool(strategy_params.get('reverse', False))
					strategy_obj = SwitchoffStrategy(mylogger, self.network, strategy_id,
									offhoursrange, reverse=reverse, condition=condition)
					self.strategies.append(strategy_obj)
				elif strategy=="emhass":
					# pylint: disable=import-outside-toplevel
					# Avoid to import EmhassStrategy and all it's dependances when no needs.
					from openhems.modules.energy_strategy.emhass_strategy import EmhassStrategy
					self.strategies.append(
						EmhassStrategy(mylogger, self.network, server_conf, strategy_params,
						strategy_id=strategy_id))
				elif strategy=="planner":
					self.strategies.append(
						PlannerStrategy(mylogger, self.network, server_conf, strategy_params,
						strategy_id=strategy_id))
				elif strategy=="annealing":
					self.strategies.append(
							SimulatedAnnealingStrategy(
								mylogger, self.network, server_conf, strategy_params,
								strategy_id=strategy_id)
					)
				elif strategy in ["nosell", "nobuy", "ratiosellbuy"]:
					# Do not import SolarNoSellStrategy if not needed to avoid 'astral' depenency if not needed.
					# pylint: disable=import-outside-toplevel
					from openhems.modules.energy_strategy.solarnosell_strategy import SolarNoSellStrategy
					self.strategies.append(
							SolarNoSellStrategy(
								mylogger, self.network, server_conf, strategy_params,
								strategy_id=strategy_id)
					)
				else:
					msg = f"OpenHEMSServer() : Unknown strategy '{strategy}'"
					self.logger.critical(msg)
					throw_err = msg
			except (ConfigurationException, CastException) as e:
				msg = f"Error initializing strategy '{strategy_id}': {e.message}"
				throw_err = msg
			if throw_err is not None:
				self.logger.error(throw_err)
				self.warning_messages.append(throw_err)

	def get_warning_messages(self):
		"""
		Return warning messages to display on dashboard.
		"""
		return self.warning_messages + self.network.get_warning_messages()

	def _init_decrement_time_callbacks(self):
		"""
		Initialize the decrement time callbacks with node we can't initialize before.
		"""
		for node in self.network.get_all("switch"):
			if isinstance(node, FeedbackSwitch):
				# We need to always check min/max sensor value
				self.register_decrement_time(node)
			constraints = node.get_constraints()
			if constraints is not None:
				# We need to always check specific contraints like min/maxPower, maxDurationOn/Off
				self.register_decrement_time(constraints)


	def get_schedule(self):
		"""
		Return scheduled planning.
		"""
		schedule = {}
		for strategy in self.strategies:
			nodes = strategy.get_schedulable_nodes()
			for node in nodes:
				myid = node.id
				sc = node.get_schedule()
				if sc is not None:
					# A feedback switch regulates itself on its sensor.
					sc.modes = list(strategy.PROGRAM_MODES) if not isinstance(node, FeedbackSwitch) \
						else sc.modes
					schedule[myid] = sc
		return schedule

	def _past_timeline(self, now, hours_back):
		"""
		Periods when devices were on, from the recorded switch events.
		"""
		repository = self._db_server.getRepository()
		if repository is None:
			return []
		start = now - datetime.timedelta(hours=hours_back)
		opened = {} # device => on event
		periods = []
		for event in repository.get_events(start=start, end=now):
			if event.type==EventType.SWITCH_ON:
				opened.setdefault(event.device, event)
			else:
				on = opened.pop(event.device, None)
				# Off without seen "on" : it was on since before the window.
				periods.append((event.device, on.timestamp if on else start, event.timestamp,
					on.source if on else event.source, on.reason if on else event.reason))
		for device, on in opened.items(): # Still on
			periods.append((device, on.timestamp, now, on.source, on.reason))
		return [{"device": device, "start": begin.isoformat(), "end": end.isoformat(),
			"kind": "past", "source": source or "", "reason": reason or ""}
			for device, begin, end, source, reason in periods]

	def _plan_timeline(self, now):
		"""
		Periods when strategies plan to run devices
		 (Strategies which don't plan, return nothing).
		"""
		timeline = []
		for strategy in self.strategies:
			try:
				periods = strategy.get_planned_periods(now)
			except RECOVERABLE_ERRORS as e:
				self.logger.error("Fail to get planned periods of '%s' : %s",
					strategy.strategy_id, e)
				continue
			for node_id, begin, end in periods:
				timeline.append({"device": node_id, "start": begin.isoformat(),
					"end": end.isoformat(), "kind": "plan",
					"source": strategy.strategy_id, "reason": ""})
		return timeline

	def get_plan_bounds(self):
		"""
		When the planned devices are expected to start and to finish (There can be pauses
		 between), for the programming page. Never raise.
		:return: {device: {"start": ISO date, "end": ISO date, "running": bool}}.
		 "running" is True if the plan wants the device on now.
		"""
		now = self.get_time()
		bounds = {}
		try:
			for period in self._plan_timeline(now):
				bound = bounds.setdefault(period["device"],
					{"start": period["start"], "end": period["end"]})
				bound["start"] = min(bound["start"], period["start"])
				bound["end"] = max(bound["end"], period["end"])
		except RECOVERABLE_ERRORS as e:
			self.logger.error("Fail to get plan bounds : %s", e)
			return {}
		for bound in bounds.values():
			bound["running"] = bound["start"] <= now.isoformat()
		return bounds

	def get_timeline(self, hours_back=24):
		"""
		Return the past (switch events) and futur (plans) periods of devices activity,
		 for the web timeline. Never raise.
		"""
		now = self.get_time()
		try:
			return self._past_timeline(now, hours_back) + self._plan_timeline(now)
		except RECOVERABLE_ERRORS as e:
			self.logger.error("Fail to build timeline : %s", e)
			return []

	def register_decrement_time(self, node, register:bool=True):
		"""
		Register a node witch will decrement time.
		"""
		if register:
			self.logger.debug("Register decrement time for node '%s'", node)
			self._decrement_time_callbacks[id(node)] = node
		else:
			self.logger.debug("Unregister decrement time for node '%s'", node)
			self._decrement_time_callbacks.pop(id(node))

	def get_network(self):
		"""
		Return network.
		"""
		return self.network

	def get_time(self):
		"""
		Return current time
		"""
		if self._now:
			return self._now
		# Case FakeNetwork.
		return self.network.get_time()

	def get_cycle_id(self):
		"""
		Return cycle id.
		"""
		return self._cycle_id

	def decrement_time(self, duration):
		"""
		Decrement time from all objects neither the type (Thanks Python ;) )
		"""
		self.logger.debug("decrementTime(%s)", duration)
		for node in list(self._decrement_time_callbacks.values()):
			self.logger.debug(" - for '%s'", node)
			try:
				node.decrement_time(duration)
			except ConstraintsException as e:
				self.logger.error("Constraint error : %s", e.message)
				if self.logger.isEnabledFor(logging.DEBUG):
					self.logger.exception(e)
				self.network.notify(
					f"Constraint error: {e.message}"
				)

	def check(self):
		""""
		For safety, Avoid over-load, check margin power.
		If margin power is used, we switch off devices (see Arbiter.checkOverload())
		"""
		return self.network.arbiter.check_overload()


	def loop(self, now=None):
		"""
		It's the content of each loop.
		If loop delay=0, we consider that we never sleep (For test or reactivity).
		"""
		if now is None:
			now = datetime.datetime.now()
		if self._now is None:
			loop_delay = 0
		else:
			loop_delay = now - self._now
			loop_delay = loop_delay.total_seconds()
		self._cycle_id += 1
		self._now = now
		# self.logger.debug("OpenHEMSServer.loop(%s)", now)
		self._source = "openhems"
		self.network.update_states()
		self._source = "overload"
		self.check()
		self._source = "constraint"
		self.decrement_time(loop_delay)
		time2wait = 86400
		for strategy in self.strategies:
			self._source = strategy.strategy_id
			t = strategy.update_network(loop_delay, now)
			time2wait = min(t, time2wait)
		# Strategies only asked : the arbiter decides what is done.
		self._source = "arbiter"
		self.network.arbiter.apply()
		self._source = "openhems"
		self._db_server.loop(now)
		if self._allow_sleep and time2wait > 0:
			self.logger.info("Loop sleep(%d min)", round(time2wait/60))
			time.sleep(time2wait)

	# pylint: disable=too-many-branches
	def run(self, loop_delay=0):
		"""
		Run an infinite loop
		 where each loop shouldn't last more than loopDelay
		 and will never last less than loopDelay
		If loop delay=0, we consider that we never sleep (For test or reactivity).
		"""
		if loop_delay==0:
			loop_delay = self._loop_delay
		nextloop = time.time() + loop_delay
		while True:
			# pylint: disable=too-many-branches
			# self.network.notify("OpenHEMS is running")
			try:
				self.loop()
			except HomeStateUpdaterException as e:
				# at least HomeStateUpdaterException, CastException, HomeStateUpdaterException
				self.logger.error("Fail update network : %s", e)
				if self.logger.isEnabledFor(logging.DEBUG):
					self.logger.exception(e)
				if e.code == CastException.UNAVAILABLE:
					self.network.notify(
						"Could you solve that problem? It seam we can't get information from "
						+ e.message
					)
				self.network.notify("Fail update network : "+e.message)
			except ConstraintsException as e:
				self.logger.error("Constraint error : %s", e.message)
				if self.logger.isEnabledFor(logging.DEBUG):
					self.logger.exception(e)
				self.network.notify(
					f"Constraint error : {e.message}"
				)
			except RECOVERABLE_ERRORS as e:
				self.logger.error("Fail update network : %s", str(e))
				if self.logger.isEnabledFor(logging.DEBUG):
					self.logger.exception(e)
			t = time.time()
			if t<nextloop:
				self.logger.debug("OpenHEMSServer.run() : sleep(%.2f min)", (nextloop-t)/60)
				time.sleep(nextloop-t)
				t = time.time()
			elif t>nextloop:
				self.logger.warning("OpenHomeEnergyManagement::run() "
					": missing time for loop : %d seconds", (nextloop-t))
			nextloop = t + loop_delay
