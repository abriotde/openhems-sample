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

	def __init__(self, *, defaultPrice=0.2, sellPrice=0.0, offpeakHours=8, maxOffpeakPrice=None):
		super().__init__(None, defaultPrice=defaultPrice, outRangePrice=defaultPrice,
		                 sellPrice=sellPrice)
		self.defaultPrice = defaultPrice
		self.offpeakHours = offpeakHours
		self.maxOffpeakPrice = maxOffpeakPrice
		self._slotsCache = {}    # day => ([(start datetime, price)...], slot duration)
		self._offpeakCache = {}  # day => set of start datetime of off-peak slots
		self._rangesCache = {}   # day => HoursRanges

	def __str__(self):
		return (f"{type(self).__name__}(defaultPrice={self.defaultPrice}, "
			f"sellPrice={self.sellPrice}, offpeakHours={self.offpeakHours}, "
			f"maxOffpeakPrice={self.maxOffpeakPrice})")

	@staticmethod
	def extractFlexibleFromDict(dictConf, configuration, classname):
		"""
		Parse a configuration dict to get the FlexibleContract constructor parameters.
		:return dict: keyword arguments of FlexibleContract.__init__()
		"""
		keys = (dictConf, configuration, classname)
		return {
			"defaultPrice": GenericContract.get("defaultPrice", keys, "float"),
			"sellPrice": GenericContract.get("sellPrice", keys, "float"),
			"offpeakHours": GenericContract.get("offpeakHours", keys, "float"),
			"maxOffpeakPrice": GenericContract.get("maxOffpeakPrice", keys, "float"),
		}

	def getSlots(self, day, now=None):
		"""
		To be implemented by subclasses.
		:param date day: day to get
		:param datetime now: current time
		:return list: [(datetime start, price in EUR/kWh), ...] sorted by time,
		 slots are regular and cover the day from 00h00. Empty if not available.
		"""
		raise NotImplementedError(f"{type(self).__name__}.getSlots() must be implemented")

	def _getDaySlots(self, now, day):
		"""
		Return: ([(start datetime, price)...], slot duration) of a day,
		 or None if the day is not fully available.
		"""
		data = self._slotsCache.get(day)
		if data is not None:
			return data
		slots = self.getSlots(day, now)
		if len(slots) < 2:
			return None
		duration = min(b[0] - a[0] for a, b in zip(slots, slots[1:]))
		# A day is 24h (23h or 25h when changing hour)
		covered = len(slots) * duration
		if (slots[0][0].hour, slots[0][0].minute) != (0, 0) \
				or covered < datetime.timedelta(hours=23):
			return None
		data = (slots, duration)
		for old in [d for d in self._slotsCache if d < day - datetime.timedelta(days=self.KEEP_DAYS)]:
			for cache in (self._slotsCache, self._offpeakCache, self._rangesCache):
				cache.pop(old, None)
		self._slotsCache[day] = data
		return data

	def getPrice(self, now=None, attime=None):
		"""
		Return: the kWh price at 'attime' (default now),
		 or defaultPrice if the prices are not available.
		"""
		if now is None:
			now = datetime.datetime.now()
		mytime = self.getTime(now, attime)
		data = self._getDaySlots(now, mytime.date())
		if data is None:
			return self.defaultPrice
		slots, duration = data
		for start, price in slots:
			if start <= mytime < start + duration:
				return price
		return self.defaultPrice

	def getKnownUntil(self, now=None):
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
			data = self._getDaySlots(now, day)
			if data is None:
				break
			slots, duration = data
			known = slots[-1][0] + duration
			day += datetime.timedelta(days=1)
		return known

	def getForecast(self, now=None, hours=48):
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
			data = self._getDaySlots(now, day)
			if data is not None:
				slots, duration = data
				forecast += [(start, price) for start, price in slots
					if start + duration > now and start < end]
			day += datetime.timedelta(days=1)
		return forecast

	@staticmethod
	def _toTime(moment, base):
		"""
		Convert a datetime to Time, a datetime on the day after 'base' day is 24h => Time(0).
		"""
		if moment.date() > base:
			return Time(0)
		return Time(moment.hour*10000 + moment.minute*100 + moment.second)

	def getHoursRanges(self, now=None, attime=None):
		"""
		Return: hours range of the day of 'attime' (one range by slot).
		 Fall back to a single defaultPrice range if the day is not available.
		"""
		day = self.getTime(now, attime).date()
		data = self._getDaySlots(now, day)
		if data is None:
			return HoursRanges([], outRangeCost=self.defaultPrice)
		if day not in self._rangesCache:
			slots, duration = data
			self._rangesCache[day] = HoursRanges(
				[[self._toTime(start, day), self._toTime(start + duration, day), price]
					for start, price in slots])
		return self._rangesCache[day]

	def getOffpeakSlots(self, now=None, attime=None):
		"""
		Single place which defines off-peak periods of the day of 'attime':
		 the cheapest slots for a total of 'offpeakHours' hours, but never a slot
		 whose price is above 'maxOffpeakPrice'.
		Return: set of start datetime of off-peak slots, empty if the day is not available.
		"""
		day = self.getTime(now, attime).date()
		data = self._getDaySlots(now, day)
		if data is None:
			return set()
		if day not in self._offpeakCache:
			slots, duration = data
			nbSlots = round(self.offpeakHours * 3600 / duration.total_seconds())
			cheapest = sorted(slots, key=lambda s: (s[1], s[0]))[:nbSlots]
			if self.maxOffpeakPrice is not None:
				cheapest = [s for s in cheapest if s[1] <= self.maxOffpeakPrice]
			self._offpeakCache[day] = {start for start, _ in cheapest}
		return self._offpeakCache[day]

	def getOffPeakHoursRanges(self, now=None, attime=None):
		"""
		Return: off-peak ranges: list of [begin, end, mean price],
		 contiguous off-peak slots are merged.
		"""
		day = self.getTime(now, attime).date()
		offpeak = self.getOffpeakSlots(now, attime)
		ranges = []
		last = None
		for rng in self.getHoursRanges(now, attime).ranges:
			hour, minute, second = rng[0].toHourMinSec()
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

	def getPeakPrice(self, now=None, attime=None):
		return max(r[2] for r in self.getHoursRanges(now, attime).ranges)

	def getOffPeakPrice(self, now=None, attime=None):
		return min(r[2] for r in self.getHoursRanges(now, attime).ranges)

	def inOffpeakRange(self, now=None, attime=None, useCache=True):
		"""
		Return: True if 'attime' is in one of getOffpeakSlots().
		"""
		del useCache
		mytime = self.getTime(now, attime)
		data = self._getDaySlots(now, mytime.date())
		if data is None:
			return False
		slots, duration = data
		offpeak = self.getOffpeakSlots(now, mytime)
		for start, _ in slots:
			if start <= mytime < start + duration:
				return start in offpeak
		return False
