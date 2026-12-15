#!/bin/env python3
"""
File used to test openhems as a package (see test_venv.sh)
"""


import openhems

CONFIG_FILE = "./tests/data/openhems_fake4tests.yaml"
# CONFIG_FILE = "./config/openhems.yaml"

app = openhems.OpenHEMSApplication(CONFIG_FILE)
app.run()
