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
	CastException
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

	def __init__(self, mylogger, network, serverConf:ConfigurationManager, allowSleep=False) -> None:
		self.logger = mylogger
		self.network = network
		self.network.server = self
		self._loopDelay = serverConf.get("server.loopDelay")
		self.strategies = []
		self._cycleId = -1 # used for cache (if loopNb didn't move, get from cache)
		self._allowSleep = allowSleep
		self._now = None # Current timestamp: Can be fake on simulation/tests mode.
		self._source = "openhems" # Who is acting: strategy id, "overload", "constraint"... (History)
		# "Nodes" to call decrementTime() to manage their time/constraints
		self.warningMessages = []
		self._decrementTimeCallbacks = {}
		# pylint: disable=invalid-name
		self._db_server = OpenHEMSDBServer(network, mylogger, serverConf)
		self._initDecrementTimeCallbacks()
		self._initStrategies(mylogger, serverConf)
		# First strategies of the configuration have precedence when sources disagree.
		self.network.arbiter.setPrecedence([strategy.strategyId for strategy in self.strategies])

	def setSource(self, source):
		"""
		Set who is acting now (The arbiter does it while it executes a request).
		"""
		self._source = source

	def getSource(self):
		"""
		Return who is acting now (strategy id, 'overload'...). Recorded with switching decisions.
		"""
		return self._source

	def getBDServer(self):
		"""
		Get DB server to get/update DB on precise cases.
		"""
		return self._db_server



	def _initStrategies(self, mylogger, serverConf):
		"""
		Initialize the strategies.
		"""
		for strategyParams in serverConf.get("server.strategies"):
			strategy = strategyParams.get("class", "").lower()
			strategyId = strategyParams.get("id", strategy)
			throwErr = None
			try:
				if strategy=="offpeak":
					self.strategies.append(OffPeakStrategy(mylogger, self.network, strategyId))
				elif strategy=="switchoff":
					offhoursrange = strategyParams.get('offhours', "[22h-6h]")
					condition = strategyParams.get('condition', True)
					reverse = CastUtililty.toTypeBool(strategyParams.get('reverse', False))
					strategyObj = SwitchoffStrategy(mylogger, self.network, strategyId,
									offhoursrange, reverse=reverse, condition=condition)
					self.strategies.append(strategyObj)
				elif strategy=="emhass":
					# pylint: disable=import-outside-toplevel
					# Avoid to import EmhassStrategy and all it's dependances when no needs.
					from openhems.modules.energy_strategy.emhass_strategy import EmhassStrategy
					self.strategies.append(
						EmhassStrategy(mylogger, self.network, serverConf, strategyParams,
						strategyId=strategyId))
				elif strategy=="planner":
					self.strategies.append(
						PlannerStrategy(mylogger, self.network, serverConf, strategyParams,
						strategyId=strategyId))
				elif strategy=="annealing":
					self.strategies.append(
							SimulatedAnnealingStrategy(
								mylogger, self.network, serverConf, strategyParams,
								strategyId=strategyId)
					)
				elif strategy in ["nosell", "nobuy", "ratiosellbuy"]:
					# Do not import SolarNoSellStrategy if not needed to avoid 'astral' depenency if not needed.
					# pylint: disable=import-outside-toplevel
					from openhems.modules.energy_strategy.solarnosell_strategy import SolarNoSellStrategy
					self.strategies.append(
							SolarNoSellStrategy(
								mylogger, self.network, serverConf, strategyParams,
								strategyId=strategyId)
					)
				else:
					msg = f"OpenHEMSServer() : Unknown strategy '{strategy}'"
					self.logger.critical(msg)
					throwErr = msg
			except (ConfigurationException, CastException) as e:
				msg = f"Error initializing strategy '{strategyId}': {e.message}"
				throwErr = msg
			if throwErr is not None:
				self.logger.error(throwErr)
				self.warningMessages.append(throwErr)

	def getWarningMessages(self):
		"""
		Return warning messages to display on dashboard.
		"""
		return self.warningMessages + self.network.getWarningMessages()

	def _initDecrementTimeCallbacks(self):
		"""
		Initialize the decrement time callbacks with node we can't initialize before.
		"""
		for node in self.network.getAll("switch"):
			if isinstance(node, FeedbackSwitch):
				# We need to always check min/max sensor value
				self.registerDecrementTime(node)
			constraints = node.getConstraints()
			if constraints is not None:
				# We need to always check specific contraints like min/maxPower, maxDurationOn/Off
				self.registerDecrementTime(constraints)


	def getSchedule(self):
		"""
		Return scheduled planning.
		"""
		schedule = {}
		for strategy in self.strategies:
			nodes = strategy.getSchedulableNodes()
			for node in nodes:
				myid = node.id
				sc = node.getSchedule()
				if sc is not None:
					schedule[myid] = sc
		return schedule

	def _pastTimeline(self, now, hoursBack):
		"""
		Periods when devices were on, from the recorded switch events.
		"""
		repository = self._db_server.getRepository()
		if repository is None:
			return []
		start = now - datetime.timedelta(hours=hoursBack)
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

	def _planTimeline(self, now):
		"""
		Periods when strategies plan to run devices
		 (Strategies which don't plan, return nothing).
		"""
		timeline = []
		for strategy in self.strategies:
			try:
				periods = strategy.getPlannedPeriods(now)
			except Exception as e: # pylint: disable=broad-exception-caught
				self.logger.error("Fail to get planned periods of '%s' : %s",
					strategy.strategyId, e)
				continue
			for nodeId, begin, end in periods:
				timeline.append({"device": nodeId, "start": begin.isoformat(),
					"end": end.isoformat(), "kind": "plan",
					"source": strategy.strategyId, "reason": ""})
		return timeline

	def getTimeline(self, hoursBack=24):
		"""
		Return the past (switch events) and futur (plans) periods of devices activity,
		 for the web timeline. Never raise.
		"""
		now = self.getTime()
		try:
			return self._pastTimeline(now, hoursBack) + self._planTimeline(now)
		except Exception as e: # pylint: disable=broad-exception-caught
			self.logger.error("Fail to build timeline : %s", e)
			return []

	def registerDecrementTime(self, node, register:bool=True):
		"""
		Register a node witch will decrement time.
		"""
		if register:
			self.logger.debug("Register decrement time for node '%s'", node)
			self._decrementTimeCallbacks[id(node)] = node
		else:
			self.logger.debug("Unregister decrement time for node '%s'", node)
			self._decrementTimeCallbacks.pop(id(node))

	def getNetwork(self):
		"""
		Return network.
		"""
		return self.network

	def getTime(self):
		"""
		Return current time
		"""
		if self._now:
			return self._now
		# Case FakeNetwork.
		return self.network.getTime()

	def getCycleId(self):
		"""
		Return cycle id.
		"""
		return self._cycleId

	def decrementTime(self, duration):
		"""
		Decrement time from all objects neither the type (Thanks Python ;) )
		"""
		self.logger.debug("decrementTime(%s)", duration)
		for node in list(self._decrementTimeCallbacks.values()):
			self.logger.debug(" - for '%s'", node)
			try:
				node.decrementTime(duration)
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
		return self.network.arbiter.checkOverload()


	def loop(self, now=None):
		"""
		It's the content of each loop.
		If loop delay=0, we consider that we never sleep (For test or reactivity).
		"""
		if now is None:
			now = datetime.datetime.now()
		if self._now is None:
			loopDelay = 0
		else:
			loopDelay = now - self._now
			loopDelay = loopDelay.total_seconds()
		self._cycleId += 1
		self._now = now
		# self.logger.debug("OpenHEMSServer.loop(%s)", now)
		self._source = "openhems"
		self.network.updateStates()
		self._source = "overload"
		self.check()
		self._source = "constraint"
		self.decrementTime(loopDelay)
		time2wait = 86400
		for strategy in self.strategies:
			self._source = strategy.strategyId
			t = strategy.updateNetwork(loopDelay, now)
			time2wait = min(t, time2wait)
		# Strategies only asked : the arbiter decides what is done.
		self._source = "arbiter"
		self.network.arbiter.apply()
		self._source = "openhems"
		self._db_server.loop(now)
		if self._allowSleep and time2wait > 0:
			self.logger.info("Loop sleep(%d min)", round(time2wait/60))
			time.sleep(time2wait)

	# pylint: disable=too-many-branches
	def run(self, loopDelay=0):
		"""
		Run an infinite loop
		 where each loop shouldn't last more than loopDelay
		 and will never last less than loopDelay
		If loop delay=0, we consider that we never sleep (For test or reactivity).
		"""
		if loopDelay==0:
			loopDelay = self._loopDelay
		nextloop = time.time() + loopDelay
		while True:
			# pylint: disable=broad-exception-caught, too-many-branches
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
			except Exception as e:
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
			nextloop = t + loopDelay
