"""
The arbiter is the only one which gives orders to devices.

Strategies (and every other source of decision) do not switch devices themselves:
they send *requests* ("switch on the car, because it is off-peak").
At the end of each cycle, the arbiter decides what is really done, using the same rules
for everybody:

1. Conflicts : if sources disagree about the same device, the source listed first in
   `server.strategies` wins (then the most recent request).
2. Priority : devices are switched on by priority, and each one consumes the power margin
   available for the next ones. A device is never switched on if it is deactivated for
   security or if it doesn't fit in the power margin.
3. Constraints : minimal/maximal durations... are checked by the device (Node.switchOn()),
   so a request can be refused. A *persistent* request is retried each cycle until it is done.
4. Cycles : a device programmed for a cycle (washing machine...) is not switched off before
   the end of its cycle.

Safety (over-load, constraints, feedback regulation) can't wait: they use force()
which acts immediately, whatever the strategies want.
"""
from dataclasses import dataclass
import logging


@dataclass
class Request:
	"""
	What a source asks to a device.
	"""
	node: object
	on: bool
	source: str # Strategy id, ...
	reason: str = None
	register: bool = None # Register the node to decrement its schedule (see Node.switchOn())
	persistent: bool = False # Retry each cycle until done
	seq: int = 0 # Order of submission


@dataclass
class Decision:
	"""
	What the arbiter did with a request (for logs, tests...).
	"""
	node: str
	on: bool
	source: str
	reason: str
	applied: bool # The device is now in the wanted state
	why: str = None # Why it is not applied (or the superseded request)


class Arbiter:
	"""
	The only one which gives orders to devices, see module documentation.
	"""
	def __init__(self, network, logger=None):
		self.network = network
		self.logger = logger if logger is not None else logging.getLogger(__name__)
		self._precedence = {} # source => rank (0 is the most important)
		self._requests = [] # Submitted during this cycle
		self._pending = {} # node id => persistent request not done yet
		self._seq = 0
		self.decisions = [] # Decisions of the last apply()
		self.in_over_load_mode = False # In over load mode, we have nodes deactivated for safety

	# ----- Sources
	def set_precedence(self, sources):
		"""
		:param sources: Ids of sources, from the most to the less important
		  (strategies in the configuration order). Others sources are less important.
		"""
		self._precedence = {source: i for i, source in enumerate(sources)}

	def _rank(self, source):
		return self._precedence.get(source, len(self._precedence))

	def _set_source(self, source):
		"""
		Tell the server who is acting (Recorded in history with the decisions).
		:return: the previous source.
		"""
		server = getattr(self.network, "server", None)
		if server is None:
			return None
		previous = server.get_source()
		server.set_source(source)
		return previous

	# ----- Requests
	@staticmethod
	def _priority(node):
		return node.get_priority() if hasattr(node, "get_priority") else 0

	def can_switch_on(self, node):
		"""
		Advice for a source before asking to switch on 'node' : would it be accepted now?
		The power margin is shared with devices of higher priority already requested.
		:return: tuple (True, None) or (False, why)
		"""
		if not node.is_activate():
			return False, f"Can't switch on '{node.id}' due to deactivation for margin power security."
		margin = self.network.get_margin_power_on()
		priority = self._priority(node)
		for request in self._requests:
			other = request.node
			if (request.on and other is not node and not other.is_on()
					and self._priority(other)>=priority):
				margin -= other.get_max_power()
		if node.get_max_power()>margin:
			return False, (f"Not enough power margin ({margin}) to switch on '{node.id}'"
				f" witch need {node.get_max_power()} W.")
		return True, None

	def submit(self, node, on:bool, source:str, reason:str=None, *,
			   register:bool=None, persistent:bool=False) -> bool:
		"""
		A source asks to switch on/off a node. It is done (or not) at the end of the cycle
		by apply().
		:param persistent: Retry each cycle until it is done, or replaced by a new request.
		"""
		self._seq += 1
		self._requests.append(Request(
			node, on, source, reason, register, persistent, self._seq))
		return True

	def force(self, node, on:bool, source:str, reason:str=None, *,
			  register:bool=None):
		"""
		Order executed immediately, for safety (over-load, constraints, regulation...)
		:return: the state of the node after (like Node.switchOn())
		"""
		previous = self._set_source(source)
		try:
			return node.switch_on(on, register=register, reason=reason)
		finally:
			if previous is not None:
				self._set_source(previous)

	# ----- Decision
	def _resolve(self, requests):
		"""
		Keep one request by node : the one from the most important source, then the last one.
		"""
		by_node = {}
		for request in requests:
			by_node.setdefault(request.node.id, []).append(request)
		chosen = []
		for node_requests in by_node.values():
			node_requests.sort(key=lambda r: (self._rank(r.source), -r.seq))
			winner = node_requests[0]
			for loser in node_requests[1:]:
				if loser.on != winner.on and loser.source != winner.source:
					self.logger.info(
						"Arbiter : '%s' asked by '%s' to switch %s, but '%s' asked to switch %s.",
						winner.node.id, winner.source, "on" if winner.on else "off",
						loser.source, "on" if loser.on else "off")
					self.decisions.append(Decision(
						loser.node.id, loser.on, loser.source, loser.reason, False,
						f"'{winner.source}' has precedence"))
			chosen.append(winner)
		return chosen

	def _execute(self, request, why=None):
		"""
		Give the order and record the decision.
		:return: True if the node is now in the wanted state
		"""
		node = request.node
		previous = self._set_source(request.source)
		try:
			state = node.switch_on(request.on, register=request.register, reason=request.reason)
		finally:
			if previous is not None:
				self._set_source(previous)
		applied = state==request.on
		if applied:
			self.logger.info("Arbiter : switch %s '%s' (%s%s).", "on" if request.on else "off",
				node.id, request.source, ": "+request.reason if request.reason else "")
		else:
			self.logger.warning("Arbiter : fail to switch %s '%s' (%s).",
				"on" if request.on else "off", node.id, request.source)
			why = "The device refused or failed"
		self.decisions.append(Decision(
			node.id, request.on, request.source, request.reason, applied, why))
		return applied

	def apply(self):
		"""
		Decide what to do with the requests of the cycle, and do it.
		1. Switch off (nothing to check)
		2. Switch on by priority, if the device is active and fits in the power margin.
		:return: List of Decision
		"""
		self.decisions = []
		requests, self._requests = self._requests, []
		submitted = {request.node.id for request in requests}
		# Persistent requests not done are retried, unless a source asked something else.
		for node_id, request in list(self._pending.items()):
			if node_id in submitted:
				del self._pending[node_id]
			else:
				self.logger.debug("Arbiter : retry to switch %s '%s'.",
					"on" if request.on else "off", node_id)
				requests.append(request)
		chosen = self._resolve(requests)
		offs = [r for r in chosen if not r.on]
		ons = sorted((r for r in chosen if r.on),
			key=lambda r: (-self._priority(r.node), r.seq))
		for request in offs + ons:
			node = request.node
			done = False
			if node.is_on()==request.on: # Nothing to do
				done = True
			elif request.on:
				done = self._switch_on(request)
			else:
				done = self._switch_off(request)
			if done:
				self._pending.pop(node.id, None)
			elif request.persistent:
				self._pending[node.id] = request
			else:
				self._pending.pop(node.id, None)
		return self.decisions

	def _switch_off(self, request):
		"""
		Switch off, except if the device is in the middle of a cycle.
		"""
		node = request.node
		schedule = node.get_schedule() if hasattr(node, "get_schedule") else None
		if schedule is None or not schedule.must_stay_on():
			return self._execute(request)
		why = "A cycle is running."
		self.logger.debug("Arbiter : don't switch off '%s' (%s) : %s", node.id, request.source, why)
		self.decisions.append(Decision(
			node.id, False, request.source, request.reason, False, why))
		return False

	def _switch_on(self, request):
		"""
		Switch on if the device is active and fits in the power margin (consumed by previous ones).
		"""
		node = request.node
		if not node.is_activate():
			why = "Deactivated for margin power security."
		elif node.get_max_power()>self.network.get_margin_power_on():
			why = (f"Not enough power margin ({self.network.get_margin_power_on()}) "
				f"for {node.get_max_power()} W.")
		else:
			return self._execute(request)
		self.logger.info("Arbiter : can't switch on '%s' (%s) : %s", node.id, request.source, why)
		self.decisions.append(Decision(
			node.id, True, request.source, request.reason, False, why))
		return False

	# ----- Safety
	def _disable_devices_due2_over_load(self, margin_power_on):
		"""
		Disable devices due to over-load, starting from the less priority.
		"""
		# sorted() : never sort the list cached by the network.
		elems = sorted(self.network.get_all("switch"), key=lambda x:x.get_priority())
		for elem in elems:
			if margin_power_on<0 and elem.is_switchable() and elem.is_on():
				power = elem.get_current_power()
				self.logger.info("Switch off '%s' due to missing power margin.", elem.id)
				if self.force(elem, False, "overload", "Missing power margin"):
					self.logger.error("DevicesDue2OverLoad: Fail switch off '%s'.", elem.id)
				else:
					margin_power_on += power
					elem.set_activate(False)
					self.in_over_load_mode = True

	def check_overload(self):
		"""
		For safety, Avoid over-load, check margin power.
		If margin power is used, we switch off devices (and deactivate them
		until there is enough margin).
		:return: the margin power
		"""
		margin_power_on = self.network.get_margin_power_on()
		self.logger.debug("Security margin power:%s",margin_power_on)
		if margin_power_on<0: # Need to switch off (deactivate) some nodes
			self.logger.warning(
				"Margin power On is negativ (%f): Need to sitch off devices.",
				margin_power_on)
			self._disable_devices_due2_over_load(margin_power_on)
		elif self.in_over_load_mode and margin_power_on>0: # Try to re-activate nodes
			in_over_load_mode = False
			# start from the bigest priority (default order)
			for elem in self.network.get_all("switch"):
				if not elem.is_activate():
					if elem.get_max_power()<=margin_power_on: # re-activate the node
						elem.set_activate(True)
						# Do just one at each loop for safety
						return margin_power_on
					in_over_load_mode = True
			self.in_over_load_mode = in_over_load_mode
		return margin_power_on
