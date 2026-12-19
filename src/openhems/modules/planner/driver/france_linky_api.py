"""
Client of "Conso API" (https://conso.boris.sh), a free gateway to the Enedis data of a Linky meter.
It is for users who have no instantaneous power from the Linky (TIC).

Conso API gives the load curve (mean power of each 30 minutes) of the previous days, never the
present: data of a day are available the day after, around 8h. So OpenHEMS uses it to learn the
usual consumption of the house, to plan (see HistoryProfile), not to react in real time.

The owner of the service asks to avoid any useless call (IP can be blocked) :
 - a day with data is never requested again,
 - one request at most each RETRY_DELAY, and only once the time of the day chosen for this
   installation (between 6h and 10h, always the same, but different for each PRM) is reached,
 - a refused request (invalid token...) is retried only after ERROR_DELAY.
"""
import datetime
import hashlib
import logging
import requests

# To enable the collect of the data by Enedis (else Enedis answers "no_data_found")
URL_CREATE_TOKEN = "https://conso.boris.sh/"
URL_ENEDIS_CONSENT = "https://mon-compte-particulier.enedis.fr/enregistrement-collecte-donnees"


class FranceLinkyApi:
	"""
	Load curve of a Linky meter, from Conso API.
	Data are kept in memory by day : a day with data is never requested again.
	"""
	VERSIONS = ("2.0",) # Enedis "Mesure synchrone v2"
	URL = "https://conso.boris.sh/api/courbe_de_charge_consommation"
	USER_AGENT = "OpenHEMS (openhomesystem.com)"
	INTERVAL = 30 # Minutes between 2 points of the load curve
	MAX_DAYS = 7 # Maximum of days in one request (limit of Enedis)
	RETRY_DELAY = datetime.timedelta(hours=6)
	ERROR_DELAY = datetime.timedelta(hours=24)

	def __init__(self, token, prm, *, days:int=7, logger=None):
		self.token = str(token or "").strip()
		self.prm = str(prm or "").strip()
		self.days = max(1, min(int(days), self.MAX_DAYS))
		self.logger = logger if logger is not None else logging.getLogger(__name__)
		self._data = {}   # date => [(datetime start of interval, mean power in W), ...]
		self._last_try = None
		self._retry_delay = self.RETRY_DELAY

	@classmethod
	def is_supported_version(cls, version) -> bool:
		"""
		:return bool: True if version (2, 2.0, "2.0"...) is supported. None means the last one.
		"""
		if version in (None, ""):
			return True
		try:
			return f"{float(version):.1f}" in cls.VERSIONS
		except (TypeError, ValueError):
			return False

	@staticmethod
	def is_valid_prm(prm) -> bool:
		"""
		:return bool: True if prm is a delivery point identifier (14 digits)
		"""
		prm = str(prm or "").strip()
		return len(prm)==14 and prm.isdigit()

	def is_configured(self) -> bool:
		"""
		:return bool: True if there is a token and a valid PRM
		"""
		return bool(self.token) and self.is_valid_prm(self.prm)

	def get_start_time(self) -> datetime.time:
		"""
		Time of the day from which data are requested.
		Between 6h and 10h, but not the same for everybody (the service asks to not
		 send all the requests at 9:00:00) : computed from the PRM, so it never changes.
		"""
		minutes = int(hashlib.sha256(self.prm.encode()).hexdigest()[:8], 16) % (4 * 60)
		return datetime.time(6 + minutes // 60, minutes % 60, minutes * 7 % 60)

	@staticmethod
	def _parse_date(text) -> datetime.datetime:
		"""
		:param str text: "2026-12-18 00:30:00" or ISO 8601 (with or without time zone)
		:return datetime: local time, without timezone
		"""
		moment = datetime.datetime.fromisoformat(str(text).strip())
		if moment.tzinfo is not None:
			moment = moment.astimezone().replace(tzinfo=None)
		return moment

	@classmethod
	def parse(cls, data) -> list:
		"""
		Convert the answer of the API (Enedis "Mesure synchrone v2") to power values.
		The answer is { ..., "grandeur": [ {"grandeurMetier": "CONS", "points": [{"v", "d"}]} ]}.
		'd' is the end of the interval, like in the previous version of the API.
		:return list: [(datetime start of the interval, power in W), ...] sorted by time
		"""
		series = data.get("grandeur") if isinstance(data, dict) else None
		if not isinstance(series, list):
			raise ValueError("no 'grandeur' in the answer")
		points = []
		for serie in series:
			if not isinstance(serie, dict):
				continue
			if serie.get("grandeurMetier", "CONS") not in ("CONS", None):
				continue # Production...
			for point in serie.get("points") or []:
				try:
					end = cls._parse_date(point["d"])
					power = float(point["v"])
				except (KeyError, TypeError, ValueError):
					continue # A hole in the measures
				points.append((end - datetime.timedelta(minutes=cls.INTERVAL), power))
		points.sort(key=lambda p: p[0])
		return points

	def _call(self, start, end) -> list:
		"""
		Request the load curve.
		:param date start: first day
		:param date end: last day, not included
		:return list: points, see parse()
		:raise requests.RequestException, ValueError: the request failed
		"""
		response = requests.get(self.URL, timeout=15, headers={
				"Authorization": "Bearer "+self.token,
				"User-Agent": self.USER_AGENT,
				"Accept": "application/json",
			}, params={
				"pointId": self.prm,
				"dateDebut": start.isoformat(),
				"dateFin": end.isoformat(),
			})
		if response.status_code!=200:
			raise FranceLinkyApiError(response.status_code, response.text)
		return self.parse(response.json())

	def get_missing_days(self, today) -> list:
		"""
		:return list: days (before today) of the period without any data
		"""
		days = [today - datetime.timedelta(days=i) for i in range(self.days, 0, -1)]
		return [day for day in days if not self._data.get(day)]

	def _is_due(self, now) -> bool:
		"""
		:return bool: True if a request is allowed now (configured, time of the day reached,
		 and not too soon after the previous one)
		"""
		if not self.is_configured() or now.time() < self.get_start_time():
			return False
		return self._last_try is None or now - self._last_try >= self._retry_delay

	def refresh(self, now=None) -> bool:
		"""
		Request the missing days if it is time to do it. Never raise.
		:return bool: True if new data were received
		"""
		if now is None:
			now = datetime.datetime.now()
		missing = self.get_missing_days(now.date())
		if not missing or not self._is_due(now):
			return False
		self._last_try = now
		self._retry_delay = self.RETRY_DELAY
		today = now.date()
		self.logger.debug("Call Conso API from %s to %s", missing[0], today)
		try:
			points = self._call(missing[0], today)
		except FranceLinkyApiError as e:
			self._log_error(e)
			return False
		except (requests.RequestException, ValueError) as e:
			self.logger.error("Error call Conso API : %s", e)
			return False
		points = [p for p in points if p[0].date()<today] # Never a partial day
		fresh = {}
		for start, power in points:
			fresh.setdefault(start.date(), []).append((start, power))
		self._data.update(fresh) # Replace a day, never add twice the same points
		for old in [d for d in self._data if d < today - datetime.timedelta(days=self.days)]:
			del self._data[old]
		received = bool(points)
		if not received:
			self.logger.info("Conso API gave no data yet, try again in a few hours.")
		return received

	def _log_error(self, error):
		"""
		Say why the call failed, and avoid to try again before a long delay if it is pointless.
		"""
		status = error.status
		if status in (400, 401, 404):
			self._retry_delay = self.ERROR_DELAY
		if status==401:
			self.logger.error("Conso API refused the token, or it is not for this PRM. "
				"Create a token on %s", URL_CREATE_TOKEN)
		elif status==404 and "no_data_found" in error.body:
			self.logger.error("Enedis has no data for this PRM. Enable 'Enregistrement de la "
				"consommation horaire' and 'Collecte de ma consommation horaire' on %s",
				URL_ENEDIS_CONSENT)
		else:
			self.logger.error("Error Conso API : %d", status)

	def mean_by_slot(self, slot_minutes:int) -> dict:
		"""
		Usual consumption, from the known days.
		:param int slot_minutes: size of a time slot of the day
		:return dict: slot number of the day (minutes since midnight // slot_minutes) => mean W
		"""
		step = max(1, min(int(slot_minutes), self.INTERVAL))
		values = {}
		for points in self._data.values():
			for start, power in points:
				for offset in range(0, self.INTERVAL, step):
					moment = start + datetime.timedelta(minutes=offset)
					key = (moment.hour * 60 + moment.minute) // slot_minutes
					values.setdefault(key, []).append(power)
		return {key: sum(v) / len(v) for key, v in values.items()}


class FranceLinkyApiError(Exception):
	"""
	Conso API answered with an error.
	"""
	def __init__(self, status:int, body:str=""):
		super().__init__(f"Conso API error {status}")
		self.status = status
		self.body = str(body or "")[:500]
