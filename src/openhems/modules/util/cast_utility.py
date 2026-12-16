"""
Usefull function for standard usages
"""

import json
from datetime import datetime, timedelta
import re
from .error import OpenHEMSException

REGEXP_TIME = re.compile("^([0-9]{1,2})(h|:)([0-9]{1,2})((m|:)[0-9]{2}(s?))?")
REGEXP_FLOAT = re.compile("^[0-9]+(.[0-9]*)??$")


class CastException(OpenHEMSException):
	"""
	Custom Home-Assitant excepton to be captured.
	"""
	UNAVAILABLE = 1
	def __init__(self, message, default_value):
		self.message = message
		self.default_value = default_value

class CastUtililty:
	"""
	Usefull function to do something like a cast : Convertion of types
	"""

	@staticmethod
	def to_type_int(value):
		"""
		Convert to type integer
		"""
		ret_value = None
		if isinstance(value, int):
			ret_value = value
		elif isinstance(value, str):
			if value=="unavailable":
				raise CastException("'"+value+"'", CastException.UNAVAILABLE)
			ret_value = int(float(value)) # int("0.0") crash while float("0") don't...
		elif isinstance(value, float):
			ret_value = int(value)
		else:
			raise CastException("Impossible cast to int: Undefined algorythm : '"+str(type(value))+"'", 0)
		return ret_value
	@staticmethod
	def to_type_bool(value):
		"""
		Convert to type boolean
		"""
		ret_value = None
		if isinstance(value, int):
			ret_value = value>0
		elif isinstance(value, str):
			ret_value = value.lower() in ["on", "true", "1", "vrai"]
		elif isinstance(value, bool):
			ret_value = value
		else:
			raise CastException("Impossible cast to bool: Undefined algorythm : '"+str(type(value))+"'", 0)
		return ret_value
	@staticmethod
	def to_type_str(value):
		"""
		Convert to type string
		"""
		if isinstance(value, int):
			ret_value = str(value)
		elif isinstance(value, str):
			ret_value = value
		else:
			ret_value = str(value)
		return ret_value
	@staticmethod
	def to_type_float(value):
		"""
		Convert to type float
		"""
		ret_value = None
		if isinstance(value, (int, float)):
			ret_value = value
		elif isinstance(value, str):
			val = REGEXP_FLOAT.match(value)
			if val:
				ret_value = float(value)
			elif value=="unavailable":
				raise CastException("No value for '"+value+"'", 0)
			else:
				raise CastException("Incorect string value for  float: '"+value+"'", 0)
		else:
			raise CastException("Impossible cast to float: Undefined algorythm : '"+type(value)+"'", 0)
		return ret_value

	@staticmethod
	def to_type_datetime(value, nowtime:datetime=None):
		"""
		Convert to type string
		"""
		if isinstance(value, datetime):
			ret_value = value
		elif isinstance(value, str):
			vals = REGEXP_TIME.match(value)
			if vals: # Time without date, set date to curdate() and get next time
				h = int(vals[1])
				m = int(vals[3])
				s = 0 # TODO : extract
				if nowtime is None:
					nowtime = datetime.now()
				ret_value = nowtime.replace(hour=h, minute=m, second=s)
				if nowtime>ret_value:
					ret_value = ret_value + timedelta(days=1)
			else:
				# TODO datetime as str
				raise CastException("Impossible cast to datetime from string "+value, 0)
		else:
			raise CastException("Impossible cast to datetime for type "+(type(value).__name__), 0)
		return ret_value

	@staticmethod
	def to_type_list(value):
		"""
		Convert to type list, raise CastException if it's impossible
		"""
		ret_value = None
		if isinstance(value, list):
			ret_value = value
		elif isinstance(value, str):
			if value[0] == "[":
				try:
					ret_value = json.loads(value)
				except ValueError:
					value2 = value.replace('[', '["').replace(']', '"]').replace(',', '","')
					try:
						ret_value = json.loads(value2)
					except ValueError:
						ret_value = [value]
			else:
				raise CastException("Incorect string value for  float: '"+value+"'", 0)
		else:
			raise CastException("Impossible cast to list: Undefined algorythm : '"+str(type(value))+"'", 0)
		return ret_value

	@staticmethod
	def to_type_dict(value):
		"""
		Convert to type list, raise CastException if it's impossible
		"""
		if isinstance(value, dict):
			ret_value = value
		else:
			raise CastException("Impossible to cat "+str(value)+" to type dict.", 0)
		return ret_value

	@staticmethod
	def to_type(dest_type, value):
		"""
		With Home-Assitant API we get all as string.
		 If it's power or other int value, we need to convert it.
		 We need to manage some incorrect value due to errors.
		"""
		ret_value = None
		if dest_type is None:
			ret_value = value
		elif value is None or value=="None":
			return None
		elif dest_type=="int":
			ret_value = CastUtililty.to_type_int(value)
		elif dest_type=="bool":
			ret_value = CastUtililty.to_type_bool(value)
		elif dest_type=="str":
			ret_value = CastUtililty.to_type_str(value)
		elif dest_type=="float":
			ret_value = CastUtililty.to_type_float(value)
		elif dest_type=="list":
			ret_value = CastUtililty.to_type_list(value)
		elif dest_type=="datetime":
			ret_value = CastUtililty.to_type_datetime(value)
		elif dest_type=="dict":
			ret_value = CastUtililty.to_type_dict(value)
		else:
			raise CastException(".toType("+str(dest_type)+","+str(value)+") : Unknwon type", 0)
		return ret_value
