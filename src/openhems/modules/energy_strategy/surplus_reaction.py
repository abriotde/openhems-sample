"""
Live reaction to the solar surplus, on top of the plan of the planner strategy.

The plan is built on a forecast. Each cycle, this looks at what is really exported to the grid
and tells which scheduled devices should run now, even if the plan didn't choose this moment.
There is enough surplus for a device when :
 - `surplusPower` is configured for it : the surplus is at least this power.
 - else : the surplus covers all the power of the device,
   or it covers enough of it for the run to cost no more than in the cheapest hours :
   the covered part costs the sell price, the rest the buy price, during all the remaining
   duration (the price can change before the end).
"""
import datetime
from openhems.modules.planner import build_slots, trim_slots
from openhems.modules.util import RECOVERABLE_ERRORS


def _durations(slots, start, end):
	"""
	:return: list of (slot, seconds of the slot which are between start and end)
	"""
	parts = []
	for slot in slots:
		seconds = (min(slot.end, end) - max(slot.start, start)).total_seconds()
		if seconds>0:
			parts.append((slot, seconds))
	return parts


def running_price(slots, start, duration, covered):
	"""
	:param covered: part (0 to 1) of the power given by the solar surplus
	:return: mean price of a kWh if we run from 'start' during 'duration' seconds
	"""
	parts = _durations(slots, start, start + datetime.timedelta(seconds=duration))
	total = sum(seconds for _, seconds in parts)
	return sum((covered * slot.sell + (1 - covered) * slot.buy) * seconds
		for slot, seconds in parts) / total


def lowest_price(slots, start, end, duration):
	"""
	:return: mean price of a bought kWh if we run 'duration' seconds during
	 the cheapest moments between 'start' and 'end'.
	"""
	left = duration
	total = 0.0
	cost = 0.0
	for slot, seconds in sorted(_durations(slots, start, end), key=lambda p: p[0].buy):
		used = min(seconds, left)
		cost += slot.buy * used
		total += used
		left -= used
		if left<=0:
			break
	return cost / total


class SurplusReaction:
	"""
	Decide which devices run on solar surplus, see module documentation.
	A surplus must last `delay` seconds to start a device, and must be missing
	`delay` seconds to stop it, so a cloud doesn't make devices switch on and off.
	"""

	def __init__(self, network, logger, delay:int, *, slot_minutes:int, horizon_hours:float):
		self.network = network
		self.logger = logger
		self.delay = datetime.timedelta(seconds=delay)
		self.slot_minutes = slot_minutes
		self.horizon_hours = horizon_hours
		self._running = set() # Ids of devices running because of the surplus
		self._enough_since = {} # id => since when there is enough surplus to start it
		self._missing_since = {} # id => since when there is not enough surplus to keep it

	def _slots(self, now, hours):
		"""
		Time slots with prices, None if a price is not available
		 (We never start a device on a guessed price).
		"""
		try:
			return build_slots(now, hours, self.slot_minutes,
				lambda t: self.network.get_price(attime=t),
				lambda t: self.network.get_sell_price(attime=t))
		except RECOVERABLE_ERRORS as e:
			self.logger.debug("SurplusReaction : no price (%s)", e)
			return None

	def _is_enough(self, node, power, available, now) -> bool:
		"""
		:param power: W the device needs
		:param available: W of solar surplus it could use
		"""
		if available<=0:
			return False
		if node.surplus_power is not None:
			return available>=node.surplus_power
		if available>=power:
			return True
		schedule = node.get_schedule()
		# A device can be scheduled by a condition, without duration.
		duration = max(schedule.duration or 0, self.slot_minutes * 60)
		end = now + datetime.timedelta(hours=self.horizon_hours)
		# One more hour : slots start before 'now'
		slots = self._slots(now, max(self.horizon_hours, duration / 3600) + 1)
		if not slots:
			return False
		if isinstance(schedule.timeout, datetime.datetime) and schedule.timeout>now:
			end = schedule.timeout
		known = trim_slots(slots, self.network.get_known_price_until(now))
		end = min(end, known[-1].end)
		if end<=now:
			return False
		price = running_price(slots, now, duration, available / power)
		return price<=lowest_price(known, now, end, duration) + 1e-9

	def get_available(self, nodes, planned):
		"""
		:return: W of solar surplus for the devices not run by the plan.
		"""
		network = self.network
		# What is exported, plus what our devices already take from the surplus.
		available = -network.get_current_power("publicpowergrid") + sum(
			node.get_current_power() for node in nodes
			if node.id in self._running and node.is_on())
		if network.get_all("solarpanel"):
			# A battery can export too, but it is not solar surplus.
			available = min(available, network.get_current_power("solarpanel"))
		for node in nodes:
			# Devices the plan is about to start will take their part.
			if planned[node.id] and node.is_scheduled() and not node.is_on():
				available -= node.get_max_power()
		return available

	def _forget(self, node_id):
		self._running.discard(node_id)
		self._enough_since.pop(node_id, None)
		self._missing_since.pop(node_id, None)

	def _keep(self, node, enough, now) -> bool:
		"""
		:return: True if a device running on surplus should continue.
		"""
		if enough:
			self._missing_since.pop(node.id, None)
			return True
		return now - self._missing_since.setdefault(node.id, now) < self.delay

	def _start(self, node, enough, now) -> bool:
		"""
		:return: True if a device which is off should start now.
		"""
		if not enough:
			self._enough_since.pop(node.id, None)
			return False
		if now - self._enough_since.setdefault(node.id, now) < self.delay:
			return False
		return self.network.arbiter.can_switch_on(node)[0]

	def _update_on(self, node, was_running, available, now):
		"""
		Decide if a device which is on runs (or continues to run) on surplus.
		:return: W of surplus left for the next devices
		"""
		power = node.get_current_power() or node.get_max_power()
		if not was_running:
			# End of a planned period, or switched on by hand : continue if there is surplus.
			# Its consumption is already subtracted from what is exported.
			if self._is_enough(node, power, available + power, now):
				self._running.add(node.id)
			return available
		if self._keep(node, self._is_enough(node, power, available, now), now):
			return available - power
		self._forget(node.id)
		return available

	def update(self, nodes, planned, now):
		"""
		:param nodes: devices of the strategy
		:param planned: id => True if the plan wants the device on now
		:return: tuple (ids of devices to run on surplus,
		  True if a device stopped running on surplus, so the plan should be updated)
		"""
		previous = set(self._running)
		available = self.get_available(nodes, planned)
		started = False
		for node in sorted(nodes, key=lambda n: -n.get_priority()):
			if planned[node.id] or not node.is_switchable() or not node.is_scheduled():
				self._forget(node.id)
			elif node.is_on():
				available = self._update_on(node, node.id in previous, available, now)
			elif node.id in previous: # It was refused, or someone switched it off.
				self._forget(node.id)
			else:
				power = node.get_max_power()
				enough = self._is_enough(node, power, available, now)
				if self._start(node, enough, now) and not started:
					self.logger.info("Solar surplus (%d W) : run '%s'.", available, node.id)
					self._running.add(node.id)
					started = True
				if enough:
					available -= power
		if started:
			# Wait to see the effect of this device on the grid before starting another one.
			self._enough_since.clear()
		stopped = previous - self._running
		return set(self._running), any(
			not planned.get(node_id, False) for node_id in stopped)
