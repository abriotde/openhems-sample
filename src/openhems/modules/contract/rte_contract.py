"""
Module to manage RTE classic contracts. Feel automaticaly offpeak-hours and all prices
"""
import time
import datetime
# import functools
import requests
from openhems.modules.network.feeder import Feeder
from openhems.modules.util import HoursRanges, ConfigurationException
from .generic_contract import GenericContract

# pylint: disable=too-few-public-methods
class RTEContract(GenericContract):
	"""
	Generic class for RTE contracts
	"""

class RTETempoContract(RTEContract):
	"""
	Contrat RTE avec option Tempo
	"""
	HOUR_DAY_CHANGE = 6
	HOUR_OFFPEAK_START = 22
	def __init__(self, *, color=None, color_next=None,
	             offpeakprices=None, peakprices=None, feederProvider=None, offpeak_hours_ranges=None):
		if offpeak_hours_ranges is None:
			offpeak_hours_ranges = [str(self.HOUR_OFFPEAK_START)+"h-"+str(self.HOUR_DAY_CHANGE)+"h"]
		if offpeakprices is None:
			offpeakprices = {"bleu":0.1, "blanc":0.2, "rouge":0.3}
		if peakprices is None:
			peakprices = {"bleu":0.4, "blanc":0.5, "rouge":0.6}
		super().__init__(offpeak_hours_ranges, out_range_price=1, default_price=0)
		self.color_ranges = {}
		# self.peakprices = peakprices
		for c in peakprices.keys():
			out_range_cost=peakprices.get(c, 1)
			default_cost=offpeakprices.get(c, 1)
			# print("RTETempoContract: HoursRanges()",defaultCost,outRangeCost,offpeakHoursRanges)
			self.color_ranges[c] = HoursRanges(
				offpeak_hours_ranges, out_range_cost=out_range_cost, default_cost=default_cost,
				timeoutCallBack=self
			)
		self.history_color = {}
		if color is not None and not isinstance(color, Feeder):
			color = feederProvider.get_feeder(color, expected_type="str")
		self.color = color
		self.last_call = ""
		self.last_color = ""
		if color_next is not None and not isinstance(color_next, Feeder):
			color_next = feederProvider.get_feeder(color_next, expected_type="str")
		self.color_next = color_next
		self.last_call_next = ""
		self.last_color_next = ""


	def __str__(self):
		return (f"RTETempoContract({self.hours_ranges}, "
			f"colorRanges={self.color_ranges}, "
			f"color={self.color}, colorNext={self.color_next})")

	# idClient = "4c8e84ae-4c0a-4f00-838a-66ca6bc3a7b4"
	# idSecret = "f1a76990-3e0c-4b03-bc5e-87f94afdb956"
	# url = "https://digital.iservices.rte-france.com/open_api/tempo_like_supply_contract/v1"
	# https://www.api-couleur-tempo.fr/api
	def call_api_rte_tempo(self, day):
		"""
			Use https://www.api-couleur-tempo.fr/api/ API to get TempoColori of a day.
		"""
		# print(f"callApiRteTempo({day})", file=sys.stderr)
		url = "https://www.api-couleur-tempo.fr/api/jourTempo/"+day
		ret_val = None
		for _ in range(3): # Could be usefull for 502 error
			self.logger.debug("Call API %s.", url)
			# User-Agent is mandatory else 502 error
			response = requests.get(url, timeout=10, allow_redirects=False,
						   headers={'User-Agent': 'Mozilla/5.0'})
			if response.status_code!=200:
				self.logger.error("Error get(%s) : %d", url, response.status_code)
				if response.status_code==502:
					self.logger.warning("Error 502: Retry in 2 seconds")
					time.sleep(2)
				else:
					return ret_val
			else:
				self.logger.debug("Response: %s", response.text)
				vals = response.json()
				color = vals['codeJour']
				color_map = {1: "bleu", 2: "blanc", 3: "rouge"}
				ret_val = color_map.get(color)
				if ret_val is None:
					self.logger.error(
						"Call API url='%s' return '%s' witch is not a valid value. Values given are : %s",
						url, color, vals)
				# print(f" callApiRteTempo({day}):{retVal}")
				return ret_val
		return ret_val
	# callApiRteTempo("tomorrow")
	# callApiRteTempo("today")
	# callApiRteTempo("2025-03-02")

	def get_color(self, now=None, attime=None):
		"""
		Return "day color". As it change every day, keep cache for 1 hour at least
		"""
		# print(f"getColor({now}, {attime})", file=sys.stderr)
		if isinstance(self.color, str):
			# self.logger.debug("getColor() : STR(%s)", self.color)
			return self.color
		if now==attime or attime is None:
			return self.get_cur_color(now)
		if now is None:
			now = datetime.datetime.now()
		daytime = self.get_color_date(attime)
		if self.get_color_date(now)==daytime:
			return self.get_cur_color(now)
		if attime>now:
			return self.get_next_color(now)
		ret_val = self.get_history_color(daytime)
		# self.logger.debug("getColor() : getHistoryColor() : %s", retVal)
		return ret_val

	# @functools.cache
	def get_history_color(self, attime):
		"""
		Return the color of a passed date.
		"""
		# print(f"getHistoryColor({attime})", file=sys.stderr)
		if not isinstance(attime, str):
			day = self.get_color_date(attime)
		else:
			day = attime
		return self.call_api_rte_tempo(day)

	def get_color_date(self, attime):
		"""
		return the date in ISO format of a datetime.
		As a color date start at HOUR_DAY_CHANGE hour on morning
		  and end at HOUR_DAY_CHANGE hour the next day. 
		So a day last 24h and can be represent by a standard date 'Y-m-d'
		 but they are not corresponding.
		"""
		if int(attime.strftime("%H"))<self.HOUR_DAY_CHANGE:
			attime = attime-datetime.timedelta(days=1)
		return attime.strftime("%Y-%m-%d")

	def get_next_color(self, now=None):
		"""
		Return the next day color according to Home-Assistant
		Warning: A beter way would be to use Web API directly
		"""
		# print(f"getNextColor({now})", file=sys.stderr)
		if now is None:
			now = datetime.datetime.now()
		cur_call = now.strftime("%Y%m%d%H")
		if self.last_call_next!=cur_call:
			if self.color_next is not None:
				self.last_color_next = self.color_next.get_value().lower()
			else:
				self.last_color_next = self.call_api_rte_tempo("tomorrow")
			# TODO : check lastColorlNext is coherent
			self.last_call_next = cur_call
		return self.last_color_next

	def get_cur_color(self, now=None):
		"""
		Return the current day color according to Home-Assistant
		Warning: A beter way would be to use Web API directly
		"""
		if now is None:
			now = datetime.datetime.now()
		cur_call = now.strftime("%Y%m%d%H")
		if self.last_call!=cur_call:
			if self.color is not None:
				color = self.color.get_value()
				if color is None or not isinstance(color, str):
					self.logger.warning("RTETempoContract.getCurColor() : color is None, use the API")
					color = self.call_api_rte_tempo("today")
				self.last_color = color.lower()
			else:
				self.last_color = self.call_api_rte_tempo("today")
			self.last_call = cur_call
		# print("getColor() => ", self.lastColor)
		return self.last_color

	def get_hours_ranges(self, now=None, attime=None):
		"""
		Return: hours range as dedicated type
		!!! Warning : This function is not thread-safe !!!
			as one colorRange is used in multi context changing it's Limits.
		"""
		color = self.get_color(now, attime)
		# print("getHoursRanges() : color=", color, file=sys.stderr)
		hours_ranges = self.color_ranges.get(color)
		if hours_ranges is None:
			raise ConfigurationException(
				f"getHoursRanges() : RTETempoContract : Color '{color}' is not defined in configuration."
				"The configuration must specified it or the API not get this.")
		mytime = self.get_time(now, attime)
		hour = mytime.hour
		if hour<self.HOUR_DAY_CHANGE:
			timeout = mytime.replace(hour=self.HOUR_DAY_CHANGE, minute=00, second=00)
			mytime -= datetime.timedelta(hours=self.HOUR_DAY_CHANGE+1) # Go to previous day
			time_start = mytime.replace(hour=self.HOUR_DAY_CHANGE, minute=00, second=00)
			# Warning: During 1 secons at 06:00:00, 2 hoursRange are possible,
			#  but it's less a problem than 1 second of no ranges.
		else:
			time_start = mytime.replace(hour=self.HOUR_DAY_CHANGE, minute=00, second=00)
			mytime += datetime.timedelta(hours=25-self.HOUR_DAY_CHANGE) # Go to next day
			timeout = mytime.replace(hour=self.HOUR_DAY_CHANGE, minute=00, second=00)
		hours_ranges.set_limits(time_start, timeout)
		return hours_ranges

	# pylint: disable=arguments-differ
	@staticmethod
	def fromdict(dict_conf, configuration, networtUpdater):
		keys = (dict_conf, configuration, "rtetempo")
		color_feeder = GenericContract.get("color", keys)
		color_next_feeder = GenericContract.get("nextcolor", keys)
		colors = ["bleu", "blanc", "rouge"]
		peak_price = {}
		for c in colors:
			price = GenericContract.get("peakprice."+c, keys)
			peak_price[c] = price
		offpeak_price = {}
		for c in colors:
			price = GenericContract.get("offpeakprice."+c, keys)
			offpeak_price[c] = price
		offpeak_hours_ranges = GenericContract.get("offpeakhoursranges", keys, "list")
		return RTETempoContract(color=color_feeder, color_next=color_next_feeder,
		        peakprices=peak_price, offpeakprices=offpeak_price,
		        offpeak_hours_ranges=offpeak_hours_ranges,
				feederProvider=networtUpdater)

class RTEHeuresCreusesContract(RTEContract):
	"""
	Contrat RTE avec option Heures-Creuses
	"""
	@staticmethod
	def fromdict(dict_conf, configuration):
		keys = (dict_conf, configuration, "rteheurescreuses")
		peak_price = GenericContract.get("peakprice", keys, "float")
		offpeak_price = GenericContract.get("offpeakprice", keys, "float")
		offpeak_hours_ranges = GenericContract.get("offpeakhoursranges", keys, "list")
		return RTEHeuresCreusesContract(
			offpeak_hours_ranges, out_range_price=peak_price, default_price=offpeak_price
		)

class RTETarifBleuContract(RTEContract):
	"""
	Contrat RTE avec Tarif-Bleu
	"""
	def __init__(self, price):
		super().__init__(price)

	@staticmethod
	def fromdict(dict_conf, configuration):
		keys = (dict_conf, configuration, "rtetarifbleu")
		price = GenericContract.get("price", keys, "float")
		# pylint: disable=unexpected-keyword-arg, no-value-for-parameter
		return RTETarifBleuContract(default_price=price)
