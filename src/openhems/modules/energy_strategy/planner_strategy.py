"""
Cost-based strategy : plans when to run each scheduled device to pay the least,
then follows the plan.

Principle (see openhems.modules.planner) :
 - Planning (every `freq` minutes, and each time a device is scheduled or its duration changes) :
   with the electricity prices of the contract, a solar forecast and the forecast of
   other consumptions (both from the history recorded by OpenHEMS), the cheapest time slots
   which finish before the deadline are chosen for each scheduled device, by priority,
   within the power the grid can supply.
 - Each cycle : devices which should run now are asked to be switched on, the others to be
   switched off. The arbiter decides what is really done.
It needs nothing external (no EMHASS, no Internet), but the history for the forecasts.

#DONE: Implemented - Call - Conf - TestAuto - RunOk : 4/6
"""
import datetime
import time
from openhems.modules.network.feedback_switch import FeedbackSwitch
from openhems.modules.network import Network, Switch
from openhems.modules.persistence import OptimizationRun
from openhems.modules.planner import (
<<<<<<< HEAD
	Need, HistoryProfile, buildSlots, trimSlots, makePlan
=======
	Need, HistoryProfile, buildSlots, makePlan
>>>>>>> dev
)
from openhems.modules.util import ConfigurationManager
from .energy_strategy import EnergyStrategy


class PlannerStrategy(EnergyStrategy):
	"""
	Plan scheduled devices on the cheapest time slots, see module documentation.
	Parameters :
	 - freq : minutes between two plannings (15)
	 - slot : minutes of a time slot (30)
	 - horizonHours : how far we plan, for devices without deadline (24)
<<<<<<< HEAD
	 - startPenalty : cost of a start, to avoid cutting a plan in many short runs (0.001).
	   0 allows any cut: with 'slot: 15' a device can run a quarter here, an hour later...
=======
	 - startPenalty : cost of a start, to avoid cutting a plan in many short runs (0.001)
>>>>>>> dev
	 - historyDays : days of history used for forecasts (7)
	"""

	def __init__(self, mylogger, network: Network,
			configurationGlobal:ConfigurationManager, configurationStrategy:dict,
			*, strategyId:str="planner"):
		del configurationGlobal
		freq = int(configurationStrategy.get("freq") or 15)
		super().__init__(strategyId, network, mylogger, evalFrequency=freq)
		self.slotMinutes = int(configurationStrategy.get("slot") or 30)
		self.horizonHours = float(configurationStrategy.get("horizonHours") or 24)
<<<<<<< HEAD
		startPenalty = configurationStrategy.get("startPenalty")
		self.startPenalty = 0.001 if startPenalty is None else float(startPenalty) # 0 is valid
		self.historyDays = int(configurationStrategy.get("historyDays") or 7)
		self.plan = None
		self._planInputs = None # Inputs of the plan, to not plan again if nothing changed
=======
		self.startPenalty = float(configurationStrategy.get("startPenalty") or 0.001)
		self.historyDays = int(configurationStrategy.get("historyDays") or 7)
		self.plan = None
>>>>>>> dev
		self.logger.info("PlannerStrategy(freq=%s, slot=%s, horizon=%sh)",
			freq, self.slotMinutes, self.horizonHours)

	def _repository(self):
		"""
		The history, None if not available.
		"""
		server = getattr(self.network, "server", None)
		if server is None:
			return None
		return server.getBDServer().getRepository()

	def _price(self, function, default):
		"""
		Return a function giving a price at a time : the last known price if the contract fails
		 (Exp: Tempo color of the day after tomorrow is unknown).
		"""
		last = [default]
		def price(when):
			# pylint: disable=broad-exception-caught
			try:
				last[0] = function(attime=when)
			except Exception as e:
				self.logger.debug("PlannerStrategy : no price at %s (%s)", when, e)
			return last[0]
		return price

	@staticmethod
	def _isPlannable(node) -> bool:
		"""
		Only simple switches : feedback switches (and heating) regulate themselves.
		"""
		return isinstance(node, Switch) and not isinstance(node, FeedbackSwitch)

	def _needs(self, now, firstSlotEnd):
		"""
		Scheduled devices, as needs for the planner.
		"""
		needs = []
		for node in self.getNodes():
			if not self._isPlannable(node) or not node.isScheduled():
				continue
			schedule = node.getSchedule()
			deadline = schedule.timeout if isinstance(schedule.timeout, datetime.datetime) else None
			if deadline is not None and deadline<=now:
				deadline = firstSlotEnd # Late : as soon as possible
			constraints = node.getConstraints()
			minRun = constraints.durationConstraint.minOn if constraints is not None else None
			needs.append(Need(node.id, node.getMaxPower(), schedule.duration, node.getPriority(),
				deadline, minRun or 0, node.isOn()))
		return needs

	def _liveBase(self):
		"""
		Power consumed now by what is not switched by OpenHEMS.
		"""
		network = self.network
		devices = sum(node.getCurrentPower() for node in network.getAll("out"))
		base = network.getCurrentPower("publicpowergrid") + network.getCurrentPower("solarpanel")
		return max(0.0, base - devices)

<<<<<<< HEAD
	@staticmethod
	def _inputs(now, needs, slots, gridLimit):
		"""
		What the plan depends on, to know if planning again could give another result.
		The remaining duration is not part of it: it decreases while a device runs (as planned),
		 and its real changes are seen by check() (evalForced).
		 The first slot is usable only while at least half of it is left.
		"""
		firstUsable = slots[0].end - max(now, slots[0].start) >= (slots[0].end - slots[0].start) / 2
		return (
			tuple((n.id, n.power, n.priority, n.deadline, n.minRun) for n in needs),
			tuple((slot.start, slot.end, slot.buy, slot.sell) for slot in slots),
			round(gridLimit), firstUsable)

	def eval(self):
		"""
		Plan the scheduled devices, except if nothing changed since the last plan
		 (same needs, prices and limits): the plan is kept, nothing is recomputed.
=======
	def eval(self):
		"""
		Plan the scheduled devices.
>>>>>>> dev
		"""
		now = self.evalTime if self.evalTime is not None else datetime.datetime.now()
		started = time.time()
		network = self.network
		slots = buildSlots(now, self.horizonHours, self.slotMinutes,
			self._price(network.getPrice, 0.0), self._price(network.getSellPrice, 0.0))
<<<<<<< HEAD
		# Dynamic contracts (EPEX Spot) know the prices of tomorrow only after 13h.
		slots = trimSlots(slots, network.getKnownPriceUntil(now))
		gridLimit = network.getMaxPowerProduction("publicpowergrid") \
			- network.getMarginPower("publicpowergrid")
		needs = self._needs(now, slots[0].end)
		inputs = self._inputs(now, needs, slots, gridLimit)
		if not self.evalForced and self.plan is not None and inputs==self._planInputs:
			self.logger.debug("PlannerStrategy : nothing changed, the plan is kept.")
			return
=======
>>>>>>> dev
		profile = HistoryProfile(self.slotMinutes).fit(self._repository(), now, self.historyDays)
		liveBase = self._liveBase()
		for slot in slots:
			middle = slot.start + (slot.end - slot.start) / 2
			solar = profile.solar(middle)
			base = profile.base(middle)
			slot.solar = solar if solar is not None else 0.0
			slot.base = base if base is not None else liveBase
<<<<<<< HEAD
		self.plan = makePlan(now, needs, slots, gridLimit, self.startPenalty)
		self._planInputs = inputs
=======
		gridLimit = network.getMaxPowerProduction("publicpowergrid") \
			- network.getMarginPower("publicpowergrid")
		needs = self._needs(now, slots[0].end)
		self.plan = makePlan(now, needs, slots, gridLimit, self.startPenalty)
>>>>>>> dev
		self._log(needs)
		self._record(now, started)

	def _log(self, needs):
		"""
		Say what is planned.
		"""
		for need in needs:
			plan = self.plan.nodes[need.id]
			periods = ", ".join(f"{start:%d/%m %H:%M}-{end:%H:%M}"
				for start, end in self.plan.periods(need.id))
			self.logger.info("Plan '%s' (%ds before %s) : %s (cost %.3f)",
				need.id, need.duration, need.deadline, periods or "no slot", plan.cost)
			if plan.shortfall>0:
				self.logger.warning(
					"Plan '%s' : %ds can't be planned before the deadline %s.",
					need.id, plan.shortfall, need.deadline)

	def _record(self, now, started):
		"""
		Keep a trace of the planning in history (Never raise).
		"""
		repository = self._repository()
		if repository is None or not self.plan.nodes:
			return
		# pylint: disable=broad-exception-caught
		try:
			repository.save_optimization(OptimizationRun(
				None, now, now, self.strategyId,
				int((time.time() - started) * 1000), self.plan.cost))
		except Exception as e:
			self.logger.debug("PlannerStrategy : fail to record the plan : %s", e)

<<<<<<< HEAD
	def getPlannedPeriods(self, now):
		"""
		Periods of the current plan (See EnergyStrategy.getPlannedPeriods()).
		"""
		if self.plan is None:
			return []
		return [(nodeId, max(start, now), end)
			for nodeId in self.plan.nodes
			for start, end in self.plan.periods(nodeId) if end>now]

=======
>>>>>>> dev
	def apply(self, cycleDuration, now):
		"""
		Ask for the state the plan wants now. The arbiter decides.
		"""
		if self.plan is None:
			return cycleDuration
		for node in self.getNodes():
			if self._isPlannable(node):
				self.switchSchedulable(node, self.plan.isOn(node.id, now))
		return cycleDuration
