#!/usr/bin/env python3
"""
This is the OpenHEMS module. It aims to give
Home Energy Management Automating System on house. 
It is a back application of Home-Assistant.
More informations on https://openhomesystem.com/
"""

import sys
import logging
from threading import Thread
import argparse
import threading
import traceback
from pathlib import Path
# pylint: disable=wrong-import-position
ROOT_PATH = Path(__file__).parents[3]
OPENHEMS_PATH = Path(__file__).parents[1]
sys.path.append(str(OPENHEMS_PATH))
# pylint: disable=wrong-import-position
from openhems.modules.network.driver.home_assistant_api import HomeAssistantAPI
from openhems.modules.network.driver.domoticz_api import DomoticzAPI
from openhems.modules.network.driver.jeedom_api import JeedomAPI
from openhems.modules.network.driver.fake_network import FakeNetwork
from openhems.modules.network import Network, HomeStateUpdaterException
from openhems.unix_socket_server import UnixSocketServer
from openhems.modules.web import OpenhemsHTTPServer
from openhems.modules.util import (
	ConfigurationManager, ConfigurationException,
	CastUtililty, CastException, get_logger
)
from openhems.server import OpenHEMSServer


class OpenHEMSApplication:
	"""
	This class is the main class to manage OpenHEMS as independant application.
	"""

	def get_network_from_configuration(self, logger, configurator:ConfigurationManager):
		"""
		Method to instantiate a network from a ConfigurationManager 
		"""
		network_source = configurator.get("server.network")
		if network_source=="homeassistant":
			logger.info("Network: HomeAssistantAPI")
			network_updater = HomeAssistantAPI(configurator)
		elif network_source=="domoticz":
			logger.info("Network: DomoticzAPI")
			network_updater = DomoticzAPI(configurator)
		elif network_source=="jeedom":
			logger.info("Network: JeedomAPI")
			network_updater = JeedomAPI(configurator)
		elif network_source=="fake":
			logger.info("Network: FakeNetwork")
			network_updater = FakeNetwork(configurator)
		else:
			raise ConfigurationException(f"Invalid server.network configuration '{network_source}'")
		network = Network(logger, network_updater, configurator.get("network.nodes"))
		return network

	def get_logger(self):
		"""
		Return logger
		"""
		return self.logger

	def __init__(self, yaml_conf_filepath:str, *, port=0, logfilepath='', in_docker=False):
		# Temporary logger
		#pylint: disable=too-many-locals
		self.logger = logging.getLogger(__name__)
		# Keep warnings for tests (self.server can be None if it raise Exception).
		self.warnings = []
		network = None
		schedule = []
		configurator = ConfigurationManager(self.logger)
		self.configurator = configurator
		try:
			configurator.load_yaml_configuration(yaml_conf_filepath)
		except ConfigurationException as e:
			self.warnings.append(str(e))
		loglevel = configurator.get("server.loglevel")
		logformat = configurator.get("server.logformat")
		logfile = logfilepath if logfilepath!='' else configurator.get("server.logfile")
		self.logger = get_logger(loglevel, logformat, logfile, in_docker)
		self.logger.info("Load YAML configuration from '%s'.",yaml_conf_filepath)
		self.server:OpenHEMSServer = None
		# pylint: disable=broad-exception-caught
		try:
			network = self.get_network_from_configuration(self.logger, configurator)
			self.server = OpenHEMSServer(self.logger, network, configurator)
			self.warnings = self.warnings + self.server.get_warning_messages()
			schedule = self.server.get_schedule()
		except (HomeStateUpdaterException, CastException, ConfigurationException) as e:
			# at least HomeStateUpdaterException, CastException, ConfigurationException
			# Avoid to raise exception, prefer using warnings to have all services working
			#  (at least Web IHM).
			errclass = type(e).__name__
			trace = ''.join(traceback.TracebackException.from_exception(e).format())
			message = f"Error during network initialization : {errclass} : {e.message} : {trace}"
			self.logger.error(message)
			self.warnings.append(message)
		for warning in self.warnings:
			self.logger.error(warning)
		port = port if port>0 else configurator.get("server.port")
		port = CastUtililty.to_type_int(port)
		root = configurator.get("server.htmlRoot")
		in_docker = in_docker or configurator.get("server.inDocker", "bool")
		self.webserver = OpenhemsHTTPServer(self.logger, schedule, self.warnings,
			port=port, html_root=root, in_docker=in_docker, configurator=configurator)
		if network is not None:
			self.logger.info("OpenHEMS loaded.")
			network.notify("Start OpenHEMS.")

	def run_management_server(self, event:threading.Event=None):
		"""
		Run core server (Smart part) without the webserver part. 
		"""

		if self.server is not None:
			schedule = self.server.get_schedule()
			network = self.server.get_network()
		else: # Create a UnixSocketServer even if there is no core server.
			# In order to allow webserver to start and display error messages / reconfigure server.
			schedule = {}
			network = FakeNetwork(ConfigurationManager())
		try:
			socket = UnixSocketServer(
				schedule,
				network,
				socket_path=self.configurator.get("server.socketpath"),
				logger=self.logger
			)
			socket.start()
		except Exception as e: # pylint: disable=broad-exception-caught
			self.logger.error("Error occurred while starting management server: %s", e)
		if event:
			event.set()

		if self.server is not None:
			# server.run() is infinite loop (never give hand back)
			try:
				self.server.run()
			except Exception as e: # pylint: disable=broad-exception-caught
				self.logger.error("Error occurred while running management server: %s", e)
		else:
			self.logger.error(
				"Core server cannot start because of "
				"previous errors during initialization."
			)

	def run_web_server(self):
		"""
		Run just the webserver part.
		"""
		self.webserver.run()

	def run(self):
		"""
		Run wall OpenHEMS Application
		"""
		event = threading.Event()
		t1 = Thread(target=self.run_management_server, args=[event])
		t1.start()
		# Wait UnixSocketServer started (before web server try listen to it)
		event.wait()
		t0 = Thread(target=self.run_web_server, args=[])
		t0.start()
		# t.join()
		# t.run()

def main():
	"""
	Simple function to run wall OpenHEMS Application. Parse commandline:
	* -p/--port : Set the HTML listening port
	* -c/--conf : Set the YAML configuration file (default is ../../config/openhems.yaml)
	* -l/--logfile : Set the log file path.
	* -h/--help : Print help
	"""
	default_conf_filepath = Path(__file__).parents[2] / "config/openhems.yaml"
	parser = argparse.ArgumentParser()
	parser.add_argument('-c', '--conf', type=str, default=str(default_conf_filepath),
		help='File path to YAML configuration file.')
	parser.add_argument('-p', '--port', type=int, default=0,
		help='HTTP web server port.')
	parser.add_argument('-d', '--docker', default=False, action='store_true',
		help="""If this option is set, run as it run on docker container.
			If not set, consider it is not in docker
			except if configuration key server.inDocker = True """)
	parser.add_argument('-l', '--logfile', type=str, default='',
		help='Log file path.')
	args = parser.parse_args()
	app = OpenHEMSApplication(args.conf, port=args.port,
		logfilepath=args.logfile, in_docker=args.docker)
	app.run()

if __name__ == "__main__":
	main()
