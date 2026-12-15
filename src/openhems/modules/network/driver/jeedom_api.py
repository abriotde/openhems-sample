#!/usr/bin/env python3
"""
This HomeStateUpdater is based on Jeedom software.
It access to this by the JSON-RPC API using URL and API key.
Doc : https://doc.jeedom.com/fr_FR/core/4.2/jsonrpc_api

In Jeedom, values are "info" commands and orders are "action" commands.
In the configuration, a value is an "info" command referenced by it's name
 "[Object][Equipment][Command]" (exp: "#[Kitchen][Plug][State]#")
 or by it's id (exp: "cmd:12" or "#12#"). Any other value is considered as a constant.
To switch on/off, we use the "action" commands linked to the state command.
"""

import json
import requests
from openhems.modules.network import HomeStateUpdater, HomeStateUpdaterException
from openhems.modules.util.cast_utility import CastUtililty, CastException
from openhems.modules.util.configuration_manager import ConfigurationManager, ConfigurationException

# Name used by Jeedom for equipments without object.
NO_OBJECT = "Aucun"

class JeedomAPI(HomeStateUpdater):
	"""
	This HomeStateUpdater is based on Jeedom (or Nextdom) software.
	It access to this by the JSON-RPC API using URL and API key.
	"""
	SOFTWARE = "Jeedom"
	VALUE_KEY = "currentValue"

	def __init__(self, conf:ConfigurationManager) -> None:
		super().__init__(conf)
		url = conf.get("api.url").rstrip("/")
		self.api_url = url.removesuffix("/core/api/jeeApi.php") + "/core/api/jeeApi.php"
		self.api_key = conf.get("api.long_lived_token")
		self.commands = {} # id => command
		self.names = {} # "[Object][Equipment][Command]" => list of id
		self.human_names = {} # id => "[Object][Equipment][Command]"

	def init_network(self, network):
		"""
		Get all commands known by Jeedom
		"""
		self.commands = self._fetch_all()
		objects = {str(e["id"]): e["name"] for e in self._call_list("jeeObject::all")}
		equipments = {}
		for e in self._call_list("eqLogic::all"):
			object_name = objects.get(str(e.get("object_id")), NO_OBJECT)
			equipments[str(e["id"])] = f"[{object_name}][{e['name']}]"
		self.names = {}
		self.human_names = {}
		for cmd_id, cmd in self.commands.items():
			if cmd["type"]=="info":
				name = equipments.get(str(cmd.get("eqLogic_id")), "") + f"[{cmd['name']}]"
				self.human_names[cmd_id] = name
				self.names.setdefault(name, []).append(cmd_id)
		self.network = network

	def _call_list(self, method:str) -> list:
		"""
		Call a method which should return a list. Raise ConfigurationException if it fail.
		"""
		result = self.call_api(method).get("result")
		if not isinstance(result, list):
			raise ConfigurationException(
				f"Fail call '{method}' on Jeedom. "
				"Check the Jeedom server is up and check 'Api' tab's parameters."
			)
		return result

	def _fetch_all(self) -> dict:
		return {str(cmd["id"]): cmd for cmd in self._call_list("cmd::all")}

	def _fetch_one(self, device_id):
		return self.call_api("cmd::byId", {"id": device_id}).get("result")

	def _find(self, nameid):
		value = nameid.strip()
		cmd_id = None
		if value.startswith("cmd:"):
			cmd_id = value[len("cmd:"):].strip()
		elif len(value)>2 and value[0]=="#" and value[-1]=="#":
			value = value[1:-1]
			if value.isdigit():
				cmd_id = value
		if cmd_id is not None:
			if cmd_id not in self.human_names:
				raise ConfigurationException(f"No Jeedom info command '{nameid}'.")
			return cmd_id
		matches = self.names.get(value, [])
		if len(matches)>1:
			# Never guess : we could switch the wrong device.
			raise ConfigurationException(
				f"Many Jeedom commands are named '{nameid}', use one of : "
				+", ".join("cmd:"+i for i in matches))
		return matches[0] if matches else None

	def _read_value(self, device, typename):
		value = device.get("currentValue")
		if value is None or value=="":
			raise CastException("'unavailable' (no value)", CastException.UNAVAILABLE)
		if typename=="bool":
			if isinstance(value, str):
				try:
					return self._to_number(value)>0
				except CastException:
					return CastUtililty.to_type_bool(value)
			return value>0
		if typename in ["int", "float"]:
			return CastUtililty.to_type(typename, self._to_number(value))
		return CastUtililty.to_type(typename, value)

	def _get_action(self, state_id:str, order:str):
		"""
		Return the id of the "action" command to set order ("on"/"off") on a state command.
		We use only actions linked to the state: never guess, to not switch the wrong device.
		"""
		linked = [
			(cmd_id, cmd) for cmd_id, cmd in self.commands.items()
			if cmd["type"]=="action" and str(cmd.get("value") or "").strip("#")==state_id
		]
		# First on "generic type" (exp: ENERGY_ON, LIGHT_ON), else on name.
		matches = [i for i, c in linked
			if str(c.get("generic_type") or "").endswith("_"+order.upper())]
		if not matches:
			matches = [i for i, c in linked if order in (
				str(c.get("name")).lower(), str(c.get("logicalId")).lower())]
		if len(matches)!=1:
			raise ConfigurationException(
				f"Jeedom command '{self.human_names.get(state_id, state_id)}' need exactly one "
				f"linked action '{order}', found {len(matches)}. Check the 'generic type' "
				"of the actions and their link to the state command.")
		return matches[0]

	def _check_switch(self, device_id, nameid):
		del nameid
		for order in ["on", "off"]:
			self._get_action(device_id, order)

	def _send_switch(self, nameid, is_on):
		order = "on" if is_on else "off"
		try:
			action_id = self._get_action(self._find(nameid), order)
		except ConfigurationException as e:
			self.logger.error(e.message)
			return False
		response = self.call_api("cmd::execCmd", {"id": action_id})
		if "result" not in response:
			self.logger.warning("Fail to switch %s '%s'.", order, nameid)
			return False
		return True

	def list_components(self):
		"""
		Return Jeedom info commands list (Used by the configuration assistant).
		Homonyms are returned as "cmd:<id>".
		"""
		return [
			name if len(self.names[name])==1 else "cmd:"+cmd_id
			for cmd_id, name in self.human_names.items()
		]

	def notify(self, message):
		"""
		Add a message on Jeedom message center. The end-user will see it.
		"""
		try:
			self.call_api("message::add", {"type": "openhems", "message": message})
		except HomeStateUpdaterException as e:
			self.logger.error("Fail to notify : %s", e.message)

	def call_api(self, method: str, params:dict=None) -> dict:
		"""
		Call Jeedom JSON-RPC API. Return the response with "result" key, or {} if it fail.
		"""
		self.logger.debug("callAPI(%s, %s)", method, params) # Before adding the secret API key
		data = {
			"jsonrpc": "2.0", "id": 1, "method": method,
			"params": {"apikey": self.api_key, **(params or {})}
		}
		try:
			response = requests.post(self.api_url, json=data,
				timeout=15 if method=="cmd::execCmd" else 5)
		except (requests.exceptions.ReadTimeout,
				requests.exceptions.ConnectTimeout,
				requests.exceptions.ConnectionError) as error:
			msg = ("Unable to access Jeedom instance, check URL "
				f": {self.api_url} ({method}) : {error}")
			self.logger.error(msg)
			raise HomeStateUpdaterException(msg) from error
		try:
			content = response.json()
		except (json.decoder.JSONDecodeError, requests.exceptions.JSONDecodeError):
			content = {}
		if response.status_code==200 and "result" in content:
			self._speed_up()
			return content
		error = content.get("error", {}).get("message", "Invalid response")
		err_msg = (f"Error on Jeedom ({self.api_url}, {method}) : "
			f"status_code={response.status_code} : {error}")
		self.logger.error(err_msg)
		self._slow_down()
		if method!="message::add": # To avoid infinite loop : It's used by notify()
			self.notify("Error callAPI() : "+err_msg)
		return {}
