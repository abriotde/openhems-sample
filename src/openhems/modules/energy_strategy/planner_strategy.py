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
 - With `surplus` enabled, a scheduled device can also run outside of its plan when there is
   enough real solar surplus (see surplus_reaction.py).
It needs nothing external (no EMHASS, no Internet), but the history for the forecasts.

#DONE: Implemented - Call - Conf - TestAuto - RunOk : 4/6
"""
import datetime
import time
from openhems.modules.network.feedback_switch import FeedbackSwitch
from openhems.modules.network import Network, Switch
from openhems.modules.network.schedule import ScheduleMode
from openhems.modules.persistence import OptimizationRun
from openhems.modules.planner import (
	Need, HistoryProfile, get_driver, build_slots, trim_slots, make_plan
)
from openhems.modules.util import CastUtililty, ConfigurationManager, RECOVERABLE_ERRORS
from .energy_strategy import EnergyStrategy
from .surplus_reaction import SurplusReaction


class PlannerStrategy(EnergyStrategy):
	"""
	Plan scheduled devices on the cheapest time slots, see module documentation.
	Parameters :
	 - freq : minutes between two plannings (15)
	 - slot : minutes of a time slot (30)
	 - horizonHours : how far we plan, for devices without deadline (24)
	 - startPenalty : cost of a start, to avoid cutting a plan in many short runs (0.001).
	   0 allows any cut: with 'slot: 15' a device can run a quarter here, an hour later...
	 - historyDays : days of history used for forecasts (7)
	Devices programmed for the "cheapest" periods are not planned: they run whenever the price
	 is the lowest of the next 24 hours, or there is solar surplus.
	 - surplus : run scheduled devices outside of the plan if there is solar surplus (False)
	 - surplusDelay : seconds a surplus must last to start a device, or miss to stop it (120)
	"""
	PROGRAM_MODES = EnergyStrategy.PROGRAM_MODES + (ScheduleMode.CHEAPEST,)

	def __init__(self, mylogger, network: Network,
			configuration_global:ConfigurationManager, configurationStrategy:dict,
			*, strategy_id:str="planner"):
		freq = int(configurationStrategy.get("freq") or 15)
		super().__init__(strategy_id, network, mylogger, eval_frequency=freq)
		self.slot_minutes = int(configurationStrategy.get("slot") or 30)
		self.horizon_hours = float(configurationStrategy.get("horizonHours") or 24)
		start_penalty = configurationStrategy.get("startPenalty")
		self.start_penalty = 0.001 if start_penalty is None else float(start_penalty) # 0 is valid
		self.history_days = int(configurationStrategy.get("historyDays") or 7)
		# Surplus for all scheduled devices (else only for those programmed as 'cheapest')
		self.surplus_for_all = CastUtililty.to_type_bool(
			configurationStrategy.get("surplus") or False)
		delay = configurationStrategy.get("surplusDelay")
		self.surplus = SurplusReaction(network, self.logger,
			120 if delay is None else int(delay),
			slot_minutes=self.slot_minutes, horizon_hours=self.horizon_hours)
		# Consumption of the house from an external source (see section 'driver'), for users
		# without instantaneous power. None if there is not.
		self.driver = get_driver(configuration_global, days=self.history_days, logger=self.logger)
		self.plan = None
		self._anchors = {} # node id => (schedule, time it was first planned)
		self._plan_inputs = None # Inputs of the plan, to not plan again if nothing changed
		self.logger.info("PlannerStrategy(freq=%s, slot=%s, horizon=%sh)",
			freq, self.slot_minutes, self.horizon_hours)

	def _repository(self):
		"""
		The history, None if not available.
		"""
		server = getattr(self.network, "server", None)
		if server is None:
			return None
		return server.get_bd_server().getRepository()

	def _driver_base(self, now):
		"""
		Usual consumption of the house by slot of the day from the Linky meter (driver),
		 {} if it is not configured or not available.
		"""
		if self.driver is None:
			return {}
		try:
			self.driver.refresh(now)
		except RECOVERABLE_ERRORS as e:
			self.logger.error("PlannerStrategy : driver failed : %s", e)
		return self.driver.mean_by_slot(self.slot_minutes)

	def _price(self, function, default):
		"""
		Return a function giving a price at a time : the last known price if the contract fails
		 (Exp: Tempo color of the day after tomorrow is unknown).
		"""
		last = [default]
		def price(when):
			try:
				last[0] = function(attime=when)
			except RECOVERABLE_ERRORS as e:
				self.logger.debug("PlannerStrategy : no price at %s (%s)", when, e)
			return last[0]
		return price

	@staticmethod
	def _is_plannable(node) -> bool:
		"""
		Only simple switches : feedback switches (and heating) regulate themselves.
		"""
		return isinstance(node, Switch) and not isinstance(node, FeedbackSwitch)

	def _default_deadline(self, node, schedule, now):
		"""
		Deadline of a device programmed without one : the horizon, counted from the first time
		 we see this programming. It must not slide with the time : else, each evening the
		 cheapest night would be the next one (Exp: Tempo, blue tomorrow) and the device
		 would wait forever. Once it is reached, the device is "late" and runs as soon as possible.
		"""
		anchor = self._anchors.get(node.id)
		if anchor is None or anchor[0] is not schedule:
			anchor = (schedule, now)
			self._anchors[node.id] = anchor
		return anchor[1] + datetime.timedelta(hours=self.horizon_hours)

	def _needs(self, now, first_slot_end):
		"""
		Scheduled devices, as needs for the planner.
		"""
		needs = []
		planned_ids = set()
		for node in self.get_nodes():
			if not self._is_plannable(node) or not node.is_scheduled():
				continue
			schedule = node.get_schedule()
			if not schedule.is_planned:
				continue
			planned_ids.add(node.id)
			if isinstance(schedule.timeout, datetime.datetime):
				deadline = schedule.timeout
			else:
				deadline = self._default_deadline(node, schedule, now)
			if deadline is not None and deadline<=now:
				deadline = first_slot_end # Late : as soon as possible
			constraints = node.get_constraints()
			min_run = constraints.duration_constraint.min_on if constraints is not None else None
			min_run = max(min_run or 0, schedule.get_min_run())
			needs.append(Need(node.id, node.get_max_power(), schedule.duration, node.get_priority(),
				deadline, min_run or 0, node.is_on()))
		for node_id in list(self._anchors):
			if node_id not in planned_ids: # Not programmed anymore
				del self._anchors[node_id]
		return needs

	def _is_cheapest(self, now) -> bool:
		"""
		:return: True if the price now is the lowest of the next 24 hours
		 (For dynamic prices: if we are in the off-peak slots of the contract).
		"""
		grid = self.network.get_publicpowergrid()
		if grid is None:
			return False # Without grid, only the solar surplus
		contract = grid.get_contract()
		try:
			if hasattr(contract, "get_offpeak_slots"):
				return contract.in_offpeak_range(now, now)
			slots = build_slots(now, 24, self.slot_minutes,
				lambda t: contract.get_price(attime=t), lambda t: 0.0)
			slots = trim_slots(slots, contract.get_known_until(now))
			return contract.get_price(attime=now) <= min(s.buy for s in slots) + 1e-9
		except RECOVERABLE_ERRORS as e:
			self.logger.debug("PlannerStrategy : no price (%s)", e)
			return False

	def _wanted_by_plan(self, node, now) -> bool:
		schedule = node.get_schedule()
		if not schedule.is_planned:
			return node.is_scheduled() and self._is_cheapest(now)
		return self.plan.is_on(node.id, now)

	def _live_base(self):
		"""
		Power consumed now by what is not switched by OpenHEMS.
		"""
		network = self.network
		devices = sum(node.get_current_power() for node in network.get_all("out"))
		base = network.get_current_power("publicpowergrid") + network.get_current_power("solarpanel")
		return max(0.0, base - devices)

	@staticmethod
	def _inputs(now, needs, slots, grid_limit):
		"""
		What the plan depends on, to know if planning again could give another result.
		The remaining duration is not part of it: it decreases while a device runs (as planned),
		 and its real changes are seen by check() (evalForced).
		 The first slot is usable only while at least half of it is left.
		"""
		first_usable = slots[0].end - max(now, slots[0].start) >= (slots[0].end - slots[0].start) / 2
		return (
			tuple((n.id, n.power, n.priority, n.deadline, n.min_run) for n in needs),
			tuple((slot.start, slot.end, slot.buy, slot.sell) for slot in slots),
			round(grid_limit), first_usable)

	def eval(self):
		"""
		Plan the scheduled devices, except if nothing changed since the last plan
		 (same needs, prices and limits): the plan is kept, nothing is recomputed.
		"""
		now = self.eval_time if self.eval_time is not None else datetime.datetime.now()
		started = time.time()
		network = self.network
		slots = build_slots(now, self.horizon_hours, self.slot_minutes,
			self._price(network.get_price, 0.0), self._price(network.get_sell_price, 0.0))
		# Dynamic contracts (EPEX Spot) know the prices of tomorrow only after 13h.
		slots = trim_slots(slots, network.get_known_price_until(now))
		grid_limit = network.get_max_power_production("publicpowergrid") \
			- network.get_margin_power("publicpowergrid")
		needs = self._needs(now, slots[0].end)
		inputs = self._inputs(now, needs, slots, grid_limit)
		if not self.eval_forced and self.plan is not None and inputs==self._plan_inputs:
			self.logger.debug("PlannerStrategy : nothing changed, the plan is kept.")
			return
		profile = HistoryProfile(self.slot_minutes, self._driver_base(now))
		profile.fit(self._repository(), now, self.history_days)
		live_base = self._live_base()
		for slot in slots:
			middle = slot.start + (slot.end - slot.start) / 2
			solar = profile.solar(middle)
			base = profile.base(middle)
			slot.solar = solar if solar is not None else 0.0
			slot.base = base if base is not None else live_base
		self.plan = make_plan(now, needs, slots, grid_limit, self.start_penalty)
		self._plan_inputs = inputs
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
		try:
			repository.save_optimization(OptimizationRun(
				None, now, now, self.strategy_id,
				int((time.time() - started) * 1000), self.plan.cost))
		except RECOVERABLE_ERRORS as e:
			self.logger.debug("PlannerStrategy : fail to record the plan : %s", e)

	def get_planned_periods(self, now):
		"""
		Periods of the current plan (See EnergyStrategy.getPlannedPeriods()).
		"""
		if self.plan is None:
			return []
		return [(node_id, max(start, now), end)
			for node_id in self.plan.nodes
			for start, end in self.plan.periods(node_id) if end>now]

	def apply(self, cycle_duration, now):
		"""
		Ask for the state the plan wants now. The arbiter decides.
		"""
		if self.plan is None:
			return cycle_duration
		nodes = [node for node in self.get_nodes() if self._is_plannable(node)]
		planned = {node.id: self._wanted_by_plan(node, now) for node in nodes}
		on_surplus = set()
		candidates = [node for node in nodes
			if self.surplus_for_all or not node.get_schedule().is_planned]
		if candidates:
			on_surplus, stopped = self.surplus.update(candidates, planned, now)
			if stopped:
				# The device ran outside of its plan : plan again what is left.
				self.next_eval_date = None
		for node in nodes:
			if node.id in on_surplus:
				self.switch_schedulable(node, True, reason="Solar surplus")
			else:
				self.switch_schedulable(node, planned[node.id])
		return cycle_duration
