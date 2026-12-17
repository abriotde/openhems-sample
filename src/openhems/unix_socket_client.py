#!/bin/env python
"""
Unix socket to comunicate beetwen core OpenHEMS app and the web server.
"""

import socket
import json
import streamlit as st

# from openhems.modules.web.web_streamlit import get_logger
from openhems.unix_socket_action import UnixSocketAction, SOCKET_PATH


class UnixSocketClient:
	"""
	Client to send request to the UnixSocketServer.
	"""
	TIMEOUT = 15 # Seconds. Some requests ask Home-Assistant, which can be slow.

	def __init__(self, socket_path=SOCKET_PATH):
		# get_logger().info("UnixSocketClient initialized with socket path: " + socket_path)
		self.socket_path = socket_path

	def send_request(self, action, request=None):
		"""
		Used by client to send a correct request to this unix socket server 
		"""
		# print(f"send_request({action}, {request})")
		if request is None:
			request = {}
		request["action"] = action.value
		try:
			with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
				sock.settimeout(self.TIMEOUT)
				sock.connect(self.socket_path)
				sock.sendall(json.dumps(request).encode('utf-8') + b"\n")
				# The reply can come in many parts: read until the server closes.
				response = b"".join(iter(lambda: sock.recv(8192), b""))
			return json.loads(response.decode('utf-8'))
		except (json.JSONDecodeError, ConnectionResetError,
				BrokenPipeError, AttributeError) as e:
			st.error(f"Erreur de communication avec le core : {e}")
			return None
		except TimeoutError as e:
			st.error(f"Le core ne répond pas : {e}")
			return None
		except FileNotFoundError as e:
			st.error(f"UnixSocketClient.connect : Missing socket '{self.socket_path}'  : {e}")
			return None
		except ConnectionRefusedError as e:
			st.error(f"Socket connection refused to {self.socket_path} : {e}")
			return None

	def get_schedule(self):
		"""
		For the client, to ask schedule list.
		"""
		resp = self.send_request(
			 UnixSocketAction.GET_SCHEDULE
		)
		return resp

	def update_schedule(self, schedule_id, duration, timeout):
		"""
		For the client, to update a schedule for a device.
		"""
		if timeout is not None and timeout == "": # or timeout.find("-") >= 0:
			timeout = None
		data = {
			"id": schedule_id,
			"duration": duration,
			"timeout": timeout
		}
		resp = self.send_request(UnixSocketAction.UPDATE_SCHEDULE, data)
		# print("update_schedule() = ", resp)
		if not resp:
			return "Fail update schedule: no response from server"
		return resp.get("status") == "ok" or resp.get("error")

	def program_device(self, schedule_id, program:dict):
		"""
		For the client, to program a device.
		:param program: mode, and depending on it duration (s), energy (kWh),
		  idle_delay (s), idle_power (W). Optional timeout ("%Y-%m-%d %H:%M").
		:return: True, or an error message.
		"""
		resp = self.send_request(UnixSocketAction.UPDATE_SCHEDULE, program | {"id": schedule_id})
		if not resp:
			return "Fail update schedule: no response from server"
		return resp.get("status") == "ok" or resp.get("error")

	def get_timeline(self, hours_back=24):
		"""
		For the client, to ask when devices were on (past) and are planned to be (future).
		:return: list of {device, start, end, kind('past'|'plan'), source, reason}
		"""
		return self.send_request(UnixSocketAction.GET_TIMELINE, {"hours_back": hours_back})

	def list_components(self):
		"""
		For the client, to ask the list of existing Home-Assistant available components
		  (to limit configuration errors).
		"""
		resp = self.send_request(
			 UnixSocketAction.LIST_COMPONENTS
		)
		return resp
