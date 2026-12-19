"""
Forecasts from the history recorded by OpenHEMS (see persistence module) : no Internet needed.

For each time of the day (a slot of the day), the forecast is the mean of the values recorded at the
same time during the last days :
 - solar : power produced by solar panels.
 - base  : power consumed by everything which is not a device planned by OpenHEMS.
   base = grid + solar - devices : what the house consumes, minus what OpenHEMS switches.
"""
import datetime


class HistoryProfile:
	"""
	Mean of power by time of the day, built from the recorded samples.
	"""
	GRID = "publicpowergrid"
	SOLAR = "solarpanel"
	DEVICES = ("switch", "feedbackswitch")

	def __init__(self, slot_minutes:int=30, external_base:dict=None):
		"""
		:param dict external_base: mean consumption (W) by slot of the day, from the Linky meter
		  (see ConsoApi.mean_by_slot()). Used only for slots without recorded history, and it
		  contains the devices switched by OpenHEMS, so it can over-estimate a little.
		"""
		self.slot_minutes = slot_minutes
		self._solar = {}
		self._base = {}
		self._external_base = external_base or {}

	def _key(self, when):
		return (when.hour * 60 + when.minute) // self.slot_minutes

	def _measures(self, rows):
		"""
		:param rows: samples recorded at the same time
		:return: list of ("solar"|"base", power) which can be computed from them.
		"""
		grid = sum(s.power for s in rows if s.kind==self.GRID)
		solar = sum(s.power for s in rows if s.kind==self.SOLAR)
		devices = sum(s.power for s in rows if s.kind in self.DEVICES)
		measures = []
		if any(s.kind==self.SOLAR for s in rows):
			measures.append(("solar", solar))
		if any(s.kind==self.GRID for s in rows):
			measures.append(("base", max(0.0, grid + solar - devices)))
		return measures

	def fit(self, repository, now, days:int=7):
		"""
		Learn from the samples of the last `days` days.
		:return: self
		"""
		self._solar = {}
		self._base = {}
		if repository is None:
			return self
		samples = repository.get_samples(start=now - datetime.timedelta(days=days), end=now)
		by_time = {}
		for sample in samples:
			if sample.power is not None:
				by_time.setdefault(sample.timestamp, []).append(sample)
		values = {}
		for when, rows in by_time.items():
			for kind, value in self._measures(rows):
				values.setdefault((kind, self._key(when)), []).append(value)
		for (kind, key), samples in values.items():
			(self._solar if kind=="solar" else self._base)[key] = sum(samples) / len(samples)
		return self

	def solar(self, when):
		"""
		:return: Forecast of solar power (W) at this time, None if unknown
		"""
		return self._solar.get(self._key(when))

	def base(self, when):
		"""
		:return: Forecast of the power (W) consumed by others devices at this time, None if unknown
		"""
		key = self._key(when)
		if key in self._base:
			return self._base[key]
		return self._external_base.get(key)
