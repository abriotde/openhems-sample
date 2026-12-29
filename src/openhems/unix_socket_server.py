#!/bin/env python
"""
Unix socket to comunicate beetwen core OpenHEMS app and the web server.
"""

import os
import logging
import datetime
import threading
import contextlib
import socket
import json
import time

from openhems.modules.network.schedule import OpenHEMSSchedule, ScheduleException
from openhems.modules.network.homestate_updater import HomeStateUpdater
from openhems.unix_socket_action import UnixSocketAction, SOCKET_PATH
from openhems.modules.util.json import json_default
from openhems.modules.util.error import RECOVERABLE_ERRORS
# from openhems.modules.web.web_streamlit import get_logger


class UnixSocketServer:
	"""
	Unix socket to comunicate beetwen core app and web server.
	One request per connection: a JSON object followed by a new line.
	The answer ends when the connection is closed.
	"""
	REQUEST_TIMEOUT = 5 # Seconds a client has to send its request, or to read the answer.
	MAX_REQUEST_SIZE = 1024*1024

	def __init__(self, schedule: list[OpenHEMSSchedule],
				  network: HomeStateUpdater, socket_path=SOCKET_PATH, logger=None):
		self.schedule = schedule
		self.home_state_updater = network
		self.logger = logger or logging.getLogger(__name__)
		self.socket_path = socket_path
		self.server = None
		self.thread = None
		# Connections are read in parallel, but requests are handled one at a time.
		self._handle_lock = threading.Lock()

	def start(self):
		"""
		Start the unix socket server.
		"""
		if os.path.exists(self.socket_path):
			os.unlink(self.socket_path)
		self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
		self.server.bind(self.socket_path)
		self.server.listen(16)
		self.thread = threading.Thread(target=self._accept_connections, daemon=True)
		self.thread.start()
		self.logger.info("UnixSocketServer started on %s", self.socket_path)

	def stop(self):
		"""
		Stop the unix socket server.
		"""
		with contextlib.suppress(OSError):
			self.server.shutdown(socket.SHUT_RDWR) # close() alone doesn't wake up accept()
		self.server.close()
		self.thread.join(5)

	def _accept_connections(self):
		while True:
			try:
				conn, _ = self.server.accept()
			except OSError as e:
				if self.server.fileno() < 0: # Closed by stop()
					return
				self.logger.error("Fail to accept connection : %s", e)
				time.sleep(0.1)
				continue
			threading.Thread(target=self._handle_client, args=(conn,), daemon=True).start()

	def _read_request(self, conn) -> dict:
		"""
		Read one request: all bytes until the new line, within REQUEST_TIMEOUT.
		"""
		deadline = time.monotonic() + self.REQUEST_TIMEOUT
		data = bytearray()
		while b"\n" not in data:
			remaining = deadline - time.monotonic()
			if remaining <= 0:
				raise TimeoutError("Request not received in time")
			conn.settimeout(remaining)
			part = conn.recv(8192)
			if not part:
				raise ConnectionError("Connection closed before the end of the request")
			data += part
			if len(data) > self.MAX_REQUEST_SIZE:
				raise ValueError("Request is too big")
		return json.loads(data.split(b"\n", 1)[0])

	def _get_response(self, request) -> bytes:
		"""
		Execute a request and return the answer to send (Empty on unknown action).
		"""
		action = request.get("action")
		self.logger.debug("UnixSocketServer._get_response(%s) ", request)
		response = None
		if action == UnixSocketAction.GET_SCHEDULE.value:
			response = self._get_schedule()
		elif action == UnixSocketAction.UPDATE_SCHEDULE.value:
			self._update_schedule(request)
			return b'{"status":"ok"}'
		elif action == UnixSocketAction.GET_TIMELINE.value:
			server = getattr(self.home_state_updater, "server", None)
			hours_back = float(request.get("hours_back") or 24)
			response = server.get_timeline(hours_back) if server is not None else []
		elif action == UnixSocketAction.LIST_COMPONENTS.value:
			response = self.home_state_updater.list_components()
			self.logger.info("UnixSocketServer : List components: %s", response)
		else:
			return b""
		return json.dumps(response, default=json_default).encode('utf-8')

	def _get_schedule(self) -> dict:
		"""
		The schedules, with for the planned ones : "plan_start", "plan_end" (ISO dates)
		 and "plan_running".
		"""
		server = getattr(self.home_state_updater, "server", None)
		bounds = server.get_plan_bounds() if server is not None else {}
		schedules = {}
		for node_id, schedule in self.schedule.items():
			data = schedule.__json__()
			bound = bounds.get(node_id)
			if bound is not None and data["duration"]>0:
				data |= {"plan_start": bound["start"], "plan_end": bound["end"],
					"plan_running": bound["running"]}
			schedules[node_id] = data
		return schedules

	def _update_schedule(self, request):
		"""
		Program a device as asked. Without 'mode', it's a duration.
		"""
		schedule = self.schedule[request['id']]
		duration = request.get('duration')
		timeout = request.get('timeout')
		if timeout is not None:
			timeout = datetime.datetime.strptime(
				timeout[0:16].replace("T", " "), "%Y-%m-%d %H:%M")
		mode = request.get('mode')
		if mode is None:
			schedule.set_schedule(duration, timeout)
		else:
			schedule.program(mode, timeout=timeout, duration=duration or 0,
				energy=request.get('energy') or 0,
				idle_delay=request.get('idle_delay'),
				idle_power=request.get('idle_power'))

	def _handle_client(self, conn):
		try:
			request = self._read_request(conn)
			with self._handle_lock:
				response = self._get_response(request)
			conn.settimeout(self.REQUEST_TIMEOUT)
			conn.sendall(response)
		except (TimeoutError, ConnectionError) as e:
			self.logger.warning("Socket client dropped : %s", e)
		except ScheduleException as e:
			with contextlib.suppress(OSError):
				conn.sendall(json.dumps({"error": e.message}).encode('utf-8'))
		except RECOVERABLE_ERRORS as e:
			# Always answer, and never let an error stop the server thread.
			self.logger.exception("Error handling socket request")
			with contextlib.suppress(OSError): # The client may be already gone.
				conn.sendall(json.dumps({"error": repr(e)}).encode('utf-8'))
		finally:
			conn.close()
