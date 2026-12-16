"""
This is in case we just base on "off-peak" range hours to control output.
Classic use-case is some grid contract (Like Tempo on EDF).
The strategy is to switch on electric devices only on "off-peak" hours
"""
# DONE: Implemented - Call - Conf - TestAuto - RunOk - InProd : 6/6

import logging
from datetime import datetime, timedelta
from openhems.modules.network.network import Network
from openhems.modules.network.schedule import ScheduleMode
from openhems.modules.util import ConfigurationException, DATETIME_PRINT_FORMAT
from .energy_strategy import EnergyStrategy

TIMEDELTA_0 = timedelta(0)

class OffPeakStrategy(EnergyStrategy):
	"""
	This is in case we just base on "off-peak" range hours to control output.
	 Classic use-case is some grid contract (Like Tempo on EDF).
	The strategy is to switch on electric devices only on "off-peak" hours
	 with check to not exceed authorized max consumption
	"""
	# For 'cheapest', the cheapest periods are the off-peak ones.
	PROGRAM_MODES = EnergyStrategy.PROGRAM_MODES + (ScheduleMode.CHEAPEST,)

	def __init__(self, mylogger, network: Network, strategy_id:str):
		super().__init__(strategy_id, network, mylogger)
		self.in_offpeak_range = False
		self._range_change_done = False
		# set a rangeEnd tobe sure, first loop will check inOffpeakRange
		self.range_end = datetime(2024, 5, 28) # First commit date ;)
		self.hours_ranges = self.network.get_hours_ranges()
		self.logger.info("OffPeakStrategy(%s) on %s", str(self.hours_ranges), str(self.get_nodes()))
		if not self.hours_ranges:
			msg = ("OffPeak-strategy is useless without offpeak hours. "
				"In Server configuration, add a node 'PublicPowerGrid' "
				"with a contract using offpeak time-slots.")
			self.logger.critical(msg)
			raise ConfigurationException(msg)
		self.next_ranges = [] # List of tuples (inoffpeakTime, rangeEndDatetime)
		# witch represent next offpeak periods

	def check_range(self, now_datetime: datetime=None) -> int:
		"""
		Check if nowDatetime (Default now) is in off-peak range (offpeakHoursRange)
		 and set end time of this range
		"""
		if now_datetime is None:
			now_datetime = datetime.now()
		inoffpeak_prev = self.in_offpeak_range
		use_cache = False
		# use cache
		for (inoffpeak, range_end, _) in self.next_ranges:
			if range_end>now_datetime:
				self.in_offpeak_range = inoffpeak
				self.range_end = range_end
				use_cache = True
				break
		if not use_cache:
			myrange = self.hours_ranges.check_range(now_datetime)
			self.next_ranges.append(myrange)
			self.in_offpeak_range, self.range_end, _ = myrange
		if inoffpeak_prev!=self.in_offpeak_range:
			self._range_change_done = False
			self.hours_ranges = self.network.get_hours_ranges() # check if has changed
			if use_cache:
				# Remove old ranges from self.nextRanges
				self.next_ranges = list(filter(lambda r: now_datetime>r[1], self.next_ranges))

	def update_network(self, cycle_duration:int, now=None) -> int:
		"""
		Decide what to do during the cycle:
		 IF off-peak : switch on all
		 ELSE : Switch off all AND Sleep until off-peak
		"""
		if now is None:
			now = datetime.now()
		if now>self.range_end:
			self.check_range(now)
		time2_wait = 0
		if self.in_offpeak_range:
			# We are in off-peak range hours : switch on all
			self.switch_on_max()
		else: # Sleep untill end.
			if not self._range_change_done:
				self.logger.debug("OffpeakStrategy : not offpeak (%s), switchOffAll()",
					now.strftime(DATETIME_PRINT_FORMAT))
				if self.switch_off_all():
					self._range_change_done = True
					time2_wait = self.hours_ranges.get_time2_next_range(now)
				else:
					self.logger.warning("Fail to switch off all. We will try again on next loop.")
			# TODO : check time2Wait with check4MissingOffeakTime
			# Even on peak hours, start devices with no other solutions to respect timeout
			self.check4_missing_offeak_time(now)
		return time2_wait

	def get_missing_time(self, schedule, now):
		"""
		Evaluate if a schedule can't be honor during offpeak periods only (regarding timeout)
		Return: Time in seconds to switch on during peak periods.
		"""
		self.logger.debug("OffpeakStrategy.getMissingTime(%s)", schedule)
		missing_time = TIMEDELTA_0
		if schedule.is_scheduled() and schedule.timeout is not None:
			i = 0
			previous_range_end = now
			times = (timedelta(), timedelta(), previous_range_end) # Tuple of time in seconds during offpeak
			(offpeak_time, peak_time, previous_range_end) = times
			while previous_range_end is not None and schedule.timeout>previous_range_end:
				# self.logger.debug("OffpeakStrategy.getMissingTime() : previousRangeEnd=%s", previousRangeEnd)
				if i>=len(self.next_ranges):
					myrange = self.hours_ranges.check_range(previous_range_end + timedelta(seconds=1))
					self.logger.debug("Range : %s", myrange)
					self.next_ranges.append(myrange)
				else:
					myrange = self.next_ranges[i]
				i += 1
				if schedule.timeout>previous_range_end:
					inoffpeak, range_end, _ = myrange
					if schedule.timeout>range_end:
						additional_time = range_end - previous_range_end
					else:
						additional_time = schedule.timeout - previous_range_end
					if inoffpeak:
						offpeak_time += additional_time
					else:
						peak_time += additional_time
					previous_range_end = range_end
			missing_time = timedelta(seconds=schedule.duration) - offpeak_time
			# Marge of 10% for duration for safety,
			# for case of electricity overload and need to stop devices.
			# TODO: set this margin in configuration
			if missing_time>peak_time:
				self.logger.warning("Missing %d minutes to respect timeout.",
					                    round((missing_time-peak_time).seconds/60))
		self.logger.debug("OffpeakStrategy.getMissingTime(%s) = %s", schedule, missing_time)
		return missing_time

	def check4_missing_offeak_time(self, now):
		"""
		Switch on nodes wich must be switch on during peak-periods
		due to missing time during offpeak period to respect timeout
		"""
		# TODO : A better solution should be to not iterate over all nodes and ask get_strategy_cache()
		# Maybe a way to remove OffPeakStrategy cache directly... a callback?
		for elem in self.get_nodes():
			schedule = elem.get_schedule()
			on_periods = schedule.get_strategy_cache(self.strategy_id)
			if on_periods is None:
				on_periods = self.get_on_periods(now, schedule)
				schedule.set_strategy_cache(self.strategy_id, on_periods)
				if self.logger.isEnabledFor(logging.INFO):
					for on_period in on_periods:
						self.logger.info("Will have to switch on %s from %s to %s to respect %s", elem.id,
						                 on_period[0].strftime(DATETIME_PRINT_FORMAT),
						                 on_period[1].strftime(DATETIME_PRINT_FORMAT), schedule)
			for on_period in on_periods:
				start, end = on_period
				if now>start:
					if end>now:
						if self.switch_schedulable(elem, True):
							self.logger.info(
							    "Switch on '%s' due to missing time on offpeak periods to respect constraints.",
							    elem.id)
					else:
						self.request(elem, False, "End of the period planned in peak hours")
						# TODO : remove past periods : useless anymore
						schedule.set_strategy_cache(self.strategy_id, on_periods)

	def get_planned_periods(self, now):
		"""
		Scheduled devices run during the next off-peak ranges (until their duration is done
		 or their timeout is reached), plus the peak periods chosen to respect the timeout.
		"""
		periods = []
		for node in self.get_nodes():
			schedule = node.get_schedule()
			if schedule is None or not node.is_scheduled():
				continue
			limit = schedule.timeout if isinstance(schedule.timeout, datetime) \
				else now + timedelta(hours=24)
			remaining = timedelta(seconds=schedule.duration)
			cursor = now
			for _ in range(100): # Safety : never loop forever
				if remaining<=TIMEDELTA_0 or cursor>=limit:
					break
				inoffpeak, range_end, _ = self.hours_ranges.check_range(cursor)
				if inoffpeak:
					use = min(min(range_end, limit) - cursor, remaining)
					periods.append((node.id, cursor, cursor + use))
					remaining -= use
				if range_end<=cursor:
					break
				cursor = range_end + timedelta(seconds=1)
			for start, end in schedule.get_strategy_cache(self.strategy_id) or []:
				if end>now:
					periods.append((node.id, max(start, now), end))
		return periods

	def get_peak_periods(self, now, schedule):
		"""
		Check a schedule wich must be switch on during peak-time
		due to missing time during offpeak period to respect timeout
		return: List of peak periods before scheduled timeout.
		"""
		self.logger.debug("OffpeakStrategy.getPeakPeriod(%s)", schedule)
		# Determine when there is peakperiods and theire cost
		peak_periods = []
		i = 0
		previous_range_end = now
		ok = True
		while len(self.next_ranges)>i and ok:
			inoffpeak, range_end, cost = self.next_ranges[i]
			if range_end>schedule.timeout:
				ok = False
				range_end = schedule.timeout
			if not inoffpeak:
				available_time = range_end - previous_range_end
				# attime = rangeEnd - (availableTime/2)
				# self.logger.debug("OffpeakStrategy.getPeakPeriod().getPrice(%s) = %f", attime, cost)
				peak_periods.append([previous_range_end, available_time, range_end, cost])
			previous_range_end = range_end
			i += 1
		self.logger.debug("OffpeakStrategy.getPeakPeriod(%s) = %s",
		                  schedule, peak_periods)
		return peak_periods

	def get_on_periods(self, now, schedule):
		"""
		Check a schedule wich must be switch on during peak-time
		due to missing time during offpeak period to respect timeout
		return: List of periods to switch on device during peaktime.
		"""
		missing_time = self.get_missing_time(schedule, now)
		if missing_time<=TIMEDELTA_0:
			return []
		peak_periods = self.get_peak_periods(now, schedule)

		# Choice when to start/stop: So choice the best periods
		on_periods = []
		peak_periods.sort(key=lambda x:x[3]) # Sort by cost
		i = 0
		while missing_time>TIMEDELTA_0 and i<len(peak_periods):
			self.logger.debug("Len(peakperiods)=%s, %s", len(peak_periods), peak_periods[i])
			start, duration, end, _ = peak_periods[i]
			if duration>missing_time:
				end = start + missing_time
				missing_time = TIMEDELTA_0
			else:
				missing_time -= duration
			on_periods.append([start, end]) # Sort by start time
			i += 1
		on_periods.sort(key=lambda x:x[0])
		if missing_time>TIMEDELTA_0:
			end = on_periods[len(on_periods)-1][1]
			end = end + missing_time
			on_periods[len(on_periods)-1][1] = end
			self.logger.warning("Pushing back last end (until %s) due to missing time (%d minutes).",
			                    end, round(missing_time.seconds/60))
		self.logger.debug("OffpeakStrategy.getOnPeriod(%s) = %s", schedule, on_periods)
		return on_periods

	def update_times(self, schedule, myrange, times:tuple):
		"""
		While searching if there is missing time (check getMissingTime() to know more about it)
		 on a schedule, on a range (offpeak or not) update usefull times used
		 to determined if there is misssing times:
		 - offpeakTime : how long in seconds there is on offpeak time before scheduled timeout
		 - peakTime : how long in seconds ther is on peak time before ischeduled timeout
		 - datetime of range end
		"""
		(offpeak_time, peak_time, previous_range_end) = times
		if schedule.timeout>previous_range_end:
			inoffpeak, range_end = myrange
			if schedule.timeout>range_end:
				additional_time = range_end - previous_range_end
			else:
				additional_time = schedule.timeout - previous_range_end
			if inoffpeak:
				offpeak_time += additional_time
			else:
				peak_time += additional_time
			previous_range_end = range_end
			return (offpeak_time, peak_time, previous_range_end)
		return (offpeak_time, peak_time, None)
