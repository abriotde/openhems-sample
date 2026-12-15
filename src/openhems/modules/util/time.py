"""
Custom and specific time management for OpenHEMS
"""

import re
import time
import logging
from datetime import datetime, timedelta
from .cast_utility import CastUtililty, CastException
from .configuration_manager import ConfigurationException

logger = logging.getLogger(__name__)

# Time to wait in seconds before considering to be in offpeak range
TIME_MARGIN_IN_S = 1
DATETIME_PRINT_FORMAT = "%Y-%m-%d %H:%M:%S"

class Time:
	"""
	Class to manage offpeak-hours and all time based information
	 without considering the date.
	"""
	MIDNIGHT = 240000

	@staticmethod
	def _from_datetime(dtime: datetime):
		"""
		Convert standard Python datetime to custom "Mytime" type used for comparaison
		"""
		return int(dtime.strftime("%H%M%S"))
	@staticmethod
	def _from_str(str_time:str):
		"""
		Convert different time configuration as srting to custom Mytime : "%H%M%S"
		"""
		str_time = str_time.strip()
		if not re.match("^[0-9]+:[0-9]+:[0-9]+$", str_time) is None:
			pattern = '%H:%M:%S'
		elif not re.match("^[0-9]+:[0-9]+$", str_time) is None:
			pattern = '%H:%M'
		elif not re.match("^[0-9]+h?$", str_time) is None:
			pattern = '%Hh'
		elif not re.match("^[0-9]+h?[0-9]+$", str_time) is None:
			pattern = '%Hh%M'
		else:
			raise CastException(f"Fail convert '{str_time}' to Time.", "")
		return int(datetime.strptime(str_time, pattern).strftime("%H%M%S"))

	def __init__(self, atime):
		if isinstance(atime, datetime):
			self.time = self._from_datetime(atime)
		elif isinstance(atime, str):
			self.time = self._from_str(atime)
		elif isinstance(atime, int):
			self.time = atime
		else:
			logger.error("Error Time() from incompatible type")
			raise NotImplementedError(f"Error Time() from incompatible type : '{type(atime)}'", )

	def to_hour_min_sec(self):
		"""
		Extract [hours, min, secs] from custom "Mytime" type
		"""
		secs = self.time%100
		mymin = int(self.time/100)%100
		hours = int(self.time/10000)
		return  [hours, mymin, secs]

	def to_datetime(self, now: datetime):
		"""
		Convert custom "Time" (used for comparaison) type to standard Python datetime
		 now is used to get next "Time" because Time
		  do not keep information about date
		"""
		nowtime = Time(now)
		h0, m0, s0 = nowtime.to_hour_min_sec()
		now_secs = h0*3600+m0*60+s0
		h, m, s = self.to_hour_min_sec()
		time_secs = h*3600+m*60+s
		nb_seconds_to_next_range = -now_secs + time_secs
		if nowtime.time>self.time: # It's next day
			nb_seconds_to_next_range += 86400
		next_time = now + timedelta(seconds=nb_seconds_to_next_range)
		return next_time

	def get_time_to_wait(self, next_time):
		"""
		Return an abstract time to compare times.
		"""
		if self.time>next_time.time:
			wait = self.MIDNIGHT-self.time+next_time.time
		else:
			wait = next_time.time-self.time
		# print("getTimeToWait(",self.time,", ",nextTime,") = ",wait)
		return wait

	def __str__(self):
		h, m, _ = self.to_hour_min_sec()
		return str(h).rjust(2, "0")+"h"+(str(m).rjust(2, "0"))

	def __repr__(self):
		h, m, _ = self.to_hour_min_sec()
		return str(h).rjust(2, "0")+":"+(str(m).rjust(2, "0"))

	def __eq__(self, other):
		return self.time == other.time

class HoursRanges:
	"""
	Class to represent and manipulate hours range:
	- Sort and order => make it unique
	- Reverse it
	- Parse from strings
	- Check if a datetime is in or out
	:param str hoursRangesList: list of ranges
	:param datetime timeStart: Before this date, this prices are not valid
	:param datetime timeout: After this date, this prices are not valid
	:param function timeoutCallBack: An object with implement getHoursRanges(nowDatetime, attime)
			function witch is called when timeout/timeStart occures
	:param float defaultCost: Cost for hoursRangesList when cost is not set.
	:param float outRangeCost: Cost ranges not defined in hoursRangesList
	"""
	def __init__(self, hours_ranges_list:list=None, *, time_start:datetime=None,
			  timeout:datetime=None, timeoutCallBack=None, data=None,
			  default_cost:float=0.0, out_range_cost:float=0.15):
		if hours_ranges_list is None:
			hours_ranges_list = []
		self._index = 0
		self.ranges = []
		self.min_cost = 0
		self.set_hours_ranges_list(hours_ranges_list, default_cost, out_range_cost)
		self.range_end = datetime.now()
		self.timeout = timeout
		self.time_start = time_start
		self._timeout_call_back = timeoutCallBack
		self.data=data


	def _fill_range(self, out_range_cost):
		"""
		Check for hole in self.ranges and fill it.
		Raise an exception if there is range cross.
		"""
		self.ranges.sort(key=lambda x: x[0].time)
		first_begin = None
		last_end = None
		added_range = []
		for begin, end, _ in self.ranges:
			if first_begin is None:
				first_begin = begin
			# print("range:", begin, end, "lastEnd:", lastEnd)
			if last_end is not None:
				if last_end.time<begin.time:
					added_range.append([last_end, begin, out_range_cost])
				elif begin.time<last_end.time: # Should be equal
					raise ConfigurationException(f"HoursRanges : ranges are crossing : {begin} < {last_end}")
			last_end = end
		# Close the cycle from end to the begeining
		if last_end is not None and last_end.time!=first_begin.time:
			added_range.append([last_end, first_begin, out_range_cost])
		if len(added_range)>0:
			self.ranges += added_range
		if len(self.ranges)==0: # Case no range
			self.ranges = [[Time(0), Time(Time.MIDNIGHT), out_range_cost]]

	def _extract_range_values(self, offpeak_hours_range, default_cost):
		begin = end = None
		cost = default_cost
		if isinstance(offpeak_hours_range, list):
			if len(offpeak_hours_range) == 3:
				begin = offpeak_hours_range[0]
				end = offpeak_hours_range[1]
				cost = offpeak_hours_range[2]
			elif len(offpeak_hours_range) == 2:
				cost = offpeak_hours_range[1]
				if not isinstance(cost, (float, int)):
					begin = offpeak_hours_range[0]
					end = offpeak_hours_range[1]
					cost = default_cost
				offpeak_hours_range = offpeak_hours_range[0]
			else:
				raise ConfigurationException(f"Invalid range format {offpeak_hours_range}")
		if isinstance(offpeak_hours_range, str):
			offpeak_hours_range = offpeak_hours_range.split("-")
		if begin is None:
			begin = offpeak_hours_range[0].strip()
		if end is None:
			end = offpeak_hours_range[1].strip()
		if not isinstance(begin, Time):
			begin = Time(begin)
		if not isinstance(end, Time):
			end = Time(end)
		return begin, end, cost

	def set_hours_ranges_list(self,
			hours_ranges_list, default_cost:float=0.0, out_range_cost:float=0.15):
		"""
		We can define only off-peak hours but we get full 24h range.
		Missing ranges are filled with outRangeCost (peak hours cost).
		When cost is not set in range, we consider it as defaultCost (offpeak hours cost).
		This function parse a list of ranges (2-tuple or 3-tuple) to convert it on Time
		Exp:
		[
			"22h-06h",
			["06h-10h",  0.12],
			[Time("10h")-Time("12h"), 0.2],
			["12h","16h", 0.13],
			["16h00","20h00"]
		]
		Result:
		[
			[22h, 06h, 0.0],
			[06h, 10h,  0.12],
			[10h, 12h, 0.2],
			[12h, 16h, 0.13],
			[16, 20h, 0.0],
			[20h, 22h, 0.15]
		]
		"""
		offpeaks = []
		if not isinstance(hours_ranges_list, list):
			hours_ranges_list = CastUtililty.to_type_list(hours_ranges_list)
		for offpeak_hours_range in hours_ranges_list:
			begin, end, cost = self._extract_range_values(offpeak_hours_range, default_cost)
			offpeaks.append([begin, end, cost])
		self.ranges = offpeaks
		# print("peakPeriods:", self.ranges)
		# check for hole
		self._fill_range(out_range_cost)
		self.ranges.sort(key=lambda x: x[0].time)
		# print("peakPeriods.2:", self.ranges)
		self.min_cost = min(self.ranges, key=lambda x:x[2])[2]
		return self.ranges

	def get_offpeak_price(self):
		"""
		:return: minCost = off-peak price.
		"""
		return self.min_cost

	def get_next_range(self, now_datetime:datetime=None):
		"""
		Get next range (end time) and cost
		"""
		if now_datetime is None:
			now_datetime = datetime.now()
		now = Time(now_datetime)
		next_time = now.time+Time.MIDNIGHT
		for hours_range in self.ranges:
			_, end, _ = hours_range
			wait = now.get_time_to_wait(end)
			if wait<next_time:
				next_time = hours_range
		return next_time

	def check_range(self, now_datetime:datetime=None, attime:datetime=None):
		"""
		Check if nowDatetime (Default now) is in off-peak range (offpeakHoursRange)
		 and set end time of this range
		"""
		if now_datetime is None:
			now_datetime = datetime.now()
		# Check range validity of this hoursRange
		if ( (self.time_start is not None and now_datetime<self.time_start)
				or (self.timeout is not None and self.timeout<now_datetime)):
			return self._timeout_call_back.get_hours_ranges(now_datetime, attime) \
				.check_range(now_datetime, attime)
		now = Time(now_datetime)
		# print("OffPeakStrategy.checkRange(",now,")")
		in_offpeak_range = False
		next_time = now.time+Time.MIDNIGHT
		# This has no real signification but it's usefull and the most simple way
		time2_next_time = Time.MIDNIGHT
		for hours_range in self.ranges:
			_, end, _ = hours_range
			wait = now.get_time_to_wait(end)
			if wait<time2_next_time:
				next_time = hours_range
				time2_next_time = wait
		_, end, cost = next_time
		self.range_end = end.to_datetime(now_datetime)
		in_offpeak_range = self.min_cost==cost
		return (in_offpeak_range, self.range_end, cost)

	def set_limits(self, time_start=None, timeout=None):
		"""
		Change the timeout && timeStart
		"""
		self.timeout = timeout
		self.time_start = time_start

	def is_empty(self):
		"""
		Return True if there is no range.
		"""
		return len(self.ranges)<=1

	def get_time2_next_range(self, now) -> int:
		"""
		Return: time to wait in seconds untils next range
		"""
		return (self.range_end - now).total_seconds()

	def sleep_untill_next_range(self, now):
		"""
		Set application to sleep until off-peak (or inverse) range end
		TIME_MARGIN_IN_S: margin to wait more to be sure to change range... 
		useless, not scientist?
		"""
		time2wait = self.get_time2_next_range(now)
		logger.info("sleepUntillNextRange() : sleep(%d min, until %s)",\
			round((time2wait+TIME_MARGIN_IN_S)/60), str(self.range_end))
		time.sleep(time2wait+TIME_MARGIN_IN_S)

	def __iter__(self):
		self._index = 0
		return self

	def __next__(self):
		if self._index<len(self.ranges):
			r = self.ranges[self._index]
			self._index += 1
			return r
		raise StopIteration

	def __repr__(self):
		return self.__str__()

	def __str__(self):
		offpeak_hours_ranges = ""
		sep =""
		end = ""
		for begin, end, cost in self.ranges:
			offpeak_hours_ranges += sep+str(begin)+" $"+str(cost)+" "
			sep =", "
		offpeak_hours_ranges += str(end)
		return "["+offpeak_hours_ranges+"]"
