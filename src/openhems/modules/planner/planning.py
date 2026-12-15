"""
Cost-based planning of flexible loads. No dependency on the rest of OpenHEMS.

A *need* is what a user asks : "this device must run `duration` seconds before `deadline`".
The planner cuts the time into slots, each with a price, and chooses for every device the
cheapest slots which finish in time, as long as the grid can supply them.

Cost of running a device in a slot :
  - The part of its power covered by the solar surplus forecast (production not used by the
    other consumers) costs the *sell* price : it is what we don't earn by selling it.
  - The rest costs the *buy* price.

Devices are planned by priority : each one reduces the power (and the solar surplus) available
for the next ones, so the plan never asks more than the grid can give.
"""
from dataclasses import dataclass, field
import datetime
import math

INFINITY = float("inf")


@dataclass
class Slot:
	"""
	A period of time, with its prices and forecasts.
	"""
	start: datetime.datetime
	end: datetime.datetime
	buy: float # Price of a bought kWh
	sell: float # Price of a sold kWh (What we don't earn when we consume it)
	solar: float = 0.0 # W produced (forecast)
	base: float = 0.0 # W consumed by devices which are not planned (forecast)

	@property
	def seconds(self) -> float:
		"""
		Duration of the slot.
		"""
		return (self.end - self.start).total_seconds()


@dataclass
class Need:
	"""
	A device which must run `duration` seconds before `deadline`.
	"""
	id: str
	power: float # W
	duration: int # Seconds of running still needed
	priority: int = 50 # The biggest is planned first
	deadline: datetime.datetime = None # None : no deadline, the end of the horizon
	min_run: int = 0 # Seconds : once started, it must run at least this duration
	is_on: bool = False # Already running (so continuing is not a new start)


@dataclass
class NodePlan:
	"""
	When a device should run.
	"""
	id: str
	on: list # One boolean by slot
	cost: float = 0.0 # Estimated cost in the currency of prices
	energy: float = 0.0 # kWh
	shortfall: int = 0 # Seconds which can't be planned before the deadline


@dataclass
class Plan:
	"""
	Result of the planning.
	"""
	created: datetime.datetime
	slots: list
	nodes: dict = field(default_factory=dict) # id => NodePlan

	@property
	def cost(self) -> float:
		"""
		Estimated cost of all the plan.
		"""
		return sum(plan.cost for plan in self.nodes.values())

	def slot_at(self, when):
		"""
		:return: index of the slot containing 'when', None if outside.
		"""
		for i, slot in enumerate(self.slots):
			if slot.start <= when < slot.end:
				return i
		return None

	def is_on(self, node_id, when) -> bool:
		"""
		:return: True if the device should run at 'when'.
		 False if it should not, or if the plan doesn't know (not planned, outside the horizon).
		"""
		plan = self.nodes.get(node_id)
		index = self.slot_at(when)
		if plan is None or index is None:
			return False
		return plan.on[index]

	def periods(self, node_id):
		"""
		:return: List of (start, end) when the device should run (Consecutive slots merged).
		"""
		plan = self.nodes.get(node_id)
		periods = []
		if plan is None:
			return periods
		for slot, on in zip(self.slots, plan.on):
			if not on:
				continue
			if periods and periods[-1][1]==slot.start:
				periods[-1] = (periods[-1][0], slot.end)
			else:
				periods.append((slot.start, slot.end))
		return periods


def build_slots(now, horizon_hours, slot_minutes, buy_price, sell_price):
	"""
	Cut the time from now to now+horizon in slots aligned on the clock
	 (exp: 30 minutes slots start at 10:00, 10:30...), as prices usually change on round hours.
	:param buyPrice: function(datetime) => price of a bought kWh at this time
	:param sellPrice: function(datetime) => price of a sold kWh at this time
	"""
	slot = datetime.timedelta(minutes=slot_minutes)
	midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
	start = midnight + slot * int((now - midnight) / slot)
	count = math.ceil(horizon_hours * 60 / slot_minutes)
	slots = []
	for i in range(count):
		slot_start = start + slot * i
		middle = slot_start + slot / 2
		slots.append(Slot(slot_start, slot_start + slot, buy_price(middle), sell_price(middle)))
	return slots


def trim_slots(slots, known_until):
	"""
	Remove the slots which end after the time until which prices are known:
	 for the others the price is only an estimation, planning on it could make wait for a
	 cheap price which will not exist. The plan is updated when new prices are known.
	 If no slot has a known price (service down), all slots are kept.
	:param knownUntil: datetime, None if all prices are known.
	"""
	if known_until is None:
		return slots
	known = [slot for slot in slots if slot.end<=known_until]
	return known if known else slots


def _add_slot(best, slot_cost, start_penalty):
	"""
	One step of selectSlots() : decide if the next slot is chosen or not.
	:param best: best[j][r] = lowest cost with j slots chosen, r = 0 if the previous is off,
	  else its run length (capped to the minimal one)
	:param slotCost: cost of this slot, None if it is not allowed
	:return: (new best, origin) with origin[j][r] = (previous j, previous r, was chosen)
	"""
	count = len(best) - 1
	run = len(best[0]) - 1
	new = [[INFINITY] * (run + 1) for _ in range(count + 1)]
	origin = [[None] * (run + 1) for _ in range(count + 1)]
	for j, row in enumerate(best):
		for r, cost in enumerate(row):
			if cost==INFINITY:
				continue
			if (r==0 or r>=run) and cost<new[j][0]: # Off : a run must be complete
				new[j][0] = cost
				origin[j][0] = (j, r, False)
			if j<count and slot_cost is not None: # On
				next_run = 1 if r==0 else min(r + 1, run)
				new_cost = cost + slot_cost + (start_penalty if r==0 else 0.0)
				if new_cost<new[j + 1][next_run]:
					new[j + 1][next_run] = new_cost
					origin[j + 1][next_run] = (j, r, True)
	return new, origin


def _backtrack(choices, count, run):
	"""
	:return: sorted indexes of the chosen slots, from the choices done at each step.
	"""
	chosen = []
	j, r = count, run
	for i in range(len(choices) - 1, -1, -1):
		j, r, is_chosen = choices[i][j][r]
		if is_chosen:
			chosen.append(i)
	return sorted(chosen)


def select_slots(costs, allowed, count, min_run=1, *, start_penalty=0.0, was_on=False):
	"""
	Choose `count` slots, the cheapest, among the allowed ones.
	Every run of consecutive chosen slots has at least `minRun` slots
	 (or `count` if it is smaller), and starting a run costs `startPenalty`
	 (Except if the device is already on at the first slot).
	Dynamic programming, so the result is the real optimum.
	:return: sorted list of slot indexes
	"""
	feasible = [i for i in range(len(costs)) if allowed[i]]
	if count<=0:
		return []
	if len(feasible)<=count: # Not enough room : take all we can
		return feasible
	run = min(max(min_run, 1), count) # Run length needed to be allowed to stop
	best = [[INFINITY] * (run + 1) for _ in range(count + 1)] # See _addSlot()
	best[0][run if was_on else 0] = 0.0
	choices = []
	for i, cost in enumerate(costs):
		best, origin = _add_slot(best, cost if allowed[i] else None,
			0.0 if was_on and i==0 else start_penalty)
		choices.append(origin)
	end = min((r for r in range(run + 1) if r==0 or r>=run), key=lambda r: best[count][r])
	if best[count][end]==INFINITY: # Impossible with this run length : ignore it.
		return sorted(sorted(feasible, key=lambda i: costs[i])[:count])
	return _backtrack(choices, count, end)


def _slot_costs(now, need, slots, capacity, surplus):
	"""
	:return: (cost of running the need in each slot, is it possible in each slot)
	"""
	costs = []
	allowed = []
	for i, slot in enumerate(slots):
		left = (slot.end - max(now, slot.start)).total_seconds()
		in_time = need.deadline is None or slot.end<=need.deadline
		allowed.append(left>=slot.seconds/2 and in_time and capacity[i]>=need.power)
		solar = min(need.power, surplus[i])
		price = (solar * slot.sell + (need.power - solar) * slot.buy) / need.power \
			if need.power>0 else 0.0
		# i * 1e-9 : with the same prices, the sooner is the better.
		costs.append(price * need.power / 1000 * slot.seconds / 3600 + i * 1e-9)
	return costs, allowed


def _plan_need(now, need, slots, capacity, surplus, *, start_penalty) -> NodePlan:
	"""
	Plan one need, and remove what it uses from capacity and surplus.
	"""
	costs, allowed = _slot_costs(now, need, slots, capacity, surplus)
	slot_seconds = slots[0].seconds
	chosen = select_slots(costs, allowed, math.ceil(need.duration / slot_seconds),
		min_run=math.ceil(need.min_run / slot_seconds) if need.min_run else 1,
		start_penalty=start_penalty, was_on=need.is_on)
	on = [False] * len(slots)
	for i in chosen:
		on[i] = True
		capacity[i] -= need.power
		surplus[i] = max(0.0, surplus[i] - need.power)
	missing = max(0, need.duration - int(len(chosen) * slot_seconds))
	return NodePlan(need.id, on, sum((costs[i] for i in chosen), 0.0),
		len(chosen) * slot_seconds * need.power / 3600000, missing)


def make_plan(now, needs, slots, grid_limit, start_penalty=0.0) -> Plan:
	"""
	Plan the needs, by priority.
	:param now: current time (Slots before are ignored, the current one is used if at least
	  half of it is left)
	:param gridLimit: W the grid can supply (Its maximal power minus the security margin)
	:param startPenalty: Cost of starting a device : avoids to cut the plan in many short runs.
	"""
	plan = Plan(now, slots)
	if not slots:
		return plan
	capacity = [grid_limit - slot.base + slot.solar for slot in slots] # W for planned devices
	surplus = [max(0.0, slot.solar - slot.base) for slot in slots] # W of solar not used
	for need in sorted(needs, key=lambda n: -n.priority):
		plan.nodes[need.id] = _plan_need(now, need, slots, capacity, surplus,
			start_penalty=start_penalty)
	return plan
