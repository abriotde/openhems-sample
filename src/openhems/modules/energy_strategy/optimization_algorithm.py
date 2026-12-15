""" The Simulated Annealing (recuit simulé) algorithm"""
import random
import math
import copy
import functools
from dataclasses import dataclass
from enum import Enum
import scipy.optimize
import numpy as np
from sko.GA import GA # pylint: disable=E0401
from openhems.modules.network import OutNode

# Study of solutions:
# - Genetic Algorithm
# - Simulated annealing
#   - From solar-optimizer
#   - Using scipy.optimize.basinhopping
#   - From custom (coreSimulatedAnnealing2)
#   Problem: Results to random, difficulties to use standard due to discrete values.
# - PuLP (for linear integer programming):
# - DEAP (flexible evolutionary algorithms):
# - Optuna (hyperparameter optimization, supports discrete spaces):

# [PV-Excess-Control]
#   (https://github.com/InventoCasa/ha-advanced-blueprints/tree/main/PV_Excess_Control)
# [Solar-Optimizer](https://github.com/jmcollin78/solar_optimizer.git)

class Algorithme(Enum):
	"""
	List of all implemented (or study) algorithmes
	"""
	SIMULATED_ANNEAALING_SOLAROPTIMIZER = 1
	SIMULATED_ANNEAALING_CUSTOM = 2
	BASIN_HOPPING_SCIPY = 3 # Close to SIMULATED_ANNEAALING, can be reduce to it.
	GENETIC = 4

class OptimizationAlgorithm:
	"""
	The class which implements the Simulated Annealing algorithm
	TODO: Instead use:
	https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.basinhopping.html
		Scipy recommends basinhopping and is more optimized/performant and can be switched easily,
		which allows customization for users.
	It's inspired by https://github.com/jmcollin78/solar_optimizer.git
	"""
	GENETIC_MODULO = 64

	@dataclass
	class Solution:
		"""
		Used to compute solution of Simulated Annealing Algorithm
		"""
		solution:list
		target:float

		def __repr__(self):
			nodes = [(node.name+"="+str(node.requested_power)) for node in self.solution if node.is_usable]
			return f"Solution(solution={nodes}, target={self.target})"

	@dataclass
	class SimulatedAnnealingAlgorithmParams:
		"""
		This is a storage class for Node parameters 
		used for OptimizationAlgorithm
		"""
		initial_temperature:float
		min_temperature:float
		cooling_factor:float
		max_number_of_iteration:int

	@dataclass
	class Node:
		"""
		This is a storage class for Node parameters 
		used for OptimizationAlgorithm
		"""
		power_max: float
		power_values: dict
		current_power: float
		requested_power: float
		name: str
		state: bool
		is_usable: bool
		is_waiting: bool
		can_change_power: bool

	@dataclass
	class Prices:
		"""
		Prices used for algorythmes
		"""
		buy:float
		offpeak:float
		sell:float
		sell_tax:float


	def __init__(self, *, initialTemp:float=1000, min_temp:float=0.1, cooling_factor:float=0.95,
		max_iteration_number:int=1000,logger=None, algo=Algorithme.GENETIC):
		self.logger = logger
		"""Initialize the algorithm with values"""
		self.algo_params = OptimizationAlgorithm.SimulatedAnnealingAlgorithmParams(
			initialTemp, min_temp, cooling_factor, max_iteration_number
		)
		self._total_power_of_initial_equipments: float = 0
		self._net_consumption: float = 0
		self.solar_production: float = 0
		self._equipments: list[OptimizationAlgorithm.Node] = []
		self.logger.info(
			"Initializing the SimulatedAnnealingAlgorithm with "
			"initialTemp=%.2f minTemp=%.2f _coolingFactor=%.2f max_iterations_number=%d",
			self.algo_params.initial_temperature, self.algo_params.min_temperature,
			self.algo_params.cooling_factor, self.algo_params.max_number_of_iteration,
		)
		self.algo = algo
		self.prices = None
		# pylint: disable=import-error, import-outside-toplevel

	def take_step(self, x):
		"""
		Function to determine neightboor for scipy.optimize.basinhopping
		"""
		i = random.randint(0, len(x)-1)
		y = copy.deepcopy(x)
		current = int(round(x[i]))
		values =  range(len(self._equipments[i].power_values))
		y[i] = np.random.choice([v for v in values if v != current])
		# Re-round values
		for idx,v in enumerate(y):
			rounded_value = int(round(v))
			y[idx] = rounded_value
		# print("take_step(",x,",",i,") :",y)
		return y

	def objective(self, x):
		"""
		Objective function to optimize for scipy.optimize.basinhopping
		"""
		devices_consumption = 0
		for i,v in enumerate(x):
			idx = int(round(v))
			values = self._equipments[i].power_values
			# print(f"idx:{idx} for:{v} {values[i].name}")
			l = len(values)
			idx = idx if idx<l else l-1
			devices_consumption += values[idx]
		new_consumption = (self._net_consumption-self._total_power_of_initial_equipments
			+devices_consumption)
		else_consumption = devices_consumption-self._total_power_of_initial_equipments
		if new_consumption<0:
			new_price = new_consumption*self.prices.sell
		else:
			new_price = new_consumption*self.prices.buy
		if else_consumption<0:
			else_price = else_consumption*self.prices.sell
		else:
			else_price = else_consumption*self.prices.offpeak
		ratio = new_price-else_price
		# print("objective(",x,") :",ratio)
		return ratio

	def bassinhopping(self):
		"""
		Core algorithm of simulated annealing using scipy.optimize.basinhopping
		"""
		# Generate an initial solution
		solution = scipy.optimize.basinhopping(
			self.objective,
			[d.requested_power for d in self._equipments],
			niter=100,
			T=1.0,       # Temperature parameter
			stepsize=1, # Initial step size (not used in take_step, but required)
			minimizer_kwargs={"method": "Powell", "options": {"maxiter": 0}},  # Skip local minimization
			take_step=self.take_step,
			stepwise_factor=0.99999
			# accept_test=None,
			# callback=myfCB,
			# interval=50,
			# disp=False,
			# niter_success=None,
			# rng=None,
			# target_accept_rate=0.5,
		)
		self.logger.debug("Solution: %s", solution)
		return solution

	def core_simulated_annealing2(self):
		"""
		Custum implementation based on IA
		"""
		initial_state = [v.current_power for v in self._equipments]
		current = OptimizationAlgorithm.Solution(initial_state, self.objective(initial_state))
		temp = self.algo_params.initial_temperature
		for _ in range(self.algo_params.max_number_of_iteration):
			# Generate neighbor by flipping one random variable
			neighbor = OptimizationAlgorithm.Solution(current.solution.copy(), 0)
			# Choose a random value in the vector
			idx = int(np.random.randint(0, len(neighbor.solution)))
			current_val = neighbor.solution[idx]
			allowed_values = self._equipments[idx].power_values
			neighbor.solution[idx] = np.random.choice([v for v in allowed_values if v != current_val])
			neighbor.target = self.objective(neighbor.solution)
			cost_diff = neighbor.target - current.target
			# Accept better solutions or worse with a probability
			if cost_diff < 0 or np.exp(-cost_diff / temp) > np.random.rand():
				current = neighbor
			# Cool down temperature
			temp *= 0.95
		return current

	def run(self, devices:list[OutNode], power_consumption:float,
			solar_power_production:float, *, sell_cost:float, buy_cost:float,
			battery_soc:float=0.0, offpeak_price:float=0.0):
		"""The entrypoint of the algorithm:
		You should give:
			- devices: a list of OutNode devices
			- powerConsumption: the current power consumption.
			  Can be negeative if power is given back to grid.
			- solarPowerProduction: the solar production power
			- sellCost: the sell cost of energy
			- buyCost: the buy cost of energy
			- sellTaxPercent: a sell taxe applied to sell energy (a percentage)

			In return you will have:
			- bestSolution: a list of object in which name, powerMax and state are set,
			- bestObjective: the measure of the objective for that solution,
			- totalPowerConsumption: the total of power consumption for 
			  all _equipments which should be activated (state=True)
		"""
		del battery_soc
		if ( len(devices)==0 or
				any(x is None for x in [
					power_consumption, solar_power_production, sell_cost, buy_cost, offpeak_price
				]) ):
			self.logger.warning(
				"Not all informations are available for Simulated"
				"Annealing algorithm to work. Calculation is abandoned"
			)
			return [], -1, -1
		self.logger.debug(
			"Calling simulatedAnnealing with powerConsumption=%.2f, solarPowerProduction=%.2f"
			"sellCost=%.2f, buyCost=%.2f, offpeakCost=%.2f%% devices=%s",
			power_consumption, solar_power_production, sell_cost, buy_cost, offpeak_price, devices,
		)
		self.prices = OptimizationAlgorithm.Prices(buy_cost, offpeak_price, sell_cost, 0.3)
		self._net_consumption = power_consumption
		self.solar_production = solar_power_production
		self._equipments = []
		for device in devices:
			power_values = device.get_controlled_power_values() if device.is_controlled_power()\
				else {0: 0, 1: device.get_max_power()}
			self._equipments.append(
				OptimizationAlgorithm.Node(
					power_max=device.get_max_power(),
					power_values=power_values,
					current_power=device.get_current_power(),
					requested_power=device.get_current_power(),
					name=device.id,
					state=device.is_on(),
					is_usable=device.is_activate(),
					is_waiting=False,
					can_change_power=True
				)
			)
		self.logger.debug("enabled _equipments are: %s", self._equipments)
		match self.algo:
			case Algorithme.SIMULATED_ANNEAALING_SOLAROPTIMIZER:
				best = self.core_simulated_annealing()
			case Algorithme.SIMULATED_ANNEAALING_CUSTOM:
				best = self.core_simulated_annealing2()
			case Algorithme.BASIN_HOPPING_SCIPY:
				best = self.bassinhopping()
			case Algorithme.GENETIC:
				best = self.genetic_algorithm()
		self.logger.debug("Best solution: %s", best)
		return (
			best.solution,
			best.target,
			OptimizationAlgorithm.devices_consumption(best.solution),
		)

	def core_simulated_annealing(self):
		"""
		Core algorithm of simulated annealing
		"""
		# Generate an initial solution
		current = OptimizationAlgorithm.Solution(None,None)
		neighbor = OptimizationAlgorithm.Solution(None,None)
		current.solution = self.generate_initial_solution(self._equipments)
		best = OptimizationAlgorithm.Solution(current.solution, self.eval_target(current.solution))
		temperature = self.algo_params.initial_temperature
		# self.logger.debug("OptimizationAlgorithm.run(%s)", self.algoParams)
		for _ in range(self.algo_params.max_number_of_iteration):
			# Generate a neighbor
			current.target = self.eval_target(current.solution)
			# self.logger.debug("Current : %s", current)

			# Calculate objectives for the current solution and the neighbor
			neighbor.solution = self._equipmentswap(current.solution)
			neighbor.target = self.eval_target(neighbor.solution)
			# self.logger.debug("Neighbor : %s", neighbor)

			# Accept the neighbor if its objective is better
			# or if the total consumption does not exceed solar production
			if neighbor.target<current.target:
				self.logger.debug("---> Keeping the neighbor objective : %s", neighbor)
				current.solution = neighbor.solution
				goal = self.eval_target(best.solution)
				if neighbor.target<goal:
					self.logger.debug("---> This is the best so far")
					best = neighbor
			else:
				# Accept the neighbor with a certain probability
				probability = math.exp(
					(current.target - neighbor.target) / temperature
				)
				if (threshold := random.random()) < probability:
					current.solution = neighbor.solution
					self.logger.debug(
						"---> Keeping the neighbor objective because "
						"threshold (%.2f) is less than probability (%.2f)",
						threshold, probability,
					)
				# else: self.logger.debug("--> Not accepting")

			# Reduce the temperature
			temperature *= self.algo_params.cooling_factor
			# self.logger.debug(" !! Temperature %.2f", temperature)
			if temperature < self.algo_params.min_temperature:
				break
		return best

	def eval_target2(self, solution):
		"""
		Custom implementation of evalTarget()
		"""
		based_consumption = self._net_consumption-self._total_power_of_initial_equipments
		devices_consumption = OptimizationAlgorithm.devices_consumption(solution)
		new_consumption = based_consumption+devices_consumption
		# Price if we use this consumption
		if new_consumption<0:
			new_price = new_consumption*self.prices.sell
		else:
			new_price = new_consumption*self.prices.buy
		# Price if we report consumption on night
		if based_consumption<0:
			else_price = based_consumption*self.prices.sell
		else:
			else_price = based_consumption*self.prices.offpeak
		ratio = new_price-else_price
		self.logger.debug("evalTarget2(%s) : %s",solution,ratio)
		return ratio

	def eval_target(self, solution) -> float:
		"""
		Calculate the objective: minimize the surplus of solar production
		discharges = 0 if netConsumption >= 0 else -netConsumption
		solarConsumption = min(solarProduction, solarProduction - discharges)
		totalConsumption = netConsumption + solarConsumption
		"""
		total_equipment_power = OptimizationAlgorithm.devices_consumption(solution)
		return self.eval_target_cb(total_equipment_power)

	@functools.lru_cache(maxsize=10000)
	def eval_target_cb(self, total_equipment_power):
		"""
		Callback of evalTarget() used for cache because 'solution' is unhashable
		"""
		total_equipment_power_diff = total_equipment_power - self._total_power_of_initial_equipments
		new_net_consumption = self._net_consumption + total_equipment_power_diff
		if new_net_consumption < 0:
			new_import = 0
			new_discharges = -new_net_consumption
		else:
			new_import = new_net_consumption
			new_discharges = 0
		new_solar_consumption = min(
			self.solar_production, self.solar_production - new_discharges
		)
		new_total_consumption = (
			new_net_consumption + new_discharges
		) + new_solar_consumption
		self.logger.debug(
			"Objective: this solution adds %.3fW to the initial consumption."
			"New net consumption=%.3fW. New discharges=%.3fW. New total consumption=%.3fW",
			total_equipment_power_diff, new_net_consumption, new_discharges, new_total_consumption,
		)
		forced_sell_cost = self.prices.sell * (1.0 - self.prices.sell_tax / 100.0)
		if self.prices.buy + forced_sell_cost == 0:
			self.logger.warning(
				"Buy cost and forced sell cost are <= 0. "
				"Objective is set to 0.0"
			)
			import_coefficients = 0.0
			discharge_coefficients = 0.0
		else:
			import_coefficients = (self.prices.buy) / (self.prices.buy + forced_sell_cost)
			discharge_coefficients = (forced_sell_cost) / (self.prices.buy + forced_sell_cost)
		return import_coefficients * new_import + discharge_coefficients * new_discharges

	def generate_initial_solution(self, solution):
		"""
		Generate the initial solution (which is the solution given in argument) 
		and calculate the total initial power
		"""
		self._total_power_of_initial_equipments = OptimizationAlgorithm.devices_consumption(solution)
		return copy.deepcopy(solution)

	@staticmethod
	def devices_consumption(solution):
		"""
		The total power consumption for all active equipment
		"""
		return sum(equipment.requested_power
			for equipment in solution if equipment.state)

	def eval_new_power(self, equipment):
		"""
		Calculate a new power
		"""
		choices = []
		power_min_to_use = equipment.power_values[0]
		if equipment.current_power > power_min_to_use:
			choices.append(-1)
		if equipment.current_power < equipment.power_max:
			choices.append(1)

		if len(choices) <= 0:
			# No changes
			return equipment.current_power
		# Find the index of closest power possible value
		current_power_index, current_power_value = min(
			equipment.power_values.items(),
			key=lambda x: abs(equipment.current_power - x[1])
		)
		requested_power_idx = random.choice(choices) + current_power_index
		requested_power_idx = max(requested_power_idx, 0)
		if len(equipment.power_values) <= requested_power_idx:
			requested_power_idx = len(equipment.power_values) - 1
		requested_power = equipment.power_values.get(requested_power_idx)
		self.logger.debug("Change power to %d, currentPower=%d", requested_power, current_power_value)
		return requested_power

	def _equipmentswap(self, solution):
		"""Swap the state of a random equipment"""
		neighbor = copy.deepcopy(solution)

		usable = [eqt for eqt in neighbor if eqt.is_usable]

		if len(usable) <= 0:
			return neighbor

		equipment = random.choice(usable)

		state = equipment.state
		can_change_power = equipment.can_change_power
		is_waiting = equipment.is_waiting

		# Current power is the last requestedPower
		# currentPower = equipment.requestedPower
		power_max = equipment.power_max
		if can_change_power:
			power_min = equipment.power_values[0]
		else:
			# If power is not manageable, min = max
			power_min = power_max

		if (not can_change_power and is_waiting) or (
			not state and can_change_power and is_waiting
		):
			self.logger.debug("not canChangePower and isWaiting -> do nothing")
			return neighbor

		if state and can_change_power and is_waiting:
			# Calculate a new power but do not switch off (because waiting)
			requested_power = self.eval_new_power(equipment)
			assert (
				requested_power > 0
			), "requestedPower should be > 0 because isWaiting is True"

		elif state and can_change_power and not is_waiting:
			# Change power and accept switching off
			requested_power = self.eval_new_power(equipment)
			if requested_power <= power_min:
				# Deactivate the equipment
				equipment.state = False
				requested_power = 0

		elif not state and not is_waiting:
			# Turn on
			equipment.state = not state
			requested_power = power_min

		elif state and not is_waiting:
			# Turn off
			equipment.state = not state
			requested_power = 0

		elif "requestedPower" not in locals():
			self.logger.error("We should not be here. equipment=%s", equipment)
			assert False, "Requested power was not calculated. This is not normal"

		equipment.requested_power = requested_power

		# self.logger.debug("      -- Swapping %s max power of %.2f. It changes to %s",
		# 	equipment.name, equipment.requestedPower, equipment.state,)
		return neighbor

	@functools.lru_cache(maxsize=20000)
	def genetic_get_power(self, fake_value, index):
		"""
		Retrieve the real value from the fakeValue
		witch is a number between 0 and OptimizationAlgorithm.GENETIC_MODULO
		"""
		real_values = self._equipments[index].power_values
		l = len(real_values)
		if l<OptimizationAlgorithm.GENETIC_MODULO:
			idx = fake_value%l
		else:
			fact = l/OptimizationAlgorithm.GENETIC_MODULO
			idx = round(fact*fake_value)
			if idx >= l:
				idx = l-1
		return real_values[idx]

	 # pip install scikit-opt
	# Genetic algorythm (sko.GA) but with reference to all the context.
	@dataclass
	class ParamGA(GA):
		"""
		@dataclass to manage parameters of Genetic Algorythms.
		"""
		custom_param: str

		def __init__(self, custom_param, func, ga:GA):
			super().__init__(
				func, ga.n_dim,ga.size_pop,ga.max_iter,
				ga.prob_mut,ga.lb,ga.ub,
				ga.constraint_eq,ga.constraint_ueq,
				ga.precision,ga.early_stop
			)
			self.custom_param = custom_param
			def func_transformed(x):
				return np.array([func(self.custom_param, tuple(y)) for y in x])
			self.func = func_transformed

	@staticmethod
	def eval_target3(custom_param, x):
		"""
		Function to optimize for geneticAlgorithm()
		"""
		# print("evalTarget3(", x,")")
		devices_consumption = 0
		for i,v in enumerate(x):
			devices_consumption += custom_param.genetic_get_power(v, i)
		return custom_param.eval_target3_cb(devices_consumption)

	@functools.lru_cache(maxsize=5000)
	def eval_target3_cb(self, devices_consumption):
		"""
		Call-back of function to optimize for geneticAlgorithm().
		Used for cache because list parameters can't be cached.
		"""
		# Price if we use this consumption
		based_consumption = self._net_consumption-self._total_power_of_initial_equipments
		new_consumption = based_consumption+devices_consumption
		if new_consumption<0:
			new_price = new_consumption*self.prices.sell
		else:
			new_price = new_consumption*self.prices.buy
		# Price if we report consumption on night
		else_consumption = based_consumption+self.solar_production
		if else_consumption<0:
			else_price = else_consumption*self.prices.sell
		else:
			else_price = else_consumption*self.prices.offpeak
		ratio = pow(new_price-else_price, 2)
		self.logger.debug("evalTarget3(%s) : Consumption: %s;%s : prices: %s;%s : %s",
				devices_consumption,new_consumption,else_consumption,new_price,else_price,ratio)
		return ratio

	def genetic_algorithm(self):
		"""
		Use genetic algorythm to find the best solution
		"""
		ga0 = GA(
			func=self.eval_target3,
			n_dim=len(self._equipments),
			size_pop=50,      # Population size
			max_iter=200,     # Generations
			prob_mut=0.1,     # Mutation probability
			lb=0, ub=OptimizationAlgorithm.GENETIC_MODULO, # Use modulo to adapt
			precision=1,      # Treat variables as integers (0 or 1)
		)
		ga = self.ParamGA(custom_param=self, func=self.eval_target3, ga=ga0)
		# print(f"Run Genetic Algorythm for {self._equipments}")
		best_x, best_y = ga.run()
		for i,v in enumerate(best_x):
			self._equipments[i].requested_power = self.genetic_get_power(v, i)
		best = OptimizationAlgorithm.Solution(self._equipments, best_y)
		# Clear caches to free memory
		#  on next call class's attributes will be differents, so caches will be wrong.
		# self.logger.debug("Caches : %s; %s;",
		# 	self.evalTarget3CB.cache_info(), self.geneticGetPower.cache_info())
		self.eval_target3_cb.cache_clear()
		self.genetic_get_power.cache_clear()
		return best
