"""
This is a similar use case of EMHASS strategy, but without IA usage.
The advantage is to conssume less resources, but the disadvantage is to be maybe less accurate.
This strategy is based on a simulated annealing algorithm 
https://en.wikipedia.org/wiki/Simulated_annealing.
It's inspired by https://github.com/jmcollin78/solar_optimizer.git

#TODO: RunOk - InProd : 4/6
"""

from datetime import timedelta
from openhems.modules.network.network import Network
from openhems.modules.util import ConfigurationManager
from .optimization_algorithm import OptimizationAlgorithm, Algorithme
from .energy_strategy import EnergyStrategy

TIMEDELTA_0 = timedelta(0)

# pylint: disable=broad-exception-raised
class SimulatedAnnealingStrategy(EnergyStrategy):
	"""
	short name is AnnealingStrategy
	"""

	def __init__(self, myLogger, network: Network,
			configuration_global:ConfigurationManager, configurationAnnealing: dict,
			*, strategy_id:str = "emhass"):
		del configuration_global
		super().__init__(strategy_id, network, myLogger)
		self.logger.info("SimulatedAnnealingStrategy(%s)", configurationAnnealing)

		init_temp = float(configurationAnnealing.get("initial_temp"))
		min_temp = float(configurationAnnealing.get("min_temp"))
		cooling_factor = float(configurationAnnealing.get("cooling_factor"))
		max_iteration_number = int(configurationAnnealing.get("max_iteration_number"))
		self._algo = OptimizationAlgorithm(
			initialTemp=init_temp,
			min_temp=min_temp, cooling_factor=cooling_factor,
			max_iteration_number=max_iteration_number,
			logger=self.logger, algo=Algorithme.GENETIC
		)
		self.network = network
		freq = configurationAnnealing.get("freq")
		self.eval_frequence = timedelta(minutes=freq)
		self.data = None
		self.next_eval_date = None
		self._best_solution = None
		self._best_goal = None
		self._total_power = None
		self._nodes = {} # nodes by id, as optimized by the last eval()

	def eval(self):
		"""
		Eval the best optimization plan using simulated annealing algorithm.
		"""
		power_consumption = sum(node.get_current_power()
			for node in self.network.get_all("publicpowergrid"))
		power_production = sum(node.get_current_power() for node in self.network.get_all("solarpanel"))
		batteries = self.network.get_all("battery")
		# TODO : create dedicated function for battery in network
		if len(batteries):
			# TODO : improve accuracy (It's wrong)
			battery_soc = sum(node.get_level() for node in batteries) / len(batteries)
		else:
			battery_soc = 0
		buy_cost = self.network.get_price()
		sell_cost = self.network.get_sell_price()
		offpeak_price = self.network.get_hours_ranges().get_offpeak_price()
		# sellTaxPercent = 100 * (buyCost - sellCost) / buyCost if buyCost != 0 else 0
		nodes = self.get_nodes()
		for node in nodes:
			self._nodes[node.id] = node
		self._best_solution, self._best_goal, self._total_power \
			= self._algo.run(
			nodes,
			power_consumption=power_consumption,
			solar_power_production=power_production,
			sell_cost=sell_cost,
			buy_cost=buy_cost,
			battery_soc=battery_soc,
			offpeak_price=offpeak_price
		)

	def apply(self, cycle_duration, now=None):
		"""
		This apply what eval function computed.
		"""
		del now
		nodes = [(node.name+"="+str(node.requested_power))
			for node in self._best_solution if node.is_usable]
		self.logger.debug("Apply %s", nodes)
		# Uses the result to turn on or off or change power
		for equipment in self._best_solution:
			node_id = equipment.name
			requested_power = equipment.requested_power
			node = self._nodes.get(node_id)
			if node is None:
				continue
			state = requested_power>0
			self.switch_schedulable(node, state)

			# Send change power if state is now on and change power is accepted and
			#  (power have change or eqt is just activated)
			if (state and node.is_controlled_power()
				and (node.get_current_power() != requested_power)
				 # TODO : Warning maybe we don't set power but an abstract value...
			):
				self.logger.debug("Change power of %s to %s", equipment.name, requested_power)
				# TODO, there is no variable devices in OpenHEMS today
				node.set_controlled_power(requested_power)
		return cycle_duration
