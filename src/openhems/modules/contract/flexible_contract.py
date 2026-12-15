"""
Module to manage flexible (dynamic) contracts: the price changes by slot
 (usually 15 minutes or 1 hour) according to a market, and is known in advance
 (day-ahead). Ex: Sobry SoFlex, Frank Energie, ...
Off-peak periods are not fixed: they are deduced from the prices of the day.
A subclass has only to implement getSlots() to give the prices.
"""
import datetime
import statistics
from openhems.modules.util import HoursRanges, Time
from .generic_contract import GenericContract


# pylint: disable=too-many-instance-attributes
class FlexibleContract(GenericContract):
	"""
	Contract with a price by slot, and off-peak periods deduced from these prices:
	 the cheapest slots for a total of 'offpeakHours' hours by day,
	 but never a slot with a price above 'maxOffpeakPrice'.
	:param float defaultPrice: price used when the prices of the day are not available
	:param float sellPrice: sell price in EUR/kWh
	:param float offpeakHours: total duration (hours/day) of the cheapest slots
	 considered as off-peak
	:param float maxOffpeakPrice: price in EUR/kWh above which a slot is never off-peak
	 (None: no limit)
	"""
	KEEP_DAYS = 3

	def __init__(self, *, default_price=0.2, sell_price=0.0, offpeak_hours=8, max_offpeak_price=None):
		super().__init__(None, default_price=default_price, out_range_price=default_price,
		                 sell_price=sell_price)
		self.default_price = default_price
		self.offpeak_hours = offpeak_hours
		self.max_offpeak_price = max_offpeak_price
		self._slots_cache = {}    # day => ([(start datetime, price)...], slot duration)
		self._offpeak_cache = {}  # day => set of start datetime of off-peak slots
		self._ranges_cache = {}   # day => HoursRanges

	def __str__(self):
		return (f"{type(self).__name__}(defaultPrice={self.default_price}, "
			f"sellPrice={self.sell_price}, offpeakHours={self.offpeak_hours}, "
			f"maxOffpeakPrice={self.max_offpeak_price})")

	@staticmethod
	def extract_flexible_from_dict(dict_conf, configuration, classname):
		"""
		Parse a configuration dict to get the FlexibleContract constructor parameters.
		:return dict: keyword arguments of FlexibleContract.__init__()
		"""
		keys = (dict_conf, configuration, classname)
		return {
			"default_price": GenericContract.get("defaultPrice", keys, "float"),
			"sell_price": GenericContract.get("sellPrice", keys, "float"),
			"offpeak_hours": GenericContract.get("offpeakHours", keys, "float"),
			"max_offpeak_price": GenericContract.get("maxOffpeakPrice", keys, "float"),
		}

	def get_slots(self, day, now=None):
		"""
		To be implemented by subclasses.
		:param date day: day to get
		:param datetime now: current time
		:return list: [(datetime start, price in EUR/kWh), ...] sorted by time,
		 slots are regular and cover the day from 00h00. Empty if not available.
		"""
		raise NotImplementedError(f"{type(self).__name__}.getSlots() must be implemented")

	def _get_day_slots(self, now, day):
		"""
		Return: ([(start datetime, price)...], slot duration) of a day,
		 or None if the day is not fully available.
		"""
		data = self._slots_cache.get(day)
		if data is not None:
			return data
		slots = self.get_slots(day, now)
		if len(slots) < 2:
			return None
		duration = min(b[0] - a[0] for a, b in zip(slots, slots[1:]))
		# A day is 24h (23h or 25h when changing hour)
		covered = len(slots) * duration
		if (slots[0][0].hour, slots[0][0].minute) != (0, 0) \
				or covered < datetime.timedelta(hours=23):
			return None
		data = (slots, duration)
		for old in [d for d in self._slots_cache if d < day - datetime.timedelta(days=self.KEEP_DAYS)]:
			for cache in (self._slots_cache, self._offpeak_cache, self._ranges_cache):
				cache.pop(old, None)
		self._slots_cache[day] = data
		return data

	def get_price(self, now=None, attime=None):
		"""
		Return: the kWh price at 'attime' (default now),
		 or defaultPrice if the prices are not available.
		"""
		if now is None:
			now = datetime.datetime.now()
		mytime = self.get_time(now, attime)
		data = self._get_day_slots(now, mytime.date())
		if data is None:
			return self.default_price
		slots, duration = data
		for start, price in slots:
			if start <= mytime < start + duration:
				return price
		return self.default_price

	def get_known_until(self, now=None):
		"""
		Return: the end of the last slot of the consecutive available days from today
		 (Prices of the next day are published around 13h, after that getPrice() is
		 only an estimation: defaultPrice).
		 If today is not available, it is the begin of today.
		"""
		if now is None:
			now = datetime.datetime.now()
		day = now.date()
		known = datetime.datetime.combine(day, datetime.time(0))
		for _ in range(self.KEEP_DAYS):
			data = self._get_day_slots(now, day)
			if data is None:
				break
			slots, duration = data
			known = slots[-1][0] + duration
			day += datetime.timedelta(days=1)
		return known

	def get_forecast(self, now=None, hours=48):
		"""
		Return the known price forecast, from the slot of now, for the next 'hours' hours.
		:return list: [(datetime start, price EUR/kWh), ...] (not available days are skipped)
		"""
		if now is None:
			now = datetime.datetime.now()
		end = now + datetime.timedelta(hours=hours)
		forecast = []
		day = now.date()
		while day <= end.date():
			data = self._get_day_slots(now, day)
			if data is not None:
				slots, duration = data
				forecast += [(start, price) for start, price in slots
					if start + duration > now and start < end]
			day += datetime.timedelta(days=1)
		return forecast

	@staticmethod
	def _to_time(moment, base):
		"""
		Convert a datetime to Time, a datetime on the day after 'base' day is 24h => Time(0).
		"""
		if moment.date() > base:
			return Time(0)
		return Time(moment.hour*10000 + moment.minute*100 + moment.second)

	def get_hours_ranges(self, now=None, attime=None):
		"""
		Return: hours range of the day of 'attime' (one range by slot).
		 Fall back to a single defaultPrice range if the day is not available.
		"""
		day = self.get_time(now, attime).date()
		data = self._get_day_slots(now, day)
		if data is None:
			return HoursRanges([], out_range_cost=self.default_price)
		if day not in self._ranges_cache:
			slots, duration = data
			self._ranges_cache[day] = HoursRanges(
				[[self._to_time(start, day), self._to_time(start + duration, day), price]
					for start, price in slots])
		return self._ranges_cache[day]

	def get_offpeak_slots(self, now=None, attime=None):
		"""
		Single place which defines off-peak periods of the day of 'attime':
		 the cheapest slots for a total of 'offpeakHours' hours, but never a slot
		 whose price is above 'maxOffpeakPrice'.
		Return: set of start datetime of off-peak slots, empty if the day is not available.
		"""
		day = self.get_time(now, attime).date()
		data = self._get_day_slots(now, day)
		if data is None:
			return set()
		if day not in self._offpeak_cache:
			slots, duration = data
			nb_slots = round(self.offpeak_hours * 3600 / duration.total_seconds())
			cheapest = sorted(slots, key=lambda s: (s[1], s[0]))[:nb_slots]
			if self.max_offpeak_price is not None:
				cheapest = [s for s in cheapest if s[1] <= self.max_offpeak_price]
			self._offpeak_cache[day] = {start for start, _ in cheapest}
		return self._offpeak_cache[day]

	def get_off_peak_hours_ranges(self, now=None, attime=None):
		"""
		Return: off-peak ranges: list of [begin, end, mean price],
		 contiguous off-peak slots are merged.
		"""
		day = self.get_time(now, attime).date()
		offpeak = self.get_offpeak_slots(now, attime)
		ranges = []
		last = None
		for rng in self.get_hours_ranges(now, attime).ranges:
			hour, minute, second = rng[0].to_hour_min_sec()
			start = datetime.datetime.combine(day, datetime.time(hour, minute, second))
			if start not in offpeak:
				last = None
			elif last is not None and last[1] == rng[0]:
				last[1] = rng[1]
				last[3].append(rng[2])
			else:
				last = [rng[0], rng[1], rng[2], [rng[2]]]
				ranges.append(last)
		return [[b, e, statistics.mean(prices)] for b, e, _, prices in ranges]

	def get_peak_price(self, now=None, attime=None):
		return max(r[2] for r in self.get_hours_ranges(now, attime).ranges)

	def get_off_peak_price(self, now=None, attime=None):
		return min(r[2] for r in self.get_hours_ranges(now, attime).ranges)

	def in_offpeak_range(self, now=None, attime=None, use_cache=True):
		"""
		Return: True if 'attime' is in one of getOffpeakSlots().
		"""
		del use_cache
		mytime = self.get_time(now, attime)
		data = self._get_day_slots(now, mytime.date())
		if data is None:
			return False
		slots, duration = data
		offpeak = self.get_offpeak_slots(now, mytime)
		for start, _ in slots:
			if start <= mytime < start + duration:
				return start in offpeak
		return False
