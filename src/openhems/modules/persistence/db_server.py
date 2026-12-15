"""
This  implement a 'DB server'.
"""
import datetime
import logging
import sqlite3
import tempfile
from pathlib import Path
from openhems.modules.persistence import (
	SqliteRepository, EventDB, RecordDB, SampleDB, PriceDB
)
from openhems.modules.util import ConfigurationManager

logger = logging.getLogger(__name__)

class OpenHEMSDBServer:
	"""
	This DB server do not run on its process but on core server one.
	  Core server call loop() at each of his loops.

	It stores in the database :
	 - every 'server.db.loopDelay' seconds : power of each node, and electricity prices.
	 - every loop : switching decisions (events) and the values recorded by Recorder.
	A problem with the database never stops the core server : recording is disabled.
	"""
	_INSTANCE = None
	DEFAULT_FILENAME = "openhems.sqlite3"
	@staticmethod
	def getInstance():
		"""
		Static access method.
		"""
		return OpenHEMSDBServer._INSTANCE

	@staticmethod
	def _getDbPath(server_conf: ConfigurationManager) -> str:
		"""
		Configured path (a relative path is relative to the main configuration file folder,
		 not to the current directory), else a file next to the main configuration file.
		"""
		dbpath = server_conf.get("server.db.path", None)
		mainConf = server_conf.get_main_yaml_conf_filepath()
		baseDir = Path(mainConf).parent if mainConf is not None else None
		if dbpath:
			dbpath = Path(dbpath).expanduser()
			if not dbpath.is_absolute() and baseDir is not None:
				dbpath = baseDir / dbpath
			return str(dbpath)
		if baseDir is not None:
			return str(baseDir / OpenHEMSDBServer.DEFAULT_FILENAME)
		return str(Path(tempfile.gettempdir()) / OpenHEMSDBServer.DEFAULT_FILENAME)

	def __init__(self, network, mylogger, server_conf: ConfigurationManager):
		self._network = network
		self.logger = mylogger
		self._db = None
		self._is_on = bool(server_conf.get("server.db.enabled", "bool", default_value=True))
		self._loop_delay = server_conf.get("server.db.loopDelay", "int", default_value=120)
		retention = server_conf.get("server.db.retentionDays", "int", default_value=365)
		self._retention = datetime.timedelta(days=retention) if retention>0 else None
		maxSize = server_conf.get("server.db.maxSizeMB", "int", default_value=200)
		self._maxSize = maxSize*1024*1024 if maxSize>0 else None
		self._now = None
		self._lastPurge = None
		self._cycle_id = 0
		self._events = []
		self._records = []
		if self._is_on:
			dbpath = self._getDbPath(server_conf)
			try:
				self._db = SqliteRepository(dbpath)
				self.logger.info("Record power, prices and decisions in '%s'.", dbpath)
			except (sqlite3.Error, OSError) as e:
				self.logger.error("Can't open database '%s' : history is not recorded. %s",
					dbpath, e)
				self._is_on = False
		OpenHEMSDBServer._INSTANCE = self

	def getRepository(self):
		"""
		Return the repository (To read the history), None if recording is disabled.
		"""
		return self._db

	def close(self):
		"""
		Flush and close the database.
		"""
		if self._db is not None:
			try:
				self._flush()
				self._db.close()
			except sqlite3.Error as e:
				self.logger.error("Fail to close the database : %s", e)
			self._db = None
			self._is_on = False
		if OpenHEMSDBServer._INSTANCE is self:
			OpenHEMSDBServer._INSTANCE = None

	def __del__(self):
		# Avoid to leave a connection open (Tests create many servers).
		if getattr(self, "_db", None) is not None:
			try:
				self._db.close()
			except sqlite3.Error:
				pass

	def _flush(self):
		"""
		Save events and records waiting, and commit.
		"""
		events, self._events = self._events, []
		records, self._records = self._records, []
		for event in events:
			self._db.save_event(event)
		for record in records:
			self._db.save_record(record)
		self._db.commit()

	def _sample(self, now):
		"""
		Save power of every nodes and prices.
		"""
		network = self._network
		nodes = list(network.get_all("inout")) + list(network.get_all("out"))
		for node in nodes:
			try:
				power = node.get_current_power()
			# pylint: disable=broad-exception-caught
			except Exception as e: # Invalid sensor value : Others nodes are still recorded.
				self.logger.debug("DB : no power for '%s' : %s", node.id, e)
				power = None
			is_on = node.is_on() if node.is_switchable() else None
			self._db.save_sample(
				SampleDB(None, now, node.id, type(node).__name__.lower(), power, is_on))
		try:
			buy = network.get_price(attime=now)
			sell = network.get_sell_price(attime=now)
		# pylint: disable=broad-exception-caught
		except Exception as e: # Prices come from contract (Internet for Tempo)
			self.logger.debug("DB : no price : %s", e)
			return
		self._db.save_price(PriceDB(None, now, buy, sell))

	def _purge(self, now):
		"""
		Keep the history rolling, at most once a day (and at start):
		 remove datas older than 'retentionDays', then the oldest ones
		 until the database is under 'maxSizeMB'.
		"""
		if self._lastPurge is not None and now-self._lastPurge < datetime.timedelta(days=1):
			return
		self._lastPurge = now
		if self._retention is not None:
			self._db.purge(now-self._retention)
		if self._maxSize is not None and self._db.size()>self._maxSize:
			self.logger.warning(
				"History is bigger than %d MB (server.db.maxSizeMB) : delete the oldest.",
				self._maxSize//(1024*1024))
			self._db.purge_to_size(self._maxSize)

	def loop(self, now=None):
		"""
		This will save in DB events and records occured since last loop,
		 and, every loopDelay seconds, a sample of the network.
		:return: True if the power/prices have been sampled.
		"""
		self._cycle_id+=1
		if not self._is_on:
			self._events = []
			self._records = []
			return False
		if now is None:
			now = datetime.datetime.now()
		sampled = False
		try:
			if (self._now is None
					or (now-self._now).total_seconds()>=self._loop_delay):
				self._now = now
				self._sample(now)
				self._purge(now)
				sampled = True
			self._flush()
		# pylint: disable=broad-exception-caught
		except Exception as e: # History is useful but never vital.
			self.logger.error("Fail to record history in database : %s", e)
			self._events = []
			self._records = []
		return sampled

	def enable(self, is_on:bool):
		"""
		Enable/disable recording (Only if the database is available).
		"""
		self._is_on = is_on and self._db is not None

	def raise_event(self, event:EventDB):
		"""
		Record a decision (it is saved at the end of the loop).
		"""
		if self._is_on:
			self._events.append(event)
		return True

	def record(self, event:RecordDB):
		"""
		Record a measure used to model a device (see Recorder).
		"""
		if self._is_on:
			self._records.append(event)
		return True

class Recorder():
	"""
	Recorder of a sensor value.
	Used on FeedbackSwitch.
	For exp: 
	  	Step 1 : Temperatre is 16°C inside, we switch on heater, until we reach 25°C.
		Step 2 : We switch off heater, temperature will raise 19°C
		Step 3 : Switch on heater
		...
		In each step, we store temperature every 30 seconds. So we have datas to infer informations.
		NB : It would be better to store too over parameters, outside temperature, humidity, day/night shift, sun luminancy...
		T(t) = Text + (T0 - Text) * e^(-t/τ)
		T(t) = T_eq + A₁ · e^(-t / τ₁) + A₂ · e^(-t / τ₂)
	"""

	def __init__(self, tablename=""):
		self._stepId = 0
		self.stepType = None
		self.device_id = None
		self.tablename = tablename
		self._count = 0
		# Records are kept here to model the device (FeedbackSwitch) even
		# if the DB server is not running yet or the DB is not usable.
		self._records = []

	@property
	def _server(self):
		"""
		The DB server is created after the network (so after this recorder): get it lazily.
		"""
		return OpenHEMSDBServer.getInstance()


	def __del__(self):
		self.close()

	def getId(self):
		"""
		Return the nb call to newStep()
		Used to know how much cycle have been done so if EVAL mode end.
		"""
		return self._stepId

	def newStep(self, device_id, stepType):
		"""
		Set the step of the recorder.
		"""
		self.device_id = device_id # Exp: mycar
		self.stepType = stepType # Exp: ON
		self._stepId += 1

	def getDatas(self, device_id, stepType):
		"""
		Query Sqlite3 for all 
		:return: Matrix of datas ordered by time. Each line correspond to a _stepId.
		"""
		values = [] # List of record
		vals = [] # a record : List of tuples (time from start, sensor value)
		oldStep = 0
		initTime = 0
		for record in self._records:
			if record.device != device_id or record.subtype != stepType:
				continue
			if oldStep != record.step:
				initTime = record.timestamp
				oldStep = record.step
				if len(vals)>0:
					values.append(vals)
				vals = []
			timeValue = round((record.timestamp - initTime).total_seconds(),2)
			vals.append((timeValue, record.value))
		if len(vals)>0:
			values.append(vals)
		return values

	def connect(self):
		"""
		Connect to database if needed + create table
		"""
		pass

	def record(self, value, now=None):
		"""
		Record the sensor value in a database.
		"""
		if self._stepId==0:
			logger.debug("Do not record, _stepId==0.")
			return # deviceId/stepType are not set
		self.connect()
		if now is None:
			now = datetime.datetime.now()
		record = RecordDB(None, now, self.tablename or "recorder", 
					self.device_id, self.stepType, self._stepId, value)
		self._records.append(record)
		if self._server is not None: # To be stored by the DB server when it will be active.
			self._server.record(record)
		self._count += 1

	def commit(self):
		"""
		Sqlite3 commit
		"""
		pass

	def close(self):
		"""
		Close the database connection.
		"""
		pass
