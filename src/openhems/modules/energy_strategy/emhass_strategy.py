"""
This strategy use HEMASS to choose what to do.
This use Artificial Intelligence to guess the  futur.
So this require some more Python packages.

TODO : RunOk - InProd
"""

from datetime import datetime
import logging
import pytz
import numpy as np
from openhems.modules.network.network import Network
from openhems.modules.util.configuration_manager import ConfigurationManager
from .energy_strategy import EnergyStrategy # , LOOP_DELAY_VIRTUAL
from .driver.emhass_adapter import (
	Deferrable,
	EmhassAdapter
)

# pylint: disable=broad-exception-raised
class EmhassStrategy(EnergyStrategy):
	"""
	This strategy use HEMASS to choose what to do.
	This use Artificial Intelligence to guess the  futur.
	So this require some more Python packages.
	"""

	def __init__(self, mylogger, network: Network,
			configuration_global:ConfigurationManager, configuration_emhass:dict,
			*, strategy_id:str="emhass"):
		freq = configuration_emhass.get("freq")
		super().__init__(strategy_id, network, mylogger, eval_frequency=freq)
		self.logger.info("EmhassStrategy(%s)", configuration_emhass)
		self.adapter = EmhassAdapter.create_from_open_hems(
			configuration_emhass=configuration_emhass, configuration_global=configuration_global,
			network=network)
		self.network = network
		self.timezone = pytz.timezone(configuration_global.get("localization.timeZone"))
		self._data = None

	def eval(self):
		"""
		Launch EMHASS optimization plan and store result.
		Also update depending attributes.
		"""
		if len(self.deferables)>0:
			self.adapter.deferables = self.deferables.values()
			self.logger.info("EMHASS : Perform optimization.")
			data = self.adapter.perform_optim()
			if self.logger.isEnabledFor(logging.DEBUG):
				self.logger.debug("EMHASS result is : %s", data)
				for timestamp, row in data.iterrows():
					row = "> "+str(timestamp)
					for index, deferable in enumerate(self.deferables_keys):
						key = 'P_deferrable'+str(index)
						row += ", "+deferable.node.id+"="+str(row[key])
					self.logger.debug(row)
		else:
			self.logger.debug("No deferrables so no EMHASS optimization to do.")
			data = None
		# A copy: columns of the plan match the order of keys at evaluation time.
		self.deferables_keys = list(self.deferables.keys())
		self._data = data
		return data

	def get_deferrable(self, node, duration_in_secs):
		"""
		Return a Deferrable representing the node (adding usefull informations for algo).
		"""
		power = node.get_max_power()
		return Deferrable(
			power=power, duration=duration_in_secs, node=node
		)

	def evaluate_pertinence_switch_on(self, switch_on_rate, node):
		"""
		Convert a rate to a True/false choice.
		"""
		#TODO : Check power marrgin/respect of previsions...
		if switch_on_rate==0 or node.get_schedule().duration<=0:
			return False
		is_node_on = node.is_on()
		return switch_on_rate>40 if is_node_on else switch_on_rate>50 # To avoid swapping

	def get_rows_at(self, now=None):
		"""
		Return a tuple of datetime and rows for datetime = "now", 
			with previous (If present) and Next one
		"""
		if self._data is None or isinstance(self._data, bool): # Case no deferables or Error
			return ((None, None, None), (None, None, None))
		if now is None:
			now = datetime.now(self.timezone)
		# Get row for current timestamp AND previous one and next one.
		prev_row = None
		cur_row = None
		next_row = None
		prev_dt = None
		cur_dt = None
		next_dt = None
		stop = False
		for timestamp, row in self._data.iterrows():
			prev_dt = cur_dt
			cur_dt = next_dt
			next_dt = timestamp.to_pydatetime()
			prev_row = cur_row
			cur_row = next_row
			next_row = row
			if stop: # We are in the right current time range. Keep the next one and exit.
				return ((prev_dt, cur_dt, next_dt), (prev_row, cur_row, next_row))
			if next_dt>now:
				stop = True
		if not stop: # should be impossible : Relaunch eval()?
			self.logger.error("No row in data previsions from EMHASS for current datetime.")
			return ((None, None, None), (None, None, None))
		return [[prev_dt, cur_dt, next_dt], [prev_row, cur_row, next_row]]

	def apply(self, cycle_duration, now=None):
		"""
		This should apply emhass result (eval call) : self._data
		"""
		del cycle_duration
		if now is None:
			now = datetime.now(self.timezone)
		elif now.tzinfo is None:
			now = self.timezone.localize(now)
		timestamp, rows = self.get_rows_at(now)
		if rows[1] is None: # Case no deferables
			# Only our devices: others belong to other strategies.
			self.switch_off_all()
			return True
		if rows[0] is None: # !!! But prevous row can be None !!!
			rows = (rows[1], rows[1]) # Do as Previous row confirm current row
			# (Rate = 100 before mid-hour)
		# Evaluate rate of correctness of each row.
		# If we are in the middle of current timestamp range keep it otherwise apply a rate
		# prevRate + curRate + nextRate allways = 1
		a = (now-timestamp[1]).total_seconds()
		duration = a+(timestamp[2]-now).total_seconds()
		rates = (max(duration-2*a, 0)/(2*duration),
				(duration + 2*min(a,(duration-a)))/(2*duration),
				max(duration-2*(duration-a), 0)/(2*duration))

		for index, deferable_name in enumerate(self.deferables_keys):
			vals = [row['P_deferrable'+str(index)] for row in rows]
			value = max(vals)
			if value == 0:
				switch_on_rate = 0.0
			else:
				switch_on_rate = 100 * ( np.dot(vals, rates) ) / value
			deferable = self.deferables[deferable_name]
			do_switch_on = self.evaluate_pertinence_switch_on(switch_on_rate, deferable.node)
			self.switch_schedulable(deferable.node, do_switch_on)
		return True
