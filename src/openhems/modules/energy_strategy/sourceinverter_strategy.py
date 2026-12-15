"""
Case dual-source managed by controlled "source inverter" :
- Solar pannel and batterie managed by MPPT
- Grid
Strategy is to :
- Use grid energy when battery level is low and solar production less than consumption
- Reverse if battery level is medium and/or solar production higher
	than conumption during a certain time : batteryCapacity enought for x minutes,
	solarProductionPower>consomation from y minutes, x+y>z
Advantages : No electricity goes in grid.
Disadvantages : Could not charge battery on off-peak grid hours
 if there is not so much solar production

#TODO : Implemented - Call - Conf - TestAuto - RunOk - InProd : 0/6
"""

import logging
from openhems.modules.network.network import Network, POWER_MARGIN
from .solarbased_strategy import SolarBasedStrategy, GeoPosition

class SourceInverterStrategy(SolarBasedStrategy):
	"""
	Case dual-source managed by controlled "source inverter" :
	- Solar pannel and batterie managed by MPPT
	- Grid
	Strategy is to :
	- Use grid energy when battery level is low and solar production less than consumption
	- Reverse if battery level is medium and/or solar production higher than conumption
	Advantages : No electricity goes in grid.
	Disadvantages : Could not charge battery on off-peak grid hours
	 if there is- not so much solar production
	"""

	def __init__(self, strategy_id:str, network: Network, geoPosition: GeoPosition, config):
		self.logger = logging.getLogger(__name__)
		self.logger.info("SourceInverterStrategy({config})")
		super().__init__(strategy_id, network, geoPosition)
		self.inverter_id = config.get("inverterId", "")

	def switch2solar_production(self, switch2solar_production:bool= True):
		"""
		Switch to solar production if switch2solarProduction=True
		Else switch to grid production, all solar production will go to battery
		"""
		del switch2solar_production
		# TODO
		return True

	def update_network_using_public_grid_source(self):
		"""
		When we use public grid source
		"""
		battery = self.network.get_battery()
		solar_production = self.network.getSolarProduction()
		if self.is_day_time():
			self.grid_time += 1
		power_consumption = self.network.get_current_power()
		if (battery.get_level()>=battery.high_level) \
				or (battery.get_level()>battery.low_level \
				and solar_production>power_consumption):
			if self.switch2solar_production():
				self.logger.info("Switched to solar production successfully.")
			else:
				self.logger.warning("Fail to switch to solar production.")
		else: # If solar production shouldn't satisfy switchable consumption, switch on devices.
			if self.its_stressy_day() and self.is_off_peak_time():
				self.switch_on_max()
			else:
				self.switch_on_critic_devices(switch_off_others=True)

	def update_network_using_private_source(self):
		"""
		When we use solar panel&batteries&wind private sources.
		"""
		battery = self.network.get_battery()
		solar_production = self.network.getSolarProduction()
		if self.is_day_time():
			self.solar_time += 1
		power_consumption = self.network.get_current_power()
		# if Critic battery level
		if (battery.get_level()<battery.low_level \
					and solar_production<power_consumption\
				) or battery.get_level()<battery.minLevel:
			self.network.switch_off_all()
			if self.switch2solar_production(False):
				self.logger.info("Switched to grid source successfully.")
			else:
				self.logger.warning("Fail to switch to grid source.")
		else: # Try to minimize battery charge/discharge cycles
			if self.switch_on_critic_devices(switch_off_others=False):
				pass
			else:
				if solar_production<power_consumption-POWER_MARGIN:
					self.network.switchOff(power_consumption-solar_production)
				elif solar_production>power_consumption+POWER_MARGIN:
					self.network.switch_on(solar_production-power_consumption)

	def update_network(self, cycle_duration:int, now=None):
		"""
		Update the Network
		"""
		del now
		if self.network.is_grid_source_on():
			self.update_network_using_public_grid_source()
		else: # Grid source is off as it is an inverter
			self.update_network_using_private_source()
		return cycle_duration
