#!/bin/env python3
"""
Module to use [EMHASS](https://github.com/davidusb-geek/emhass) on OpenHEMS
"""

import os
import asyncio
import inspect
import concurrent.futures
import logging
import json
import sys
import math
from pathlib import Path
import importlib
# from importlib.metadata import version
import jinja2
from jinja2 import Environment, FileSystemLoader
from openhems.modules.util.configuration_manager import ConfigurationException
# from packaging.version import Version
PATH_ROOT = Path(__file__).parents[3]
PATH_EMHASS = PATH_ROOT / 'emhass/src/'
emhassModuleSpec = importlib.util.find_spec('emhass')
logger = logging.getLogger(__name__)

# pylint: disable=condition-evals-to-constant
if False and emhassModuleSpec is not None:
	# and Version(version('emhass'))>Version('0.9.0'):
	# As we can't get EMHASS version, we can't be sure, it's ok
	# TODO (Error codecov pipeline, fail import package metadata)
	print("module 'emhass' is installed on version ") # , version('emhass'))
else:
	print(os.listdir(PATH_EMHASS))
	print("module 'emhass' is not installed, Add it from source (",PATH_EMHASS,").")
	sys.path.append(str(PATH_EMHASS))

# pylint: disable=wrong-import-position, import-error, no-name-in-module
# Import here because when use local sources, we need first to set this folder in the path
# import emhass
import emhass.command_line as em
import emhass.utils as em_utils


def run_emhass(result):
	"""
	Since EMHASS 0.1x, many of its functions are coroutines (async def).
	OpenHEMS is synchronous, so wait for the result if it is a coroutine
	 (Still works with older EMHASS versions returning the value directly).
	"""
	if not inspect.isawaitable(result):
		return result
	async def _wait():
		return await result
	try:
		asyncio.get_running_loop()
	except RuntimeError: # No loop in this thread: usual case.
		return asyncio.run(_wait())
	# A loop is running in this thread : we can't block it, so use an other thread.
	with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
		return executor.submit(asyncio.run, _wait()).result()

class Deferrable:
	"""
	Custom class to simplify emhass module live modifications.
	"""
	power: float # Nominal power
	_duration: float # Duration in hours? (In emhass granularity)
	node = None
	startTimestep = 0
	endTimestep = 0
	constant = False
	start_penalty: float = 0.0
	as_semi_cont: bool = True

	def __init__(self, power:float, duration:float, node=None):
		self.power = power
		self._duration = duration
		self.node = node

	def get_duration(self):
		"""
		return: duration in seconds
		"""
		return self._duration
	def get_duration_in_hours(self):
		"""
		Return duration in Emhass prevision granularity
		"""
		# TODO granularity can be less or more than hour...
		return math.ceil(self._duration / 3600)
	def set_duration(self, duration):
		"""
		param: duration: in seconds
		"""
		self._duration = duration

class EmhassAdapter:
	"""
	Class to use easily EMHASS on OpenHEMS.
	"""
	def __init__(self, config_path:Path, data_path:Path,
			root_path:Path , associations_path:Path = None):
		self.logger = logging.getLogger(__name__)
		if associations_path is None:
			associations_path = root_path / 'data/associations.csv'
		if not os.path.exists(associations_path):
			self.logger.error("Can't find associations file on '%s'", associations_path)
			raise ConfigurationException(f"Can't find associations file on '{associations_path}'")
		self.logger.debug("EmhassAdapter(%s, %s, %s, %s)",
			config_path, data_path, root_path , associations_path)
		# self.configPath = configPath
		# self.dataPath = dataPath
		self.root_path = root_path
		# self.associationsPath = associationsPath
		self._emhass_conf = {
			'config_path' : str(config_path / 'config_emhass.yaml'),
			'data_path' : data_path,
			'root_path' : root_path,
			'associations_path' : associations_path
		}
		self._secrets_path = config_path / 'secrets_emhass.yaml'
		self.deferables = [] # List[Deferrable]
		self._params = {}
		self.initialyze_hemass()

	def initialyze_hemass(self):
		"""
		Initialyze HEMASS after defining paramters in __init__()
		"""
		# print("emhass_conf:",self._emhassConf)
		config_default_json = self.root_path / 'data/config_defaults.json'
		emhass_config = self._emhass_conf['config_path']
		self.logger.info("Load config_default.json : %s, emhass_config.yaml : %s",
			config_default_json, emhass_config)
		config = run_emhass(em_utils.build_config(self._emhass_conf, self.logger,\
			config_default_json, legacy_config_path=emhass_config))
		# print("config:",config)
		self.logger.info("Load emhass_secrets.yaml : %s", self._secrets_path)
		params_secrets = {}
		self._emhass_conf, built_secrets = run_emhass(em_utils.build_secrets(\
			self._emhass_conf, self.logger, secrets_path=str(self._secrets_path)))
		params_secrets.update(built_secrets)
		self._params = run_emhass(
			em_utils.build_params(self._emhass_conf, params_secrets, config, self.logger))

	def perform_optim(self, action_name:str = "dayahead-optim", costfun:str = "profit"):
		"""
		:return:  # pandas.core.frame.DataFrame
		"""
		self.logger.debug("EmhassAdapter.performOptim(%s, %s) for %s",
			action_name, costfun, str(self))
		# The deferrable loads are given as EMHASS runtime parameters : EMHASS then builds
		# its model for them. (Changing them in optim_conf afterwards is too late.)
		runtimeparams = json.dumps({
			'number_of_deferrable_loads': len(self.deferables),
			'nominal_power_of_deferrable_loads': [d.power for d in self.deferables],
			'operating_hours_of_each_deferrable_load': [
				d.get_duration_in_hours() for d in self.deferables],
			'start_timesteps_of_each_deferrable_load': [d.startTimestep for d in self.deferables],
			'end_timesteps_of_each_deferrable_load': [d.endTimestep for d in self.deferables],
			'set_deferrable_load_single_constant': [d.constant for d in self.deferables],
			'set_deferrable_startup_penalty': [d.start_penalty for d in self.deferables],
			'treat_deferrable_load_as_semi_cont': [d.as_semi_cont for d in self.deferables],
		})
		params = self._params if isinstance(self._params, str) else json.dumps(self._params)
		# print("params:",params)
		input_data_dict = run_emhass(em.set_input_data_dict(self._emhass_conf, costfun,
				params, runtimeparams, action_name, self.logger))

		assert not isinstance(input_data_dict, bool)
		if isinstance(input_data_dict, bool):
			return False

		# 'list_hp_periods': {
		#    'period_hp_1': [{'start': '02:54'}, {'end': '15:24'}],
		#    'period_hp_2': [{'start': '17:24'}, {'end': '20:24'}]
		#  } 'load_cost_hp': 0.1907, 'load_cost_hc': 0.1419, 'prod_sell_price': 0.065

		emhass_data = run_emhass(em.dayahead_forecast_optim(input_data_dict, self.logger))
		return emhass_data

	@staticmethod
	def generate_secret_config(configuration, emhass_secrets_path:Path):
		"""
		Generate configurations files from OpenHEMS configuration.
		Avoid to maintain multiple files with duplicated informations
		 (So possibly inconsistense and difficult error to resolv)
		"""
		url = configuration.get("api.url")
		if url.endswith("/api"):
			url = url[:-3]
		token = configuration.get("api.long_lived_token")
		tz = configuration.get("localization.timeZone")
		latitude = configuration.get("localization.latitude")
		longitude = configuration.get("localization.longitude")
		altitude = configuration.get("localization.altitude")
		with emhass_secrets_path.open('w', encoding="utf-8") as emhass_secrets_file:
			logger.info("Write EMHASS secret configuration on '%s'", emhass_secrets_path)
			emhass_secrets_file.write(f"""
# Auto-generated file by openhems.EmhassAdapter.generateSecretConfig()

hass_url: {url}
long_lived_token: {token}
time_zone: {tz}
Latitude: {latitude}
Longitude: {longitude}
Altitude: {altitude}
""")

	@staticmethod
	def generate_home_assistant_template_config(network, template_yaml_path:Path):
		"""
		Return Home-Assistant template.yaml file
		 fill according to openhems.yaml config.
		"""
		inout = ['(states("'+elem.current_power.get_name_id()+'") | float(0))'
			for elem in network.get_all("inout")]
		out = ['(states("'+elem.current_power.get_name_id()+'") | float(0))'
			for elem in network.get_all("out")]
		solarpanel = ['(states("'+elem.current_power.get_name_id()+'") | float(0))'
			for elem in network.get_all("solarpanel")]
		if len(inout)==0 or len(out)==0 or len(solarpanel)==0:
			logger.error("Emhass optimization need %s configuration.",
				"inout" if len(inout)==0 else
				"out" if len(out)==0 else
				"solarpanel" if len(solarpanel)==0 else "")
			return False
		var_load = " + ".join(inout) + " - "+ " - ".join(out)
		var_pv = " + ".join(solarpanel)
		with template_yaml_path.open('w', encoding="utf-8") as file:
			logger.info("Write home-Assistant template configuration on '%s'", template_yaml_path)
			file.write(f"""
# Auto-generated file by openhems.EmhassAdapter.generateHomeAssistantTemplateConfig()
  - sensor:
    - unique_id: sensor.emhass_photovoltaic_power_produced
      name: "EMHASS - Photovoltaic power-produced"
      state: '{{ {var_pv} }}'
      unit_of_measurement: "Watt"
      device_class: energy
  - sensor:
    - unique_id: sensor.emhass_household_power_consumption
      name: "EMHASS - Household power consumption"
      state: '{{ {var_load} }}'
      unit_of_measurement: "Watt"
      device_class: energy
""")
			return True
		return False

	@staticmethod
	def get_yaml_list(elems, caller=None, indent="  "):
		"""
		Convert a Python list to a YAML one
		"""
		if caller is not None:
			elems = [str(caller(elem).get_value()) for elem in elems]
		if len(elems)==0:
			return ""
		init = "\n"+indent+"- "
		return init+(init.join(elems))

	@staticmethod
	def get_yaml_conf_offpeak_hours(network):
		"""
		Return YAML configuration for Emhass off-peak hours.
		"""
		datas = {}
		# The peak-price/offpeak-price is approximative
		# isn't exact because we can have many different price during the day.
		for elem in network.get_all("publicpowergrid"):
			contract = elem.get_contract()
			ranges = contract.get_off_peak_hours_ranges()
			peak_price = contract.get_peak_price()
			list_hp_periods = ""
			i = 1
			for r in ranges:
				start = repr(r[0])
				end = repr(r[1])
				list_hp_periods += f"""\n  - period_hp_{i}:
    - start: '{start}'
    - end: '{end}'
"""
				i+=1
			if list_hp_periods == "":
				list_hp_periods = "[]"
			datas["list_hp_periods"] = list_hp_periods
			datas["load_cost_hp"] = peak_price
			datas["load_cost_hc"] = contract.get_off_peak_price()
		return datas

	@staticmethod
	def get_yaml_conf_battery(network):
		"""
		Extract usefull informations from openhems.yaml configuration
		 for configuring EMHASS Battery fields
		Return: Dict of varname=>String to felle configuration file.
		"""
		datas = {}
		# Feel battery fields
		max_power_out = 0
		max_power_in = 0
		efficiency_in = 0
		efficiency_out = 0
		capacity = 0
		low_level = 0
		high_level = 0
		target_level = 0
		for elem in network.get_all("battery"):
			max_power_out += elem.get_max_power()
			max_power_in += elem.get_min_power()
			capa += elem.capacity
			efficiency_in += elem.efficiency_in * capa
			efficiency_out += elem.efficiency_out * capa
			capacity += capa
			low_level += elem.low_level * capa
			high_level += elem.high_level * capa
			target_level += elem.target_level * capa
		datas['set_use_battery'] = max_power_out>0 and capacity>0
		if capacity>0:
			datas['Pd_max'] = max_power_out
			datas['Pc_max'] = max_power_in
			datas['eta_disch'] = efficiency_in / capacity
			datas['eta_ch'] = efficiency_out / capacity
			datas['Enom'] = capacity
			datas['SOCmin'] = low_level / capacity
			datas['SOCmax'] = high_level / capacity
			datas['SOCtarget'] = target_level / capacity
		return datas

	@staticmethod
	def get_emhass_datas(configuration_emhass, network, use_template_var=False):
		"""
		Extract usefull informations from openhems.yaml configuration
		 for configuring EMHASS
		Return: Dict of varname=>String to felle configuration file.
		"""
		datas = configuration_emhass
		# P_from_grid_max / P_to_grid_max
		datas['P_from_grid_max'] = network.get_max_power_production("publicpowergrid")
		datas['P_to_grid_max'] = network.get_min_power("publicpowergrid")
		elems = network.get_all("inout")
		zero_relacement_vars = [
			'sensor.emhass_photovoltaic_power_produced',
			'sensor.emhass_household_power_consumption'
		] + [elem.get_feeder("currentPower").get_name_id() for elem in elems]
		datas['var_replace_zero'] = EmhassAdapter.get_yaml_list(zero_relacement_vars)
		elems = network.get_all("solarpanel")
		interpret_vars = [
			'sensor.emhass_photovoltaic_power_produced'
		] + [elem.get_feeder("currentPower").get_name_id() for elem in elems]
		datas['var_interp'] = EmhassAdapter.get_yaml_list(interpret_vars)

		# Feel solarpanel fields
		elems = network.get_all("solarpanel")
		datas['module_model'] = EmhassAdapter.get_yaml_list(elems, lambda x:
			x.module_model)
		datas['inverter_model'] = EmhassAdapter.get_yaml_list(elems, lambda x:
			x.inverter_model)
		datas['surface_tilt'] = EmhassAdapter.get_yaml_list(elems, lambda x:
			x.tilt)
		datas['surface_azimuth'] = EmhassAdapter.get_yaml_list(elems, lambda x:
			x.azimuth)
		datas['modules_per_string'] = EmhassAdapter.get_yaml_list(elems, lambda x:
			x.modules_per_string)
		datas['strings_per_inverter'] = EmhassAdapter.get_yaml_list(elems, lambda x:
			x.strings_per_inverter)
		if use_template_var:
			var_pv = "sensor.emhass_photovoltaic_power_produced"
			var_load = "sensor.emhass_household_power_consumption"
		else:
			for elem in network.get_all("solarpanel"):
				var_pv = elem.get_feeder("currentPower").get_name_id()
			for elem in network.get_all("inout"):
				var_load = elem.get_feeder("currentPower").get_name_id()
		datas['emhass_photovoltaic_power_produced'] =var_pv
		datas['emhass_household_power_consumption'] =var_load

		datas = datas \
			|EmhassAdapter.get_yaml_conf_battery(network) \
			|EmhassAdapter.get_yaml_conf_offpeak_hours(network)
		# print("Datas:",datas)
		return datas

	@staticmethod
	def generate_yaml_config(configuration_emhass, network, emhass_config_path:Path,
			use_template_var=False):
		"""
		Generate Emhass YAML config file : config_emhass.yaml from openhems.yaml
		"""
		template_dir_path = str(Path(__file__).parents[0] / "data/")
		template_name = "config_emhass.jinja2.yaml"
		environment = Environment(loader=FileSystemLoader(template_dir_path))
		datas = EmhassAdapter.get_emhass_datas(configuration_emhass, network, use_template_var)
		try:
			template = environment.get_template(template_name)
			content = template.render(
				datas,
				max_score=100,
				test_name="toto"
			)
			with emhass_config_path.open('w', encoding="utf-8") as emhass_file:
				logger.info("Write EMHASS configuration on '%s'", emhass_config_path)
				emhass_file.write("# Auto-generated file by openhems.EmhassAdapter.generateYamlConfig()")
				emhass_file.write(content)
				return True
		except jinja2.exceptions.TemplateNotFound:
			logger.error(
				"Fail write EMHASS configuration on '%s : TemplateNotFound(%s/%s)",
				emhass_config_path, template_dir_path, template_name
			)
		return False

	@staticmethod
	def create_from_open_hems(configuration_global=None, configuration_emhass:dict=None, network=None):
		"""
		Create EmhassAdapter with parameters for standard OpenHEMS installations
		"""
		# Do not log configurationGlobal: it contains the Home-Assistant token.
		logger.debug("createFromOpenHEMS(%s)", configuration_emhass)
		data_path = Path("/tmp/emhass_data")
		if not os.path.exists(data_path):
			os.mkdir(data_path)
		if configuration_global is not None:
			EmhassAdapter.generate_secret_config(
				configuration_global,
				data_path / "secrets_emhass.yaml"
			)
		else:
			logger.warning(
				"Can't generate EMHASS secrets due to missing configuration params."
			)
		if configuration_emhass is not None:
			if network is not None:
				use_template_var=False # It would be better set to True
				# but need to update Home-Assistant configurations... too complex.
				if use_template_var:
					EmhassAdapter.generate_home_assistant_template_config(
						network,
						data_path / "template.yaml"
					)
				EmhassAdapter.generate_yaml_config(
					configuration_emhass, network,
					data_path / "config_emhass.yaml",
					use_template_var=use_template_var
				)
			else:
				logger.warning(
					"Can't generate EMHASS configuration due to missing network param."
				)
		else:
			logger.warning(
				"Can't generate EMHASS secrets due to missing EMHASS configuration params."
			)
		root_path = PATH_EMHASS / "emhass"
		return EmhassAdapter(data_path, data_path, root_path)

	@staticmethod
	def create_for_docker():
		"""
		Create EmhassAdapter with parameters
		 for standard Docker installation (davidusb/emhass-docker-standalone)
		"""
		root_path = Path("/app")
		data_path = root_path / "data"
		return EmhassAdapter(root_path, data_path, root_path)
