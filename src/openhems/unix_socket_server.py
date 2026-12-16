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

from openhems.modules.network.schedule import OpenHEMSSchedule, ScheduleException
from openhems.modules.network.homestate_updater import HomeStateUpdater
from openhems.unix_socket_action import UnixSocketAction, SOCKET_PATH
from openhems.modules.util.json import json_default
from openhems.modules.util.error import RECOVERABLE_ERRORS
# from openhems.modules.web.web_streamlit import get_logger


class UnixSocketServer:
	"""
	Unix socket to comunicate beetwen core app and web server.
	"""

	def __init__(self, schedule: list[OpenHEMSSchedule],
				  network: HomeStateUpdater, socket_path=SOCKET_PATH, logger=None):
		self.schedule = schedule
		self.home_state_updater = network
		self.logger = logger or logging.getLogger(__name__)
		self.socket_path = socket_path
		self.server = None
		self.thread = None

	def start(self):
		"""
		Start the unix socket server.
		"""
		if os.path.exists(self.socket_path):
			os.unlink(self.socket_path)
		self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
		self.server.bind(self.socket_path)
		self.server.listen(1)
		self.thread = threading.Thread(target=self._accept_connections, daemon=True)
		self.thread.start()
		self.logger.info("UnixSocketServer started on %s", self.socket_path)

	def stop(self):
		"""
		Stop the unix socket server.
		"""
		self.server.close()
		self.thread.join(5)

	def _accept_connections(self):
		while True:
			conn, _ = self.server.accept()
			# threading.Thread(target=self._handle_client, args=(conn,), daemon=True).start()
			self._handle_client(conn)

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
				idle_delay=request.get('idle_delay') or 0,
				idle_power=request.get('idle_power') or 0)

	def _handle_client(self, conn):
		try:
			data = conn.recv(4096).decode('utf-8')
			request = json.loads(data)
			action = request.get("action")
			self.logger.debug("UnixSocketServer._handle_client(%s) ", request)
			if action == UnixSocketAction.GET_SCHEDULE.value:
				# print("Send schedules : ", self.schedule)
				# Sérialiser le schedule dans un format simple
				response = json.dumps(self.schedule, default=json_default)
				conn.sendall(response.encode('utf-8'))
			elif action == UnixSocketAction.UPDATE_SCHEDULE.value:
				self._update_schedule(request)
				conn.sendall(b'{"status":"ok"}')
			elif action == UnixSocketAction.GET_TIMELINE.value:
				server = getattr(self.home_state_updater, "server", None)
				hours_back = float(request.get("hours_back") or 24)
				timeline = server.get_timeline(hours_back) if server is not None else []
				conn.sendall(json.dumps(timeline, default=json_default).encode('utf-8'))
			elif action == UnixSocketAction.LIST_COMPONENTS.value:
				components = self.home_state_updater.list_components()
				self.logger.info(
					"UnixSocketServer._handle_client() : "
					"List components: %s", components
				)
				response = json.dumps(components)
				conn.sendall(response.encode('utf-8'))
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
