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

	def __init__(self, slotMinutes:int=30):
		self.slotMinutes = slotMinutes
		self._solar = {}
		self._base = {}

	def _key(self, when):
		return (when.hour * 60 + when.minute) // self.slotMinutes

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
		byTime = {}
		for sample in samples:
			if sample.power is not None:
				byTime.setdefault(sample.timestamp, []).append(sample)
		sums = {}
		for when, rows in byTime.items():
			grid = sum(s.power for s in rows if s.kind==self.GRID)
			solar = sum(s.power for s in rows if s.kind==self.SOLAR)
			devices = sum(s.power for s in rows if s.kind in self.DEVICES)
			key = self._key(when)
			if any(s.kind==self.SOLAR for s in rows):
				total, count = sums.setdefault(("solar", key), [0.0, 0])
				sums[("solar", key)] = [total + solar, count + 1]
			if any(s.kind==self.GRID for s in rows):
				total, count = sums.setdefault(("base", key), [0.0, 0])
				sums[("base", key)] = [total + max(0.0, grid + solar - devices), count + 1]
		for (kind, key), (total, count) in sums.items():
			(self._solar if kind=="solar" else self._base)[key] = total / count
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
		return self._base.get(self._key(when))
