"""
Module to specify Exceptions
"""
import sqlite3
import yaml

class OpenHEMSException(Exception):
	"""
	Super class of all OpenHEMS exceptions.
	"""

# Every error which can be raised by OpenHEMS code, contracts, sensors, network drivers
#  (requests errors are OSError), database, YAML configuration or computations.
# To use where a failure must be logged and must not stop OpenHEMS
#  (instead of a too broad "except Exception").
RECOVERABLE_ERRORS = (
	OpenHEMSException, OSError, ValueError, TypeError, LookupError, AttributeError,
	ArithmeticError, RuntimeError, sqlite3.Error, yaml.YAMLError,
)

class DangerousStateException(OpenHEMSException):
	"""
	Raised on dangerous electricty state, like impossible, risk of electrical short circuit or fire
	(Network is not equilibrated)
	"""
	def __init__(self, message, alertType):
		self.message = message
		self.type = alertType
