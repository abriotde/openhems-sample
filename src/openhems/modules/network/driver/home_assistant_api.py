#!/usr/bin/env python3
"""
This HomeStateUpdater is based on home-Assistant software. 
It access to this by the API using URL and long_lived_token
"""

import os
import json
import hashlib
import requests
from openhems.modules.network import (
	HomeStateUpdater, HomeStateUpdaterException
)
from openhems.modules.util.cast_utility import CastUtililty
from openhems.modules.util.configuration_manager import ConfigurationManager, ConfigurationException

class HATypeExcetion(Exception):
	"""
	Custom Home-Assitant excepton to be captured.
	"""
	def __init__(self, message, default_value):
		self.message = message
		self.default_value = default_value

class HomeAssistantAPI(HomeStateUpdater):
	"""
	This HomeStateUpdater is based on home-Assistant software. 
	It access to this by the API using URL and long_lived_token
	"""
	SOFTWARE = "HomeAssistant"
	VALUE_KEY = "state"

	def __init__(self, conf:ConfigurationManager) -> None:
		super().__init__(conf)
		self.token = os.getenv("SUPERVISOR_TOKEN") # Injected by Supervisor on Home-Assistant OS
		if self.token is None:
			self.api_url = conf.get("api.url")
			self.token = conf.get("api.long_lived_token")
		else:
			self.api_url = "http://supervisor/core/api"
		self.ha_elements = None

	def init_network(self, network):
		"""
		Get all nodes according to Home-Assistants
		"""
		self.ha_elements = self._fetch_all()
		self.network = network

	def _fetch_all(self) -> dict:
		return {e['entity_id']: e for e in self.call_api("/states")}

	def _fetch_one(self, device_id):
		response = self.call_api("/states/"+device_id)
		return response if "state" in response else None

	def _is_device(self, value):
		return value in self.ha_elements

	def _read_value(self, device, typename):
		return CastUtililty.to_type(typename, device["state"])

	def list_components(self):
		"""
		Return Home-Assistant entities ids list (Used by the configuration assistant).
		"""
		return sorted(self._fetch_all())

	def _send_switch(self, nameid, is_on):
		expect_str = "on" if is_on else "off"
		response = self.call_api("/services/switch/turn_"+expect_str, {"entity_id": nameid})
		if not isinstance(response, list):
			# Error body (callAPI() already logged it and notified): the switch didn't change.
			self.logger.warning("Fail to switch %s '%s'.", expect_str, nameid)
			return False
		# Empty list: Case there is no change in switch position
		return len(response)==0 or response[0]["state"]==expect_str

	def get_services(self):
		"""
		Print Home-Assistant services list.
		"""
		response = self.call_api("/services")
		for e in response:
			domain = e['domain']
			print(domain)
			if domain=="switch":
				print(e)

	def notify(self, message):
		"""
		Send a notification to Home-Assistant. The end-user will see it.
		"""
		data = {
			"message":message,
			"title":"Notification from OpenHEMS.",
			# A stable id per message : The same message replaces the previous notification
			#  in Home-Assistant instead of stacking up (Ex: "Start OpenHEMS." on each restart).
			"data": {"notification_id": "openhems_"+hashlib.sha1(
				str(message).encode("utf-8")).hexdigest()[:12]}
		}
		self.call_api("/services/notify/persistent_notification", data=data)
		data = {
			"entity_id": "device_tracker.2410fpcc5g",
			# "entity_id": "my_direct_message_notifier",
			"message": message,
			"title": "Notification from OpenHEMS."
		}
		self.call_api("/services/notify/send_message", data=data)

	# pylint: disable=too-many-branches
	def call_api(self, url: str, data=None):
		"""
		Call Home-Assistant API.
		"""
		headers = {
			"Authorization": "Bearer " + self.token,
			"content-type": "application/json",
		}
		response = None
		self.logger.debug("callAPI(%s)", url)
		try:
			if data is None:
				response = requests.get(self.api_url+url,
					headers=headers, timeout=5
					# verify='/etc/letsencrypt/live/openproduct.freeboxos.fr/cert.pem'
				)
			else:
				response = requests.post(self.api_url+url,
					headers=headers, json=data, timeout=15
					# verify='/etc/letsencrypt/live/openproduct.freeboxos.fr/cert.pem'
				)
				self.logger.debug("  With data : %s", data)
		except (requests.exceptions.HTTPError,
		  		requests.exceptions.ReadTimeout,
				requests.exceptions.ConnectTimeout,
				requests.exceptions.ConnectionError) as error:
			msg = ("Unable to access Home Assistance instance, check URL "
		  		f": {self.api_url}{url} ({data}) : {error}")
			self.logger.error(msg)
			raise HomeStateUpdaterException(msg) from error
		err_msg = ""
		err_code_msg = {
			500 : ("Unable to access Home Assistance due to error, "
					f"check devices are up ({url}, {data})"),
			401 : ("Unable to access Home Assistance instance, "
					f"(url={url}, {data})"
					"If using addon, try setting url and token to 'empty'"),
			404 : f"Invalid URL {self.api_url}{url}"
		}
		if response.status_code!=200:
			if response.status_code in err_code_msg:
				err_msg = err_code_msg[response.status_code]
			elif response.status_code > 299:
				err_msg = "Request Get Error: {response.status_code}"
			self._slow_down()
			try:
				err_msg = err_msg.format_map(locals())+" ("+self.api_url+url+", "+str(data)+")"
			except KeyError:
				pass
			self.logger.error(err_msg)
			if url not in [
						"/services/notify/persistent_notification",
						"/services/notify/send_message"
					]:
				# To avoid infinite loop : It's url for notify()
				self.notify("Error callAPI() : "
					f"status_code={response.status_code} : {err_msg}")
			if url=="/states":
				raise ConfigurationException(
					"Fail get states of Home-Assistant. "
					"Check the Home-Assistant server is up and check 'Api' tab's parameters."
				)
		else:
			self._speed_up()
		try:  # Sometimes when there are connection problems we need to catch empty retrieved json
			return response.json()
		except (json.decoder.JSONDecodeError, requests.exceptions.JSONDecodeError):
			if err_msg=="":
				self.logger.error("Fail parse response '%s'",response)
			return {}
