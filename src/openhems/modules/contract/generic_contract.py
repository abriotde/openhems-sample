"""
Generic class to manage contracts when no more precise one is available
"""

import datetime
import logging
from openhems.modules.util import HoursRanges, CastUtililty


class GenericContract:
	"""
	Generic contrat with simple offpeak-hours management
	"""
	logger = logging.getLogger(__name__)

	def __init__(self, hours_ranges=None, default_price=0.0, out_range_price=0.15, sell_price=0.0):
		if hours_ranges is None:
			self.hours_ranges = HoursRanges([], out_range_cost=default_price)
		else:
			self.hours_ranges = HoursRanges(
				hours_ranges, default_cost=default_price , out_range_cost=out_range_price
			)
		self._in_offpeak_range = None
		self.sell_price = sell_price
		self.range_end = datetime.datetime.now()

	@staticmethod
	def fromdict(dict_conf, configuration):
		"""
		Parse a configuration dict to create a GenericContract
		"""
		hours_ranges, default_price, out_range_price, sell_price = \
			GenericContract.extract_from_dict(dict_conf, configuration)
		return GenericContract(hours_ranges, default_price, out_range_price, sell_price=sell_price)

	@staticmethod
	def extract_from_dict(dict_conf, configuration):
		"""
		Parse a configuration dict to get key values: 
		Return tuple of (peakPrice, offpeakPrice, hoursRanges)
		"""
		keys = (dict_conf, configuration, "generic")
		default_price = GenericContract.get("defaultPrice", keys, "float")
		out_range_price = GenericContract.get("outRangePrice", keys, "float")
		sell_price = GenericContract.get("sellPrice", keys, "float")
		# 'hoursRanges' is the historical name of 'offpeakhoursranges' (still accepted).
		hours_ranges = GenericContract.get("offpeakhoursranges", keys, "list",
			aliases=("hoursRanges",))
		return (hours_ranges, default_price, out_range_price, sell_price)

	def get_hours_ranges(self, now=None, attime=None):
		"""
		Return: hours range as dedicated type
		"""
		del now, attime
		return self.hours_ranges

	def get_off_peak_hours_ranges(self, now=None, attime=None):
		"""

		Return: off-peak hours range : list of 2-tuple of Time
		"""
		peak_price = self.get_peak_price()
		# Filter by cost==peakPrice
		ranges = list(filter(lambda x: x[2]==peak_price, self.get_hours_ranges(now, attime)))
		return ranges

	def get_peak_price(self, now=None, attime=None):
		"""
		:return float: the peak-price
		"""
		val = max(self.get_hours_ranges(now, attime).ranges, key=lambda s: s[2])
		return val[2]

	def get_off_peak_price(self, now=None, attime=None):
		"""
		:return float: the offpeak-price
		"""
		val = min(self.get_hours_ranges(now, attime).ranges, key=lambda s: s[2])
		return val[2]

	def get_known_until(self, now=None):
		"""
		Return: the datetime until which prices are known (not estimated by a default value).
		 None if prices are always known, which is the case of fixed prices/off-peak ranges.
		"""
		del now

	def get_time(self, now=None, attime=None):
		"""
		Get "attime" real value (never None)
		Consider, that if attime is None, attime=now
		And if now is None, now = datetime.datetime.now()
		"""
		if attime is None:
			attime = now
			if attime is None:
				attime = datetime.datetime.now()
		return attime


	def get_price(self, now=None, attime=None):
		"""
		now: datetime witch represent current time, default is datetime.now(). 
		 now must never go back further at runtime
		 now is used for cached time, usually it's datetime.now() except for test to simulate situations.
		attime: datetime witch represent time to check price. Default is now.
		Return: the Kw price at 'now'.
		"""
		_, _, cost = self.get_hours_ranges(now, attime).check_range(self.get_time(now, attime))
		return cost

	def get_sell_price(self, now=None, attime=None):
		"""
		now: datetime witch represent current time, default is datetime.now(). 
		 now must never go back further at runtime
		 now is used for cached time, usually it's datetime.now() except for test to simulate situations.
		attime: datetime witch represent time to check price. Default is now.
		Return: the Kw sell cost at 'now'.
		"""
		del now, attime
		return self.sell_price

	def __str__(self):
		return f"GenericContract({self.hours_ranges}, sellPrice={self.sell_price})"

	def in_offpeak_range(self, now=None, attime=None, use_cache=True):
		"""
		Return: True if we are in off-peak range.
		"""
		hours_ranges = self.get_hours_ranges()
		if hours_ranges.is_empty():
			return False
		if not use_cache or attime>self.range_end:
			(in_offpeak_range, range_end, _) = hours_ranges.check_range(attime)
			if attime==now: # Update cache if not in a futur time
				self._in_offpeak_range = in_offpeak_range
				self.range_end = range_end
			else:
				return in_offpeak_range
		return self._in_offpeak_range

	@staticmethod
	def get(key, keys, default_type=None, aliases=()):
		"""
		Function to get default value from configuration if not set in dict configuration
		Equivalent of HomeStateUpdater._getFeeder()
		Keys are not case-sensitive in the node configuration (offpeakHoursRanges is
		 offpeakhoursranges), and 'aliases' are other accepted names for the same key.
		"""
		dict_conf, configuration, classname = keys
		lower_conf = {str(k).lower(): v for k, v in dict_conf.items()}
		value = None
		for name in (key, *aliases):
			candidate = lower_conf.get(name.lower())
			if candidate is None:
				continue
			if value is None:
				value = candidate
			if candidate not in ([], ""):
				# The node configuration may be completed with an empty default
				# for 'key': an alias that is set must not be hidden by it.
				value = candidate
				break
		if value is None:
			base_key = "default.node.publicpowergrid.contract"
			testkeys = []
			# Default values use either the given case or lower case.
			for k in dict.fromkeys((key, key.lower())):
				testkeys += [base_key+"."+classname+"."+k, classname+"."+k, k]
			for k in testkeys:
				value = configuration.get(k, default_type)
				if value is not None:
					break
			if value is None:
				GenericContract.logger.warning(
					"No default value for %s. Availables are %s",
					testkeys,
					configuration.get(base_key, deepSearch=True)
				)
		elif default_type is not None:
			value = CastUtililty.to_type(default_type, value)
		return value
