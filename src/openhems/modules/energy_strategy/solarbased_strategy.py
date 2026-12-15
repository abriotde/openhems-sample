"""
Super class for all solar-based strategy
"""

import datetime
from dataclasses import dataclass
import astral
from astral.sun import sun
from openhems.modules.network.network import Network
from openhems.modules.util import ConfigurationManager
from .energy_strategy import EnergyStrategy

@dataclass
class GeoPosition:
	"""
	Class to represent Geographical position 
	"""
	lat:float
	lon:float
	alt:float

	def get_lat_lon(self):
		"""
		Return array of latitude/longitude. 
		"""
		return [self.lat, self.lon]

class SolarBasedStrategy(EnergyStrategy):
	"""
	Super class for all solar-based strategy
	:param strategyId: A string as nameid
	:param network: An Network representing the home electricity network
	:param configurationGlobal: An ConfigurationManager representing the wall application configuration
	"""
	def  __init__(self, strategy_id, network:Network,
			configuration_global:ConfigurationManager , myLogger=None):
		super().__init__(strategy_id, network, myLogger)
		self.geoposition = GeoPosition(
			configuration_global.get("localization.latitude"),
			configuration_global.get("localization.longitude"),
			configuration_global.get("localization.altitude")
		)
		self._nightime = False
		self._sunrise = datetime.datetime.now() # TODO
		self._sunset = datetime.datetime.now() # TODO
		self.timezone = datetime.datetime.now(datetime.timezone.utc)\
			.astimezone().tzinfo
		self.location = astral\
			.LocationInfo('Custom Name', 'My Region', \
				str(self.timezone), self.geoposition.lat, self.geoposition.lon)
		self.grid_time = 0
		self.solar_time = 0
		self.last_autonomous_ratio = 0
		# Init self._sunset && self.location before calling isDayTime()
		self.is_day_time()

	# def updateNetwork(self, cycleDuration:int, now=None):
	# 	"""
	# 	Update the Network.
	# 	"""
	# 	return super().updateNetwork(cycleDuration, now)

	def get_autonomous_ratio(self):
		"""
		Get a ratio of autonomy from last 24h.
		"""
		if (self.solar_time+self.grid_time)>0:
			return 100 * self.solar_time / (self.solar_time+self.grid_time)
		return 0

	def is_day_time(self, now=None):
		"""
		Return True if it's daytime, else return false if it's nighttime
		usefull for solar production management
		"""
		if now is None:
			now = datetime.datetime.now()
		if self._nightime:
			if now>self._sunrise:
				self._nightime = False
		else:
			if now>self._sunset:
				self._nightime = True
				tomorow_date = datetime.date.today() + datetime.timedelta(days=1)
				sun_params = sun(self.location.observer, date=tomorow_date)
				self._sunrise = sun_params['sunrise'].astimezone(self.timezone)
				self._nightime = sun_params['sunset'].astimezone(self.timezone)
				self.last_autonomous_ratio = self.get_autonomous_ratio()
				self.solar_time = self.grid_time = 0

	def its_stressy_day(self):
		"""
		Return true if we should lack energy today
		"""
		return self.last_autonomous_ratio<50 and self.get_autonomous_ratio()<50

	def switch_on_critic_devices(self, switch_off_others:bool=False):
		"""
		Switch on devices witch must start now  to finish on time.
		If switchOffOthers is true, it will switch off others devices on
		"""
		# TODO

	def is_off_peak_time(self):
		"""
		@return: True if we are in off-peak time. 
		If there is none off-peak's return true 
		(Like we are always on off-peak time, so we  can use electricity
		 all the time as we want nethermind.)
		"""
		hours_range = self.network.get_hours_ranges()
		in_offpeak_range, _, _ = hours_range.check_range()
		return in_offpeak_range
