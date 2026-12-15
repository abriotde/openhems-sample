"""
Case off-grid: minimize battery solicitation

#TODO : Implemented - Call - Conf - TestAuto - RunOk - InProd : 0/6
"""

import logging
from openhems.modules.network.network import Network
from .solarbased_strategy import SolarBasedStrategy, GeoPosition

class OffGridStrategy(SolarBasedStrategy):
	"""
	Case off-grid: minimize battery solicitation
	"""

	def __init__(self, strategy_id:str, network: Network, geoposition: GeoPosition, config):
		super().__init__(strategy_id, network, geoposition)
		self.logger = logging.getLogger(__name__)
		self.logger.info("OffGridStrategy()")
		self.network = network
		self.max_battery_level = config.get("maxBattery", 95)
		self.hight_battery_level = config.get("hightBattery", 80)
		self.low_battery_level = config.get("lowBattery", 20)
		self.min_battery_level = config.get("minBattery", 5)

	def update_network(self, cycle_duration:int, now=None):
		del now
		# batteryLevel = self.network.getBatteryLevel()
		# solarProduction = self.network.getSolarProduction()
		# TODO
		return cycle_duration
