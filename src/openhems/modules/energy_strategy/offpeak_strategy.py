"""
This is in case we just base on "off-peak" range hours to control output.
Classic use-case is some grid contract (Like Tempo on EDF).
The strategy is to switch on electric devices only on "off-peak" hours
"""
# DONE: Implemented - Call - Conf - TestAuto - RunOk - InProd : 6/6

import logging
from datetime import datetime, timedelta
from openhems.modules.network.network import Network
from openhems.modules.util import ConfigurationException, DATETIME_PRINT_FORMAT
from .energy_strategy import EnergyStrategy

TIMEDELTA_0 = timedelta(0)

# pylint: disable=broad-exception-raised
class OffPeakStrategy(EnergyStrategy):
	"""
	This is in case we just base on "off-peak" range hours to control output.
	 Classic use-case is some grid contract (Like Tempo on EDF).
	The strategy is to switch on electric devices only on "off-peak" hours
	 with check to not exceed authorized max consumption
	"""

	def __init__(self, mylogger, network: Network, strategyId:str):
		super().__init__(strategyId, network, mylogger)
		self.inOffpeakRange = False
		self._rangeChangeDone = False
		# set a rangeEnd tobe sure, first loop will check inOffpeakRange
		self.rangeEnd = datetime(2024, 5, 28) # First commit date ;)
		self.hoursRanges = self.network.getHoursRanges()
		self.logger.info("OffPeakStrategy(%s) on %s", str(self.hoursRanges), str(self.getNodes()))
		if not self.hoursRanges:
			msg = ("OffPeak-strategy is useless without offpeak hours. "
				"In Server configuration, add a node 'PublicPowerGrid' "
				"with a contract using offpeak time-slots.")
			self.logger.critical(msg)
			raise ConfigurationException(msg)
		self.nextRanges = [] # List of tuples (inoffpeakTime, rangeEndDatetime)
		# witch represent next offpeak periods

	def checkRange(self, nowDatetime: datetime=None) -> int:
		"""
		Check if nowDatetime (Default now) is in off-peak range (offpeakHoursRange)
		 and set end time of this range
		"""
		if nowDatetime is None:
			nowDatetime = datetime.now()
		inoffpeakPrev = self.inOffpeakRange
		useCache = False
		# use cache
		for (inoffpeak, rangeEnd, _) in self.nextRanges:
			if rangeEnd>nowDatetime:
				self.inOffpeakRange = inoffpeak
				self.rangeEnd = rangeEnd
				useCache = True
				break
		if not useCache:
			myrange = self.hoursRanges.checkRange(nowDatetime)
			self.nextRanges.append(myrange)
			self.inOffpeakRange, self.rangeEnd, _ = myrange
		if inoffpeakPrev!=self.inOffpeakRange:
			self._rangeChangeDone = False
			self.hoursRanges = self.network.getHoursRanges() # check if has changed
			if useCache:
				# Remove old ranges from self.nextRanges
				self.nextRanges = list(filter(lambda r: nowDatetime>r[1], self.nextRanges))

	def updateNetwork(self, cycleDuration:int, now=None) -> int:
		"""
		Decide what to do during the cycle:
		 IF off-peak : switch on all
		 ELSE : Switch off all AND Sleep until off-peak
		"""
		if now is None:
			now = datetime.now()
		if now>self.rangeEnd:
			self.checkRange(now)
		time2Wait = 0
		if self.inOffpeakRange:
			# We are in off-peak range hours : switch on all
			self.switchOnMax()
		else: # Sleep untill end.
			if not self._rangeChangeDone:
				self.logger.debug("OffpeakStrategy : not offpeak (%s), switchOffAll()",
					now.strftime(DATETIME_PRINT_FORMAT))
				if self.switchOffAll():
					self._rangeChangeDone = True
					time2Wait = self.hoursRanges.getTime2NextRange(now)
				else:
					self.logger.warning("Fail to switch off all. We will try again on next loop.")
			# TODO : check time2Wait with check4MissingOffeakTime
			# Even on peak hours, start devices with no other solutions to respect timeout
			self.check4MissingOffeakTime(now)
		return time2Wait

	def getMissingTime(self, schedule, now):
		"""
		Evaluate if a schedule can't be honor during offpeak periods only (regarding timeout)
		Return: Time in seconds to switch on during peak periods.
		"""
		self.logger.debug("OffpeakStrategy.getMissingTime(%s)", schedule)
		missingTime = TIMEDELTA_0
		if schedule.is_scheduled() and schedule.timeout is not None:
			i = 0
			previousRangeEnd = now
			times = (timedelta(), timedelta(), previousRangeEnd) # Tuple of time in seconds during offpeak
			(offpeakTime, peakTime, previousRangeEnd) = times
			while previousRangeEnd is not None and schedule.timeout>previousRangeEnd:
				# self.logger.debug("OffpeakStrategy.getMissingTime() : previousRangeEnd=%s", previousRangeEnd)
				if i>=len(self.nextRanges):
					myrange = self.hoursRanges.checkRange(previousRangeEnd + timedelta(seconds=1))
					self.logger.debug("Range : %s", myrange)
					self.nextRanges.append(myrange)
				else:
					myrange = self.nextRanges[i]
				i += 1
				if schedule.timeout>previousRangeEnd:
					inoffpeak, rangeEnd, _ = myrange
					if schedule.timeout>rangeEnd:
						additionalTime = rangeEnd - previousRangeEnd
					else:
						additionalTime = schedule.timeout - previousRangeEnd
					if inoffpeak:
						offpeakTime += additionalTime
					else:
						peakTime += additionalTime
					previousRangeEnd = rangeEnd
			missingTime = timedelta(seconds=schedule.duration) - offpeakTime
			# Marge of 10% for duration for safety,
			# for case of electricity overload and need to stop devices.
			# TODO: set this margin in configuration
			if missingTime>peakTime:
				self.logger.warning("Missing %d minutes to respect timeout.",
					                    round((missingTime-peakTime).seconds/60))
		self.logger.debug("OffpeakStrategy.getMissingTime(%s) = %s", schedule, missingTime)
		return missingTime

	def check4MissingOffeakTime(self, now):
		"""
		Switch on nodes wich must be switch on during peak-periods
		due to missing time during offpeak period to respect timeout
		"""
		# TODO : A better solution should be to not iterate over all nodes and ask get_strategy_cache()
		# Maybe a way to remove OffPeakStrategy cache directly... a callback?
		for elem in self.getNodes():
			schedule = elem.getSchedule()
			onPeriods = schedule.get_strategy_cache(self.strategyId)
			if onPeriods is None:
				onPeriods = self.getOnPeriods(now, schedule)
				schedule.set_strategy_cache(self.strategyId, onPeriods)
				if self.logger.isEnabledFor(logging.INFO):
					for onPeriod in onPeriods:
						self.logger.info("Will have to switch on %s from %s to %s to respect %s", elem.id,
						                 onPeriod[0].strftime(DATETIME_PRINT_FORMAT),
						                 onPeriod[1].strftime(DATETIME_PRINT_FORMAT), schedule)
			for onPeriod in onPeriods:
				start, end = onPeriod
				if now>start:
					if end>now:
						if self.switchSchedulable(elem, True):
							self.logger.info(
							    "Switch on '%s' due to missing time on offpeak periods to respect constraints.",
							    elem.id)
					else:
						self.request(elem, False, "End of the period planned in peak hours")
						# TODO : remove past periods : useless anymore
						schedule.set_strategy_cache(self.strategyId, onPeriods)

	def getPlannedPeriods(self, now):
		"""
		Scheduled devices run during the next off-peak ranges (until their duration is done
		 or their timeout is reached), plus the peak periods chosen to respect the timeout.
		"""
		periods = []
		for node in self.getNodes():
			schedule = node.getSchedule()
			if schedule is None or not node.isScheduled():
				continue
			limit = schedule.timeout if isinstance(schedule.timeout, datetime) \
				else now + timedelta(hours=24)
			remaining = timedelta(seconds=schedule.duration)
			cursor = now
			for _ in range(100): # Safety : never loop forever
				if remaining<=TIMEDELTA_0 or cursor>=limit:
					break
				inoffpeak, rangeEnd, _ = self.hoursRanges.checkRange(cursor)
				if inoffpeak:
					use = min(min(rangeEnd, limit) - cursor, remaining)
					periods.append((node.id, cursor, cursor + use))
					remaining -= use
				if rangeEnd<=cursor:
					break
				cursor = rangeEnd + timedelta(seconds=1)
			for start, end in schedule.get_strategy_cache(self.strategyId) or []:
				if end>now:
					periods.append((node.id, max(start, now), end))
		return periods

	def getPeakPeriods(self, now, schedule):
		"""
		Check a schedule wich must be switch on during peak-time
		due to missing time during offpeak period to respect timeout
		return: List of peak periods before scheduled timeout.
		"""
		self.logger.debug("OffpeakStrategy.getPeakPeriod(%s)", schedule)
		# Determine when there is peakperiods and theire cost
		peakPeriods = []
		i = 0
		previousRangeEnd = now
		ok = True
		while len(self.nextRanges)>i and ok:
			inoffpeak, rangeEnd, cost = self.nextRanges[i]
			if rangeEnd>schedule.timeout:
				ok = False
				rangeEnd = schedule.timeout
			if not inoffpeak:
				availableTime = rangeEnd - previousRangeEnd
				# attime = rangeEnd - (availableTime/2)
				# self.logger.debug("OffpeakStrategy.getPeakPeriod().getPrice(%s) = %f", attime, cost)
				peakPeriods.append([previousRangeEnd, availableTime, rangeEnd, cost])
			previousRangeEnd = rangeEnd
			i += 1
		self.logger.debug("OffpeakStrategy.getPeakPeriod(%s) = %s",
		                  schedule, peakPeriods)
		return peakPeriods

	def getOnPeriods(self, now, schedule):
		"""
		Check a schedule wich must be switch on during peak-time
		due to missing time during offpeak period to respect timeout
		return: List of periods to switch on device during peaktime.
		"""
		missingTime = self.getMissingTime(schedule, now)
		if missingTime<=TIMEDELTA_0:
			return []
		peakPeriods = self.getPeakPeriods(now, schedule)

		# Choice when to start/stop: So choice the best periods
		onPeriods = []
		peakPeriods.sort(key=lambda x:x[3]) # Sort by cost
		i = 0
		while missingTime>TIMEDELTA_0 and i<len(peakPeriods):
			self.logger.debug("Len(peakperiods)=%s, %s", len(peakPeriods), peakPeriods[i])
			start, duration, end, _ = peakPeriods[i]
			if duration>missingTime:
				end = start + missingTime
				missingTime = TIMEDELTA_0
			else:
				missingTime -= duration
			onPeriods.append([start, end]) # Sort by start time
			i += 1
		onPeriods.sort(key=lambda x:x[0])
		if missingTime>TIMEDELTA_0:
			end = onPeriods[len(onPeriods)-1][1]
			end = end + missingTime
			onPeriods[len(onPeriods)-1][1] = end
			self.logger.warning("Pushing back last end (until %s) due to missing time (%d minutes).",
			                    end, round(missingTime.seconds/60))
		self.logger.debug("OffpeakStrategy.getOnPeriod(%s) = %s", schedule, onPeriods)
		return onPeriods

	def updateTimes(self, schedule, myrange, times:tuple):
		"""
		While searching if there is missing time (check getMissingTime() to know more about it)
		 on a schedule, on a range (offpeak or not) update usefull times used
		 to determined if there is misssing times:
		 - offpeakTime : how long in seconds there is on offpeak time before scheduled timeout
		 - peakTime : how long in seconds ther is on peak time before ischeduled timeout
		 - datetime of range end
		"""
		(offpeakTime, peakTime, previousRangeEnd) = times
		if schedule.timeout>previousRangeEnd:
			inoffpeak, rangeEnd = myrange
			if schedule.timeout>rangeEnd:
				additionalTime = rangeEnd - previousRangeEnd
			else:
				additionalTime = schedule.timeout - previousRangeEnd
			if inoffpeak:
				offpeakTime += additionalTime
			else:
				peakTime += additionalTime
			previousRangeEnd = rangeEnd
			return (offpeakTime, peakTime, previousRangeEnd)
		return (offpeakTime, peakTime, None)
