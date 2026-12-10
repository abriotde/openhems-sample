#!/usr/bin/env python3
"""
This HomeStateUpdater is based on Domoticz software.
It access to this by the JSON API using URL and user/password (or access token).
Doc : https://wiki.domoticz.com/Domoticz_API/JSON_URL%27s

In the configuration, a device is referenced by it's name (exp: "Water heater")
 or by it's index (exp: "idx:12"). Any other value is considered as a constant.
Need Domoticz 2023.2 or newer.
"""

import json
import requests
from openhems.modules.network import HomeStateUpdaterException
from openhems.modules.util.cast_utility import CastUtililty, CastException
from openhems.modules.util.configuration_manager import ConfigurationManager, ConfigurationException
from openhems.modules.network.driver.polling_api import PollingAPI

# Commands used by notify() : Do not notify their errors (infinite loop).
NOTIFY_COMMANDS = ["sendnotification", "addlogmessage"]

class DomoticzAPI(PollingAPI):
	"""
	This HomeStateUpdater is based on Domoticz software.
	It access to this by the JSON API using URL and user/password (or access token).
	"""
	SOFTWARE = "Domoticz"

	def __init__(self, conf:ConfigurationManager) -> None:
		super().__init__(conf)
		url = conf.get("api.url").rstrip("/")
		self.apiUrl = url.removesuffix("/json.htm") + "/json.htm"
		# Without user/password nor token, Domoticz must trust our network.
		self.username = conf.get("api.username")
		self.password = conf.get("api.password")
		self.token = conf.get("api.long_lived_token")
		self.devices = {} # idx => device
		self.names = {} # name => list of idx

	def initNetwork(self, network):
		"""
		Get all devices known by Domoticz
		"""
		self.devices = self._fetchAll()
		self.names = {}
		for idx, device in self.devices.items():
			self.names.setdefault(device.get("Name"), []).append(idx)
		self.network = network

	def _fetchAll(self) -> dict:
		"""
		Return all used devices, indexed by idx.
		"""
		response = self.callAPI("getdevices",
			{"filter": "all", "used": "true", "displayhidden": "1"})
		if response.get("status") != "OK":
			raise ConfigurationException(
				"Fail get devices of Domoticz. "
				"Check the Domoticz server is up and check 'Api' tab's parameters."
			)
		return {str(device["idx"]): device for device in response.get("result", [])}

	def _find(self, nameid):
		"""
		Return the idx of a device from it's name or "idx:<number>".
		Return None if there is no such device.
		"""
		if nameid.startswith("idx:"):
			idx = nameid[len("idx:"):].strip()
			if idx not in self.devices:
				raise ConfigurationException(f"No used Domoticz device with '{nameid}'.")
			return idx
		matches = self.names.get(nameid, [])
		if len(matches)>1:
			# Never guess : we could switch the wrong device.
			raise ConfigurationException(
				f"Many Domoticz devices are named '{nameid}', use one of : "
				+", ".join("idx:"+idx for idx in matches))
		return matches[0] if matches else None

	def _fetchOne(self, deviceId):
		response = self.callAPI("getdevices", {"rid": deviceId})
		if response.get("status") == "OK" and response.get("result"):
			return response["result"][0]
		return None

	def _readValue(self, device, typename):
		"""
		Extract from a Domoticz device the value according to the expected type.
		Domoticz return values with units, and not always on the same key.
		"""
		# Switches are never considered in timeout by Domoticz
		if device.get("HaveTimeout"):
			raise CastException("'unavailable' (sensor timeout)", CastException.UNAVAILABLE)
		data = device.get("Data")
		if typename=="bool":
			state = str(device.get("Status", data))
			if state.lower().startswith("set level"): # Dimmer which is on
				return True
			return CastUtililty.toTypeBool(state)
		if typename not in ["int", "float"]:
			return CastUtililty.toType(typename, data)
		usage = str(device.get("Usage", ""))
		if usage=="Invalid":
			raise CastException("'unavailable' (invalid usage)", CastException.UNAVAILABLE)
		if usage.endswith("Watt"):
			# Instant power: For energy meters, "Data" is the total energy.
			# P1 Smart Meter also give the power returned to the grid.
			value = (self._toNumber(usage)
				- self._toNumber(device.get("UsageDeliv", "0")))
		elif "Temp" in device:
			value = self._toNumber(device["Temp"])
		else:
			value = self._toNumber(data)
		return CastUtililty.toType(typename, value)

	def listComponents(self):
		"""
		Return Domoticz devices names list (Used by the configuration assistant).
		Homonyms are returned as "idx:<number>".
		"""
		devices = self._fetchAll()
		names = [device.get("Name") for device in devices.values()]
		return [
			device.get("Name") if names.count(device.get("Name"))==1 else "idx:"+idx
			for idx, device in devices.items()
		]

	def _sendSwitch(self, nameid, isOn):
		order = "On" if isOn else "Off"
		response = self.callAPI("switchlight",
			{"idx": self._find(nameid), "switchcmd": order})
		if response.get("status") != "OK":
			self.logger.warning("Fail to switch %s '%s' : %s",
				order, nameid, response.get("message", ""))
			return False
		return True

	def notify(self, message):
		"""
		Send a notification to Domoticz. The end-user will see it.
		"""
		title = "Notification from OpenHEMS."
		try:
			# Always visible on Domoticz log.
			self.callAPI("addlogmessage", {"message": title+" "+message})
			# Sent to notification systems enabled on Domoticz (mail, mobile...)
			self.callAPI("sendnotification", {"subject": title, "body": message})
		except HomeStateUpdaterException as e:
			self.logger.error("Fail to notify : %s", e.message)

	def getValue(self, entityId, key="Data"):
		"""
		Return a raw device attribute from its name or "idx:<number>"
		"""
		return self._getDevice(entityId).get(key, None)

	def callAPI(self, command: str, params:dict=None) -> dict:
		"""
		Call Domoticz JSON API. Return {} if it fail.
		"""
		params = {"type": "command", "param": command, **(params or {})}
		headers = {}
		auth = None
		if self.username:
			auth = (self.username, self.password or "")
		elif self.token:
			headers["Authorization"] = "Bearer " + self.token
		self.logger.debug("callAPI(%s)", params)
		try:
			response = requests.get(self.apiUrl, params=params,
				headers=headers, auth=auth, timeout=5 if command=="getdevices" else 15)
		except (requests.exceptions.ReadTimeout,
				requests.exceptions.ConnectTimeout,
				requests.exceptions.ConnectionError) as error:
			msg = ("Unable to access Domoticz instance, check URL "
				f": {self.apiUrl} ({command}) : {error}")
			self.logger.error(msg)
			raise HomeStateUpdaterException(msg) from error
		if response.status_code!=200:
			errCodeMsg = {
				401 : "Unable to access Domoticz instance, check username/password or token",
				403 : "Access forbidden by Domoticz, check the rights of the user",
				404 : "Invalid URL"
			}
			errMsg = errCodeMsg.get(response.status_code, "Request Get Error")
			errMsg = f"{errMsg} ({self.apiUrl}, {command}) : status_code={response.status_code}"
			self.logger.error(errMsg)
			self._slowDown()
			if command not in NOTIFY_COMMANDS:
				self.notify("Error callAPI() : "+errMsg)
			return {}
		self._speedUp()
		try:  # Sometimes when there are connection problems we need to catch empty retrieved json
			return response.json()
		except (json.decoder.JSONDecodeError, requests.exceptions.JSONDecodeError):
			self.logger.error("Fail parse response '%s'", response)
			return {}
