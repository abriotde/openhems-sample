"""
This is in case we just base on "off-peak" range hours to control output.
	 Classic use-case is some grid contract (Like Tempo on EDF).
	The strategy is to switch on electric devices only on "off-peak" hours

#TODO : TestAuto - RunOk - InProd : 3/6
"""
from datetime import datetime
from openhems.modules.network.network import Network
from openhems.modules.util import ConfigurationException, HoursRanges
from .energy_strategy import EnergyStrategy


# pylint: disable=broad-exception-raised
class SwitchoffStrategy(EnergyStrategy):
	"""
	This is in case we just want to switch on a device at a time,
	 and switch off it at an other time
	(Like internet box for WiFi, or swimming-pool pump, or controlled mechanical ventilation).
	"""

	def __init__(self, mylogger, network: Network, strategy_id:str,
		     off_hours_ranges, *, reverse=False, condition=True):
		super().__init__(strategy_id, network, mylogger)
		self.off_hours_ranges = HoursRanges(off_hours_ranges)
		self.in_off_range = False
		self._range_end = datetime.now()
		self._range_change_done = False
		self._todo = self.get_nodes()
		self._backup_states = {}
		self.reverse = reverse
		self.condition = condition # Optional additional condition to enter switoff period
		self.logger.info("Switch%sStrategy(%s) on %s", "On" if reverse else "Off",
		                 str(self.off_hours_ranges), str(self._todo))
		if not self.off_hours_ranges:
			msg = "OffPeak-strategy is useless without offpeak hours. Check your configuration."
			self.logger.critical(msg)
			raise ConfigurationException(msg)
		self.check_range()

	def check_range(self, now_datetime: datetime=None) -> int:
		"""
		Check if nowDatetime (Default now) is in off-peak range (offpeakHoursRange)
		 and set end time of this range
		"""
		in_off = self.in_off_range
		self.in_off_range, self._range_end, _ = self.off_hours_ranges.check_range(now_datetime)
		if in_off!=self.in_off_range:
			self._range_change_done = False
			self._todo = self.get_nodes()

	def switch_on(self, node, do_switch_on:bool=True):
		"""
		Switch on/off the node depending on doSwitchOn.
		IF the node is ever on:
		 - decrement his time to be on from cycleDuration
		 - Switch off the node if time to be on elapsed
		    or strategy choice is to switch off
		ELSE IF doSwitchOn=True: Switch on the node
		"""
		# print("SwitchoffStrategy.switchOn()")
		if node.is_switchable():
			is_on = node.is_on()
			is_on_str = "on" if is_on else "off"
			if do_switch_on ^ is_on: # If we need to toogle switch (isOn!=doSwitchOn)
				switch_str = "on" if do_switch_on else "off"
				# Persistent : the arbiter retries until done (constraints, failure...).
				self.request(node, do_switch_on, "Start/end of period", persistent=True)
				self.logger.info("Ask to switch %s '%s'", switch_str, node.id)
			else:
				self.logger.debug("Let node '%s' %s", node.id, is_on_str)
		else:
			self.logger.debug("Not switchable node : '%s'.", node.id)
		return True

	def switch_on_all(self, switch_on=True):
		"""
		Switch on nodes, but 
		 - If there is no margin to switch on, do nothing.
		 - Only one (To be sure to not switch on to much devices)
		"""
		self.logger.info("SwitchoffStrategy.%s.switchOnAll(%s)", self.strategy_id, switch_on)
		margin_power = self.network.get_margin_power_on()
		if margin_power<0:
			self.logger.info("Can't switch on devices: not enough power margin : %s", margin_power)
			return False
		todo = []
		is_period_start = (not switch_on) ^ self.reverse # Start of period : remember states
		if is_period_start and not self.test_condition(): # Cancel if condition is not satisfied
			return True
		for elem in self._todo:
			msg = ""
			if is_period_start: # Start of period : remember states
				is_on = elem.is_on()
				self._backup_states[elem.id] = is_on
				if is_on==switch_on:
					_switch_on = None
					msg = "Start of period : Node is ever "+("on" if switch_on else "off")
				else:
					_switch_on = switch_on
			else: # End of period : restore states
				_switch_on = self._backup_states.get(elem.id, None)
				if (not _switch_on) ^ self.reverse:
					# We should expect switch on at end of switchOff period,
					# but as we restore as the start, we switch off
					# (and the opposite on reverse case)
					self.logger.info("Restore the state : %s for %s", ("on" if _switch_on else "off"), elem.id)
			if _switch_on is None:
				self.logger.info("SwitchoffStrategy(%s) : Nothing to do for '%s'. %s",
				                  self.strategy_id, elem.id, msg)
			else:
				if not self.switch_on(elem, _switch_on):
					todo.append(elem)
		self._todo = todo
		return len(self._todo)==0

	def update_network(self, cycle_duration:int, now=None) -> int:
		"""
		Decide what to do during the cycle:
		 IF off-peak : switch on all
		 ELSE : Switch off all AND Sleep until off-peak
		"""
		if now is None:
			now = datetime.now()
		if now>=self._range_end:
			self.check_range()
		if not self._range_change_done:
			if self.switch_on_all(not self.in_off_range ^ self.reverse):
				self._range_change_done = True
				return self.off_hours_ranges.get_time2_next_range(now)
			self.logger.warning("Fail to switch all. We will try again on next loop.")
		return 0

	def test_condition(self):
		"""
		Test optional additional condition to enter switoff period.
		It use Python eval. It should be better to use more secure
		 (And portable standard) way like 
		 * Lua language but it will need to reimplement Home-Assistant API call
		  ( + Parsing YAML files to get token)
		 * Restricted Python function : https://stackoverflow.com/questions/3513292/python-make-eval-safe.
		"""
		if not isinstance(self.condition, str):
			return True
		# pylint: disable=eval-used
		try:
			a = eval(self.condition) # , env)
		except NameError as e:
			self.logger.error("testCondition(%s) = ERROR : %s : Ignore this condition.",
			                  self.condition, str(e))
			return True
		self.logger.debug("SwitchOffStrategy.testCondition(%s) = %s", self.condition, a)
		if not isinstance(a, bool):
			raise ConfigurationException(f"SwitchoffCondition is not valid : not boolean : {self.condition}")
		return a
