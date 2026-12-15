"""
It's the simplest use case to manage solar-electricity.
Usefull for fixed public grid price (No offpeak prices).
Case offpeak + solar-panel, use emhass or simulated annealing strategy

#TODO : TestAuto - RunOk - InProd : 3/6
"""
from openhems.modules.network.network import Network
from openhems.modules.util import ConfigurationManager
from .solarbased_strategy import SolarBasedStrategy

class SolarNoSellStrategy(SolarBasedStrategy):
	"""Could be named too NoBuy
	* Start the device when production > consommation + X * consommationDevice (during Y cycles?)
	* Stop a device if production < consommation - (1-X) * consommationDevice (during Y cycles?)
	If X==0 we could never sell electricity
	(If there is enough device consumption and the cycle duration is enough quick).
	If X==1 we could never buy electricity
	(If produce enough and the cycle duration is enough quick).
	But with a margin every thing get harder because we want "+ margin" for no-sell
	and "- margin" for no-buy.
	We found a solution using "- ratio*margin" and ratio between on interval [-1 ; 1]
	Problem is that precedent solutions do not whork with X = -1, So X = - (((ratio-1)²-4)/4)
	then even if ratio is in [-1 ; 1] X stay in [0 ; 1]
	* Ratio = -1, production<consumption : no sell
	* Ratio = 1, consumption<production : no buy
	The good news is that for 0 it's something between, and even for 2 or -2.
	"""

	def __init__(self, mylogger, network: Network,
			configuration_global:ConfigurationManager, configurationStrategy:dict,
			*, strategy_id:str="nosell"):
		super().__init__(strategy_id, network, configuration_global, mylogger)
		self._ratio = configurationStrategy.get("ratio")
		self._margin = configurationStrategy.get("margin")
		self._cycle_duration = configurationStrategy.get("cycleDuration")
		self._ref_coefficient = configurationStrategy.get("refCoefficient")
		self.logger.info("SolarNoSellStrategy()")
		self._cycle_nb = 0 # determine the number of cycles.
		# If cycleNb == +X, coef was positive during last X cycles
		# If cycleNb == -X, coef was negative during last X cycles
		self._coefs = [] # List of last cycleNb coefs

	def check(self, now=None):
		"""
		Nothing todo
		"""
		del now

	def switch_on_devices(self, power_margin):
		"""
		Switch on devices if production > consommation + X * consommationDevice
		Can switch on many devices if there is enought power powerMargin
		"""
		assert power_margin>self._margin
		for node in self.get_nodes():
			if node.is_on():
				continue
			# production > consommation + X * consommationDevice - powerMargin
			#  = (production - consommation) > X * consommationDevice
			#  = powerMargin  > X * consommationDevice
			# powerMargin+(((ratio-1)²-4)/4)*consommationDevice-ratio*margin>0
			coef = power_margin+((pow(self._ratio-1, 2)-4)/4)*node.get_max_power() \
				-self._ratio*self._margin
			if coef<=0:
				continue
			self._cycle_nb = self._cycle_nb+1 if self._cycle_nb>=0 else 1
			c = self._cycle_nb
			self._coefs[c-1] = coef
			self.logger.info("SolarNoSellStrategy: coef+=%s", coef)
			if (c>=self._cycle_duration
					or sum(self._coefs[slice(0,c)])>self._ref_coefficient):
				if self.switch_schedulable(node, True):
					power_margin -= node.get_max_power()
					if power_margin<=0:
						return True
		return False

	def switch_off_devices(self, power_margin):
		"""
		Switch off devices if production < consommation - (1-X) * consommationDevice
		Can switch off many devices if there is enought power powerMargin
		"""
		assert power_margin<self._margin
		# Reverse because begin to switch off nodes with lowest priority
		for node in reversed(self.get_nodes()):
			if not node.is_on():
				continue
			# production < consommation - (1-X) * consommationDevice
			#  = (production - consommation) < (X-1) * consommationDevice
			# Solution with coef between -1 and 1 : X = - (((ratio-1)²-4)/4)
			# powerMargin+(1+(((ratio-1)²-4)/4))*consommationDevice-ratio*margin<0
			coef = power_margin+(1+((pow(self._ratio-1, 2)-4)/4))*node.get_current_power() \
				-self._ratio*self._margin
			if coef>=0:
				continue
			self._cycle_nb = self._cycle_nb-1 if self._cycle_nb<=0 else -1
			c = -1*self._cycle_nb
			self._coefs[c-1] = coef
			self.logger.info("SolarNoSellStrategy: coef-=%s", coef)
			if (c>=self._cycle_duration
					or sum(self._coefs[slice(0,c)])>self._ref_coefficient):
				if self.switch_schedulable(node, False):
					power_margin += node.get_max_power()
					if power_margin>=0:
						return True
		return False

	def apply(self, cycle_duration, now):
		"""
		Called on each loop to switch on/off devices.
		Switch on devices if production > consommation + X * consommationDevice
		Switch off devices if production < consommation - (1-X) * consommationDevice
		Chances are we avoid ping-pong effect because when start device, we use max power,*
		  but usually the real power is lower, and it's this we use to switch off
		"""
		del now
		self.logger.debug("SolarNoSellStrategy.apply()")
		consumption = self.network.get_current_power()
		consumption_battery = self.network.get_current_power("battery")
		production_solar_panel = self.network.get_current_power("solarpanel")
		power_margin = production_solar_panel - consumption + consumption_battery
		if power_margin>self._margin:
			if self.switch_on_devices(power_margin):
				return max(cycle_duration/5, 3)
		elif power_margin<self._margin:
			if self.switch_off_devices(power_margin):
				return max(cycle_duration/5, 3)
		# TODO : Return short timeout if we switch on a device,
		#  to quicly react if it's not enough (or too much)
		#  (more chances are the state will evolv after).
		return cycle_duration
