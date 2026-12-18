"""
Usefull generic configuration manager.
Let allow get configuration by key, init with a default value.
"""

import os
from pathlib import Path
import datetime
import shutil
import logging
import traceback
import yaml
from yaml.scanner import ScannerError
from openhems.modules.util.cast_utility import CastUtililty, CastException
from openhems.modules.util.error import OpenHEMSException

root_path = Path(__file__).parents[2]

class ConfigurationException(OpenHEMSException):
	"""
	Custom Configuration exception.
	"""
	def __init__(self, message, default_value=''):
		self.message = message
		self.default_value = default_value

class ConfigurationManager():
	"""
	Usefull generic configuration manager.
	Let allow get configuration by key.
	1. init with a default value.
	2. Overload with user defined configuration value (If key defined as default)
	3. get the value by key/value dict
	"""
	DEFAULT_PATH = root_path / "data/openhems_default.yaml"
	HOOKS = { # Those key are list of class-types following model define in key "default."+hook.
		"network.nodes": "node",
		"server.strategies": "strategy"
	}
	_instance = None
	def __init__(self, logger=None, default_path=None, pathlist=None):
		# print("ConfigurationManager(",[defaultPath] + ppathlist,")")
		if logger is None:
			logger = logging.getLogger(__name__)
		self.logger = logger
		self._conf = {}
		self._cache = {}
		if default_path  is None:
			default_path = self.DEFAULT_PATH
		if pathlist is None:
			pathlist = []
		self.filepaths = []
		for f in [default_path] + pathlist:
			self.add_yaml_config(f, True)

	#pylint: disable=too-many-branches
	def _complete_from_model_cb(self, configuration, model, base_key="", except_keys=None):
		"""
		Check if val match recursively to a model wich is an object,
			if not complete with default value.
		"""
		if model is None:
			return configuration
		if except_keys is None:
			except_keys=[]
		for key, s_model in model.items():
			if key in except_keys:
				continue
			value = configuration.get(key)
			default_value = value
			if value is None:
				if isinstance(s_model, (float, int, list, str)):
					default_value = s_model
					self.logger.debug(
						"ConfigurationManager._completeFromModelCB() : set configuration[%s] = %s",
						base_key+"."+key, default_value)
				elif s_model is None:
					default_value = None
				else:
					default_value = self._complete_from_model({}, s_model, base_key+"."+key)
			else:
				classname = s_model.__class__.__name__
				if s_model is None: # Case model not define default value.
					default_value = value
				elif classname in ["int", "float", "bool", "str", "list"]:
					try:
						value = CastUtililty.to_type(classname, value)
					except CastException as e:
						self.logger.error("Fail to cast %s to type %s : '%s",
						value, s_model.__class__.__name__, e.message)
				elif classname=="dict":
					default_value = self._complete_from_model(value, s_model, base_key+'.'+key)
				else:
					self.logger.error(
						"ConfigurationManager._completeFromModelCB() : Unknown type '%s' for key='%s' : %s.",
						classname, key, model)
				if default_value!=value:
					self.logger.debug(
						"ConfigurationManager._completeFromModelCB() : change configuration[%s] = %s to %s",
						base_key+"."+key, value, default_value)
			configuration[key] = default_value
		return configuration

	def _complete_from_model(self, configuration, model, base_key=""):
		"""
		Check if val correspond to a model,
			if not complete with default value.
			The model an be an object representing a choice between classes or a real dict of key/value.
		"""
		select_keys = { # Keys where we have object as a select choice beetwen classes.
			"": True,
			".publicpowergrid.contract": True
		}
		if select_keys.get(base_key.lower()) is None: # Case iterate over object.
			configuration = self._complete_from_model_cb(configuration, model, base_key)
		else:
			classname = configuration.get("class")
			if classname is None:
				myid = configuration.get('id','')
				msg = f"No 'class' defined for id='{myid}' key={base_key}."
				self.logger.error(msg)
				raise ConfigurationException(msg)
			my_model = model.get(classname.lower())
			if my_model is None:
				myid = configuration.get('id','')
				msg = f"Class='{classname}' not defined for id='{myid}' key={base_key}."
				self.logger.error(msg)
				raise ConfigurationException(msg)
			configuration = self._complete_from_model_cb(
				configuration, my_model, base_key+"."+classname, ["class"])
		return configuration

	def complete_with_defaults(self):
		"""
		Check if all hooks are correctly defined.
		"""
		for key, hook in self.HOOKS.items():
			model = self.get("default."+hook, deepSearch=True, as_tree=True)
			vals = self.get(key)
			if vals is None:
				msg = "Hook '"+key+"' is not defined in configuration."
				self.logger.error(msg)
				raise ConfigurationException(msg)
			if isinstance(vals, list):
				vals2 = []
				change = False
				for conf in vals:
					conf2 = self._complete_from_model(conf, model)
					if conf2 is not None:
						vals2.append(conf2)
						if conf!=conf2:
							change = True
							self.logger.debug(
								"Change configuration[%s][x] = %s to %s",
						 		key, conf, conf2)
				if change:
					self.add(key, vals2)

	def _load(self, dict_config, init=False, prekey=''):
		"""
		Add configuration from recursive dictionary.
		"""
		if dict_config is not None:
			# print("_load(",dictConfig,")")
			for key, value in dict_config.items():
				# print("> ",key," => ", value)
				self.add(key, value, init, prekey)

	def load_yaml_configuration(self, yaml_conf_filepath:str):
		"""
		Load YAML configuration
		 - over load it with a secret file if exists.
		 - complete with default values.
		Return a "Configurator"
		"""
		# print("Load YAML configuration from '",yamlConfFilepath,"'")
		path = Path(yaml_conf_filepath)
		self.add_yaml_config(path)
		if path.suffix!="":
			# print("Suffix:", path.suffix)
			secret_path = str(yaml_conf_filepath).replace(path.suffix, ".secret"+path.suffix)
			path = Path(secret_path)
			if path.is_file():
				# print("Over load YAML configuration with '",str(path),"'")
				self.add_yaml_config(path)
			else: print("No '",str(path),"'")
		self.complete_with_defaults()
		return self

	def get_main_yaml_conf_filepath(self):
		"""
		Return the last YAML configuration file path. We consder it as the "main".
		"""
		for i in reversed(range(len(self.filepaths))):
			filepath = self.filepaths[i]
			if filepath in [self.filepaths[0], self.DEFAULT_PATH]:
				# For security, do not touch default values.
				return None
			if 0>filepath.name.find(".secret."):
				return filepath
		return None

	def add_yaml_config(self, yaml_config, init=False):
		"""
		Add configuration from yaml file path.
		"""
		# print("addYamlConfig(",yamlConfig,")")
		try:
			dict_config = self.get_raw_yaml_config(yaml_config)
		except ScannerError as e:
			msg = (f"Parsing error on '{yaml_config}' impossible to load."
				" Ignore it witch have big consequences on behaviour. "+str(e))
			self.logger.error(msg)
			raise ConfigurationException(msg) from e
		if dict_config is not None:
			self._load(dict_config, init)
		self._cache = {}
		if isinstance(yaml_config, str):
			yaml_config = Path(yaml_config)
		abs_path = yaml_config.resolve()
		self.filepaths.append(abs_path)
		# print(self._conf)

	def add(self, key, value, init=False, prekey=''):
		"""
		Force a new value for a key.
		"""
		k = prekey+key
		if isinstance(value, dict):
			self._load(value, init, k+'.')
		else:
			if not init and not k in self._conf:
				msg = "key='"+k+"' is not valid in "+str(sorted(self._conf))+"." # Keys only: values contain secrets
				self.logger.error(msg)
				raise ConfigurationException(msg)
			# self.logger.debug("Configuration[%s] = %s", k, value)
			self._conf[k] = value
		self._cache = {}

	@staticmethod
	def to_tree(a_dict):
		"""
		Convert a flat dict {"key0.key1": "val"} to a tree dict (with sub-dict : {"key0":{"key1":"val"}}
		"""
		sorted_list = sorted(a_dict.items())
		ret_value = {}
		prev_keys = []
		prev_dicts = [ret_value]
		for long_key, my_value in (sorted_list):
			my_keys = long_key.split(".")
			for i,k in enumerate(my_keys):
				if i>=len(prev_keys):
					prev_keys.append(k)
				elif prev_keys[i]!=k:
					prev_keys[i] = k
				my_s_dict = prev_dicts[i].get(k, {})
				if i+1>=len(prev_dicts):
					prev_dicts.append(my_s_dict)
				else:
					prev_dicts[i+1] = my_s_dict
			i = len(my_keys)-1
			value = my_value
			for k in reversed(my_keys):
				prev_dicts[i][k] = value
				value = prev_dicts[i]
				i -= 1
		return ret_value

	def _get_dict(self, key, as_tree):
		"""
		Return a dict of all sub-keys.
		"""
		if key in self._cache:
			value = self._cache[key]
		else:
			if key=="":
				value = self._conf
			else:
				key_start = key+'.'
				value = {}
				l = len(key_start)
				for k, v in self._conf.items():
					if k==key or k.startswith(key_start):
						new_key = k[l:]
						value[new_key] = v
			self._cache[key] = value
		if as_tree:
			value = self.to_tree(value)
		return value

	def get(self, key, expected_type=None, *, default_value=None, deepSearch=False, as_tree=False):
		"""
		Return value for this key.
		Return None if the key is unknown.
		If deepSearch, we return a dict of all sub-keys.
			NB: It would be better to return a sub-ConfigurationManager...
		"""
		val = self._conf.get(key, default_value)
		if val is None:
			if deepSearch:
				val = self._get_dict(key, as_tree)
				if len(val)==0:
					val = None
			else:
				val = default_value
		elif isinstance(val, str) and val=="None":
			val = default_value
		elif expected_type is not None:
			val = CastUtililty.to_type(expected_type, val)
		return val

	def get_raw_yaml_config(self, path=None):
		"""
		Function to get Raw (Configuration as dict of dict, instead of simple keys)
		 YAML default configuration. 
		"""
		if path is None:
			path = self.filepaths[0]
		if isinstance(path, str):
			path = Path(path)
		# It's not a good solution, but a try for HA addon
		if len(path.parents)>=0 and not path.parents[0].exists():
			next(iter(path.parents)).mkdir(parents=True, exist_ok=True)
		if not path.exists():
			path.touch()
		with path.open('r', encoding="utf-8") as yamlfile:
			# print("getRawYamlConfig((",path,")")
			return yaml.load(yamlfile, Loader=yaml.FullLoader)

	@staticmethod
	def set_yaml_config_key(yaml_config, keys, my_value):
		"""
		Set a value for a key in a YAML config with:
		yamlConfig: YAML config as a recursiv dict.
		keys: a list of keys : "a.b.c" = ["key","subkey","subsubkey"] wich is a ConfigurationManager key
		"""
		# print("setYamlConfigKey(",yamlConfig,", ",keys,", ",myValue,")")
		elem = yaml_config
		l = len(keys)-1
		for i,k in enumerate(keys):
			if i==l:
				elem[k] = my_value
			else:
				v = elem.get(k)
				if v is None:
					v = {}
					elem[k] = v
				elem = v
		return yaml_config

	def retrieve_yaml_config(self, full=False):
		"""
		Retrieve what should be the YAML config to get that configuration.
		Substract values to default Values from .
		"""
		default_config = self.get_raw_yaml_config()
		yaml_config = {}
		it = iter(default_config.keys())
		iterators = [it] # List of current dictionnary'iterators examined
		# Iterate over a tree
		keys = [] # List of current "path"
		dicts = [default_config] # List of current dictionnary examined
		# NB: (If we lost dicts, we lost iterators)
		while len(iterators)>0:
			depth = len(iterators)-1
			it = iterators[depth]
			try:
				key = next(it)
				dictio = dicts[depth]
				globalkey = ((".".join(keys))+"." if len(keys)>0 else  "") + key
				value = dictio[key]
				if isinstance(value, dict):
					keys.append(key)
					iterators.append(iter(value.keys()))
					dicts.append(value)
				else:
					my_value = self.get(globalkey)
					# print("globalkey:", globalkey, "; DefaultValue:",
					# 	value, "; MyValue:", myValue)
					if full or my_value!=value:
						keys.append(key)
						yaml_config = self.set_yaml_config_key(yaml_config, keys, my_value)
						keys.pop()
			except StopIteration:
				iterators.pop()
				if len(keys)>0:
					keys.pop()
				dicts.pop()
		# print("Config: ", yamlConfig)
		return yaml_config
	def save(self, yaml_conf_filepath):
		"""
		Save the current configuration in a Yaml file.
		"""
		dict_values = self.retrieve_yaml_config()
		if dict_values is None:
			return
		now = datetime.datetime.now()
		if isinstance(yaml_conf_filepath, str):
			yaml_conf_filepath = Path(yaml_conf_filepath)
		if yaml_conf_filepath.exists():
			backup_file = str(yaml_conf_filepath) + ("."+now.strftime("%Y%m%d%H%M%S"))
			os.rename(yaml_conf_filepath, backup_file)
		try:
			with open(yaml_conf_filepath, 'w', encoding="utf-8") as outfile:
				yaml.dump(dict_values, outfile, default_flow_style=False)
		except (OSError, yaml.YAMLError):
			self.logger.error(
				"Fail write new version YAML configuration, backup is of '%s'",
				backup_file
			)
			self.logger.error(traceback.format_exc())
			shutil.copyfile(backup_file, yaml_conf_filepath)

	def get_paths_list(self):
		"""
		Give filepaths list : allow to get back same Configurator.
		"""
		return self.filepaths

	def __str__(self):
		ret_value = "ConfigurationManager(\n"
		ret_value += "  filepaths = " + str(self.filepaths) + ",\n"
		ret_value += " config = " + str(self.retrieve_yaml_config()) + "\n"
		ret_value += ")"

		return ret_value
