"""
Case dual-source managed by controlled "hybrid inverter with security mode" :
- Solar pannel
- batterie
- Grid : disabled if off by the inverter
Strategy is to minimize load/unload battery and minimize grid consumption
Advantages : 
Disadvantages : 

TODO : Implemented - Call - Conf - TestAuto - RunOk - InProd : 6/6
"""

import logging
from openhems.modules.network.network import Network
from .solarbased_strategy import SolarBasedStrategy, GeoPosition

class HybridInverterStrategy(SolarBasedStrategy):
	"""
	Case dual-source managed by controlled "hybrid inverter with security mode" :
	- Solar pannel
	- batterie
	- Grid : disabled if off by the inverter
	Strategy is to minimize load/unload battery and minimize grid consumption
	Advantages : 
	Disadvantages : 
	"""

	def __init__(self, strategy_id:str, network:Network, geoposition:GeoPosition):
		super().__init__(strategy_id, network, geoposition)
		logging.getLogger("HybridInverterStrategy")\
			.error("SolarOnlyProductionStrategy() : TODO")
		# TODO

	def update_network(self, cycle_duration:int, now=None):
		del cycle_duration, now
		logging.getLogger("HybridInverterStrategy")\
			.error("SolarOnlyProductionStrategy.updateNetwork() : TODO")
		# TODO
		return 0
