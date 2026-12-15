#!/usr/bin/env python3
"""
Check common functionnality
 of openhems.modules.energy_strategy.offpeak_strategy.OffPeakStrategy
"""

import os
import sys
import tempfile
from pathlib import Path
import unittest
import logging
import pandas
import requests
import yaml
# pylint: disable=import-error
import utils
# pylint: disable=wrong-import-position
ROOT_PATH = Path(__file__).parents[1]
sys.path.append(str(ROOT_PATH / "src"))
from openhems.modules.energy_strategy.driver.emhass_adapter import (
    Deferrable,
    EmhassAdapter
)
# pylint: disable=wrong-import-position, import-error
sys.path.append(str(Path(__file__).parents[0]))

EMHASS_CONFIG_FILE = ROOT_PATH / "tests/data/openhems_test_emhass.yaml"
SECRET_CONFIG_FILE = ROOT_PATH / "config/openhems.secret.yaml"
logger = logging.getLogger(__name__)

class TestEmhassAdapter(utils.TestStrategy):
    """
    Check common functionnality
     of openhems.modules.energy_strategy.offpeak_strategy.OffPeakStrategy

    EMHASS only works with a real Home-Assistant (it reads sensors history).
    The Home-Assistant url and token (secret, never commit them) come from
    - environment variables OPENHEMS_TEST_HA_URL and OPENHEMS_TEST_HA_TOKEN, if set,
    - else the 'api' section of 'config/openhems.secret.yaml' (Ignored by Git).
    """

    def setUp(self): # pylint: disable=invalid-name
        """
        Create a configuration file using the Home-Assistant given by the environment.
        """
        secret = {}
        if SECRET_CONFIG_FILE.exists():
            secret = (yaml.safe_load(SECRET_CONFIG_FILE.read_text(encoding="utf-8")) or {})
            secret = secret.get("api") or {}
        token = os.environ.get("OPENHEMS_TEST_HA_TOKEN", secret.get("long_lived_token"))
        if not token:
            self.skipTest("Needs a real Home-Assistant : set OPENHEMS_TEST_HA_TOKEN "
                f"or 'api.long_lived_token' in {SECRET_CONFIG_FILE}.")
        conf = yaml.safe_load(EMHASS_CONFIG_FILE.read_text(encoding="utf-8"))
        conf["api"]["long_lived_token"] = token
        conf["api"].pop("ssl_certificate", None) # Specific to the original author installation
        conf["api"]["url"] = os.environ.get("OPENHEMS_TEST_HA_URL",
            secret.get("url", conf["api"]["url"]))
        try:
            response = requests.get(conf["api"]["url"]+"/states", timeout=5,
                headers={"Authorization": "Bearer "+token})
        except requests.exceptions.RequestException as e:
            self.skipTest(f"Home-Assistant is not reachable on {conf['api']['url']} : {e}")
        if response.status_code in (401, 403):
            self.fail("Home-Assistant refused the long-lived token "
                f"(HTTP {response.status_code}) : create a new one.")
        tmpdir = tempfile.TemporaryDirectory() # pylint: disable=consider-using-with
        self.addCleanup(tmpdir.cleanup)
        self.config_file = Path(tmpdir.name) / "openhems.yaml"
        self.config_file.write_text(yaml.safe_dump(conf), encoding="utf-8")

    # pylint: disable=invalid-name
    def eval_deferrables(self, emhass, deferables):
        """
        Eval if data from emhass.performOptim() are correct according to deferables
        """
        emhass.deferables = deferables
        data = emhass.perform_optim()
        self.assertIsInstance(data, pandas.core.frame.DataFrame)
        self.assertEqual(type(data) , pandas.core.frame.DataFrame)
        for _, row in data.iterrows():
            # print("timestamp:", type(timestamp)) # pandas._libs.tslibs.timestamps.Timestamp
            for index, _ in enumerate(deferables):
                val = row.get('P_deferrable'+str(index), None)
                # print("> ",timestamp.to_pydatetime(), " [",index,"] => ", val)
                self.assertTrue(val is not None)

    def xtest_set_deferrables(self):
        """
        Test if we can use EmhassAdapter and change on live deferables
        """
        # TODO : give parameters to EmhassAdapter.createFromOpenHEMS()
        emhass = EmhassAdapter.create_from_open_hems()
        deferables = [
            Deferrable(1000, 3),
            Deferrable(300, 2),
            Deferrable(1500, 5)
        ]
        self.eval_deferrables(emhass, deferables)
        deferables = [
            Deferrable(1000, 3)
        ]
        self.eval_deferrables(emhass, deferables)
        deferables = [
            Deferrable(1000, 3)
        ]
        self.eval_deferrables(emhass, deferables)

    def test_apply_emhass_strategy(self):
        """
        Test range system.
        Init from different kind off-peak range and test some off-peak hours.
        """
        # print("test_applyEmhassStrategy")
        self.init(self.config_file)
        # A strategy which fails to initialize only gives a warning: be sure it's loaded.
        self.assertEqual(self.app.warnings, [])
        self.assertEqual(len(self.app.server.strategies), 1)
        self.loop()
        self.check_values(["voiture"], [0])
        self.set_nodes_values(["voiture"], scheduled_durations=[3600])
        self.loop()
        # EMHASS must have computed a plan for the car.
        # pylint: disable=protected-access
        data = self.app.server.strategies[0]._data
        self.assertIsInstance(data, pandas.core.frame.DataFrame)
        self.assertIn("P_deferrable0", data.columns)

if __name__ == '__main__':
    unittest.main()
