"""
Module to manage Sobry contracts (SoFlex offer).
The SoFlex price follows the EPEX Spot (France day-ahead) market:
 price(kWh) = EPEX_spot(kWh) * coefficient + supplement
The EPEX Spot forecasts (day-ahead, published around 13h for the next day)
 are read from the free Energy-Charts API (https://api.energy-charts.info), no key needed.
"""
import datetime
import logging
import requests
from .flexible_contract import FlexibleContract


class EpexSpotApi:
	"""
	Client of the Energy-Charts API to get EPEX Spot day-ahead prices.
	Prices are cached by day: a day already fetched with data is never requested again,
	a day without data (not published yet) is retried at most once per RETRY_DELAY.
	"""
	URL = "https://api.energy-charts.info/price"
	RETRY_DELAY = datetime.timedelta(minutes=30)

	def __init__(self, zone="FR", logger=None):
		self.zone = zone
		self.logger = logger if logger is not None else logging.getLogger(__name__)
		self._days = {}      # date => list of (datetime start, price in EUR/kWh)
		self._lastTry = {}   # date => datetime of last failing/empty call

	def _call(self, day):
		"""
		Call the API for one day.
		:return list: [(datetime, EUR/kWh), ...] sorted by time, empty on error.
		"""
		params = {
			"bzn": self.zone,
			"start": day.isoformat(),
			"end": (day + datetime.timedelta(days=1)).isoformat(),
		}
		try:
			response = requests.get(self.URL, params=params, timeout=10)
			if response.status_code != 200:
				self.logger.error("Error get(%s) : %d", self.URL, response.status_code)
				return []
			data = response.json()
			times = data.get("unix_seconds") or []
			prices = data.get("price") or []
			unit = data.get("unit", "EUR / MWh")
		except (requests.RequestException, ValueError) as e:
			self.logger.error("Error call EPEX Spot API %s : %s", self.URL, e)
			return []
		divisor = 1000.0 if "MWh" in unit else 1.0  # Convert to EUR/kWh
		slots = []
		for ts, price in zip(times, prices):
			if price is None:
				continue
			start = datetime.datetime.fromtimestamp(ts)
			if start.date() == day:
				slots.append((start, price / divisor))
		slots.sort(key=lambda s: s[0])
		return slots

	def getDay(self, day, now=None):
		"""
		:param date day: day to get
		:return list: [(datetime start, EUR/kWh), ...], empty if not available.
		"""
		if now is None:
			now = datetime.datetime.now()
		slots = self._days.get(day)
		if slots:
			return slots
		last = self._lastTry.get(day)
		if last is not None and now - last < self.RETRY_DELAY:
			return []
		self.logger.debug("Call EPEX Spot API for %s", day)
		slots = self._call(day)
		if slots:
			self._days[day] = slots
			self._lastTry.pop(day, None)
			# Free old days
			for old in [d for d in self._days if d < day - datetime.timedelta(days=2)]:
				del self._days[old]
		else:
			self._lastTry[day] = now
		return slots

	def getPrice(self, attime, now=None):
		"""
		:return float: EPEX Spot price in EUR/kWh at 'attime' (taxes excluded), None if unknown
		"""
		slots = self.getDay(attime.date(), now)
		price = None
		for start, val in slots:
			if start <= attime:
				price = val
			else:
				break
		return price


class SobryContract(FlexibleContract):
	"""
	Sobry SoFlex contract: price indexed on the EPEX Spot market.
	Off-peak periods are managed by FlexibleContract.
	:param float coefficient: multiplier applied on EPEX Spot price in EUR/kWh
	:param float supplement: fixed price in EUR/kWh added (Sobry margin, TURPE, taxes...)
	:param str zone: bidding zone of the EPEX Spot market
	:param api: EPEX Spot prices provider (default: EpexSpotApi(zone))
	"""
	def __init__(self, *, coefficient=1.0, supplement=0.0, zone="FR", api=None, **kwargs):
		super().__init__(**kwargs)
		self.coefficient = coefficient
		self.supplement = supplement
		self.api = api if api is not None else EpexSpotApi(zone, self.logger)

	def __str__(self):
		return (f"SobryContract(coefficient={self.coefficient}, supplement={self.supplement}, "
			f"defaultPrice={self.defaultPrice}, sellPrice={self.sellPrice}, "
			f"offpeakHours={self.offpeakHours}, maxOffpeakPrice={self.maxOffpeakPrice})")

	@staticmethod
	def fromdict(dictConf, configuration):
		"""
		Parse a configuration dict to create a SobryContract
		"""
		keys = (dictConf, configuration, "sobry")
		return SobryContract(
			coefficient=FlexibleContract.get("coefficient", keys, "float"),
			supplement=FlexibleContract.get("supplement", keys, "float"),
			zone=FlexibleContract.get("zone", keys, "str"),
			**FlexibleContract.extractFlexibleFromDict(dictConf, configuration, "sobry")
		)

	def _toPrice(self, spot):
		return spot * self.coefficient + self.supplement

	def getSlots(self, day, now=None):
		"""
		Return: EPEX Spot slots of the day, with price of the contract (EUR/kWh).
		"""
		return [(start, self._toPrice(spot)) for start, spot in self.api.getDay(day, now)]
