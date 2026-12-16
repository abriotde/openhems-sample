"""
Super class for all EnergyStrategy modules

List of todo list to integrate a strategy
- Implemented : Implement main functions inherit from EnergyStrategy:
   at least __init__() and updateNetwork() (or eval and apply)
- Call : Call constructor in server.py
- Conf : Configure it in openhems_default.py
- TestAuto : Add unittest in test_xxx_strategy.py.
- RunOk : Unitest do not test all, if run ok, all seam really ok.
- InProd : If it's tested in a real house.

#DONE: Implemented - Call - Conf - TestAuto - RunOk - InProd
"""

import logging
import datetime
from openhems.modules.network import (
	Network, Switch, FeedbackSwitch
)
from openhems.modules.network.schedule import ScheduleMode

class DefaultDeferrable:
	"""
	Class to manage a deferrable device
	"""
	def __init__(self, node, duration_in_secs:int):
		self.node = node
		self.duration_in_secs = duration_in_secs

	def get_duration(self):
		"""
		return the duration of the deferrable device
		"""
		return self.duration_in_secs

	def set_duration(self, duration_in_secs:int):
		"""
		Set the duration of the deferrable device
		"""
		self.duration_in_secs = duration_in_secs

class EnergyStrategy:
	"""
	Super class for all EnergyStrategy modules
	"""
	# How the devices of this strategy can be programmed.
	PROGRAM_MODES = (ScheduleMode.DURATION, ScheduleMode.ENERGY, ScheduleMode.CYCLE)

	def  __init__(self, strategy_id:str, network:Network,
	              logger=None, eval_frequency:int=60):
		if logger is None:
			logger = logging.getLogger(__name__)
		self.logger = logger
		self.strategy_id = strategy_id
		self.network = network
		self.eval_frequence = datetime.timedelta(minutes=eval_frequency)
		self.next_eval_date = None # Evaluate at the first check()
		self.eval_time = None # Time of the evaluation in progress (Can be a simulated time)
		self.deferables = {}
		self.deferables_keys = []
		# True when eval() is called because a deferrable device changed
		# (and not just because it's time to refresh): the evaluation can't be skipped.
		self.eval_forced = True

	def get_nodes(self):
		"""
		Return nodes concerned by a defined strategy
		"""
		return self.network.get_nodes_for_strategy(self.strategy_id)

	def request(self, node, on:bool, reason:str=None, *, register:bool=None, persistent:bool=False):
		"""
		Ask the arbiter to switch on/off a node. The strategy never switches devices itself:
		 the arbiter decides at the end of the cycle (priority, power margin, constraints,
		 other strategies...).
		:param persistent: The arbiter retries each cycle until it is done
		 (Use it if you will not ask again, like at the end of a period).
		"""
		return self.network.arbiter.submit(node, on, self.strategy_id, reason,
			register=register, persistent=persistent)

	def _switch_schedulable_witch_is_off(self, node, do_switch_on, reason):
		"""
		Like switchSchedulable() but for node off and switchable
		"""
		if do_switch_on and node.is_scheduled():
			accepted, why = self.network.arbiter.can_switch_on(node)
			if not accepted:
				self.logger.info(why)
				return False
			self.logger.info("Ask to switch on '%s'.", node.id)
			return self.request(node, True, reason, register=True)
		self.logger.debug("Node '%s' is off.", node.id)
		return False

	def switch_schedulable(self, node, do_switch_on, persistent:bool=False,
			reason:str="Scheduled, power margin available"):
		"""
		Ask to switch on or off a node, according to its schedule.
		param node: Node to switch on
		param doSwitchOn: Set if we want to switch on or off
		param persistent: Retry each cycle until it is switched off.
		param reason: Why we switch on (Recorded in history).
		return: True if node is on (or asked to be switched on)
		"""
		if node.is_switchable():
			if node.is_on():
				is_scheduled = node.is_scheduled()
				if not is_scheduled or not do_switch_on:
					self.logger.info("Switch off '%s' due to %s.",
						node.id, "elapsed time" if not is_scheduled else "strategy")
					self.request(node, False,
						"Scheduled time elapsed" if not is_scheduled else "Strategy",
						register=False, persistent=persistent)
				else:
					self.logger.debug("Node %s isOn for %s more seconds", \
						node.id, node.get_schedule().duration)
					return True
			else:
				return self._switch_schedulable_witch_is_off(node, do_switch_on, reason)
		else:
			self.logger.debug("switchOn() : Node is not switchable : %s.", node.id)
		return False

	def switch_off_all(self):
		"""
		Switch of all connected devices with this strategy.
		"""
		self.logger.debug("EnergyStrategy.switchOffAll(%s)", self.strategy_id)
		ok = True
		for elem in self.get_nodes():
			# self.logger.debug("Switch off '%s'", elem.id)
			mytype = type(elem)
			if mytype is Switch:
				if elem.is_switchable() and self.switch_schedulable(elem, False, persistent=True):
					self.logger.warning("Fail to switch off '%s'",elem.id)
					ok = False
			elif mytype is FeedbackSwitch:
				elem.set_to_min()
		return ok

	def get_planned_periods(self, now):
		"""
		Periods when this strategy plans to have devices on (Displayed in the web timeline).
		Can be overload by strategies which know their futur.
		:return: list of (nodeId, start, end) with end>now
		"""
		del now
		return []

	def get_schedulable_nodes(self):
		"""
		Return the list of nodes that should be scheduled by the user, using the HTTP UI
		 to start (or stop) the device
		"""
		return self.get_nodes()

	def get_deferrable(self, node, duration_in_secs:int):
		"""
		return: a Deferable device witch can be encapsulated if usefull
		This function can be overload.
		"""
		return DefaultDeferrable(node, duration_in_secs)

	def update_deferables(self):
		"""
		Update scheduled devices list.
		It evolved if a node as been manually added or removed
		 or scheduled duration have been manually changed.
		A duration which just decreases because the device is on is the normal countdown,
		 not a change.
		Return true if schedule has been updated
		"""
		# self.logger.debug("EnergyStrategy.updateDeferables()")
		update = False
		for node in self.get_nodes():
			node_id = node.id
			is_scheduled = node.is_scheduled()
			deferable = self.deferables.get(node_id, None)
			if deferable is None:
				if is_scheduled: # Add a new deferrable
					update = True
					self.deferables[node_id] = self.get_deferrable(node, node.get_schedule().duration)
			else:
				if not is_scheduled: # Remove a deferrable
					del self.deferables[node_id]
					update = True
				else:
					old_duration = deferable.get_duration()
					duration = node.get_schedule().duration
					if duration!=old_duration: # update a deferrable
						deferable.set_duration(duration)
						if duration>old_duration or not node.is_on():
							update = True
		self.logger.debug("EnergyStrategy.updateDeferables() => %s : %s", update, self.deferables)
		return update

	def check(self, now=None):
		"""
		Check and eval if necessary
		- EMHASS optimization
		- power margin
		- conformity to EMHASS plan
		"""
		# self.logger.debug("EnergyStrategy.check()")
		if now is None:
			now = datetime.datetime.now()
		changed = self.update_deferables()
		if changed or self.next_eval_date is None or now>self.next_eval_date:
			# self.logger.debug("EnergyStrategy.check() : eval")
			self.eval_forced = changed or self.next_eval_date is None
			self.eval_time = now
			self.eval()
			# 'now' and not datetime.now() : the time can be simulated.
			self.next_eval_date = now + self.eval_frequence

	def eval(self):
		"""
		This function must be overload
		"""
		self.logger.debug("EnergyStrategy.eval() must be overload")

	def apply(self, cycle_duration, now):
		"""
		This function must be overload
		"""
		del now
		self.logger.debug("EnergyStrategy.apply() must be overload")
		return cycle_duration

	def update_network(self, cycle_duration, now=None):
		"""
		Generic function to updateNetwork base on algorythm
		In that case, sub-strategy must implement :
		- eval()
		- apply(cycleDuration, now)
		"""
		if now is None:
			now = datetime.datetime.now()
		self.check(now)
		return self.apply(cycle_duration, now=now)


	def switch_on_max(self):
		"""
		Switch on nodes, by priority, as long as they fit in the power margin.
		Each switch on reduces the margin available for the next ones.
		Return True if at least one is on, or if there is no margin at all.
		"""
		self.logger.info("%s.switchOnMax()", self.strategy_id)
		margin_power = self.network.get_margin_power_on()
		if margin_power<=0:
			self.logger.info("Can't switch on devices: not enough power margin : %s", margin_power)
			return True
		switch_on = False
		for elem in self.get_nodes():
			mytype = type(elem)
			if mytype is Switch:
				switch_on = self.switch_schedulable(elem, True) or switch_on
			elif mytype is FeedbackSwitch:
				elem.set_to_max()
		return switch_on

	def get_val(self, key:str):
		"""
		Function for eval in self.testCondition to get Home-Assistant entity value.
		"""
		# self.logger.debug("SwitchOffStrategy.getVal(%s)",key)
		val = self.network.network_updater.get_value(key)
		self.logger.debug("SwitchOffStrategy.getVal(%s) = %s", key, val)
		return val
