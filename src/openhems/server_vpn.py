#!/usr/bin/env python3
"""
This is the OpenHEMS module. It aims to give
 Home Energy Management Automating System on house. 
 It is a back application of Home-Assistant.
More informations on https://openhomesystem.com/
"""

import logging
from openhems.modules.web.driver_vpn import VpnDriverIncronServer

logger = logging.getLogger(__name__)

def main():
	"""
	Run the VPN server (Command 'openhems-vpn-server')
	"""
	server = VpnDriverIncronServer(logger)
	server.run_server()

if __name__ == "__main__":
	main()
