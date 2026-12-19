#!/bin/env python
"""
Test the configuration assistant : conversion from/to the configuration, and the UI.
"""
import copy
import shutil
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
import yaml
from streamlit.testing.v1 import AppTest # pylint: disable=import-error
from tests import utils
from openhems.modules.web.assistant import model
from openhems.modules.web.assistant.config_file import validate_config, save_config

EXISTING = {
    "api": {"url": "http://localhost:8123/api", "long_lived_token": "x"},
    "server": {"loopDelay": 30, "strategies": [{"class": "offpeak", "id": "nuit"}]},
    "network": {"nodes": [
        {"id": "linky", "class": "PublicPowerGrid", "currentPower": "sensor.grid",
         "marginPower": 2500, "maxPower": 9000, "minPower": 0,
         "contract": {"class": "RTETempo", "offpeakhoursranges": ["22h05 - 6h"],
                      "color": "sensor.color"}},
        {"id": "voiture", "strategy": "nuit", "class": "switch", "isOn": "switch.car",
         "currentPower": "sensor.car", "maxPower": 2300, "custom": "kept",
         "constraints": {"minPower": 1, "minPowerDelay": 60, "maxDurationOn": 7200}},
        {"id": "four", "class": "switch", "currentPower": "sensor.four",
         "maxPower": "sensor.four_max"},
    ]},
}


class TestModel(unittest.TestCase):
    """Conversion between the configuration and the draft of the assistant."""

    def setUp(self):  # pylint: disable=invalid-name
        """A fresh copy of an existing configuration, and its draft."""
        self.config = copy.deepcopy(EXISTING)
        self.draft = model.load_draft(self.config)

    def build(self):
        """Build the configuration from the draft"""
        return model.build_config(self.draft, self.config)

    def test_no_change(self):
        """Opening and saving the assistant changes nothing."""
        self.assertEqual(self.build(), EXISTING)

    def test_load(self):
        """The draft is filled with the configuration."""
        self.assertEqual(self.draft.grid.margin, 2500)
        self.assertEqual(self.draft.contract.kind, model.TEMPO)
        self.assertEqual([d.name for d in self.draft.devices], ["voiture", "four"])
        self.assertEqual(self.draft.devices[0].limits.min_power, 1)

    def test_edit_keeps_unknown_keys(self):
        """Only the edited value changes."""
        self.draft.devices[0].max_power = 3000
        expected = copy.deepcopy(EXISTING)
        expected["network"]["nodes"][1]["maxPower"] = 3000
        self.assertEqual(self.build(), expected)

    def test_constraints(self):
        """Minutes are saved as seconds, 0 removes a constraint, others are kept."""
        limits = self.draft.devices[0].limits
        limits.min_on = 30
        limits.min_power = 0
        self.assertEqual(self.build()["network"]["nodes"][1]["constraints"],
            {"maxDurationOn": 7200, "minDurationOn": 1800})

    def test_delete_device(self):
        """A deleted device is removed, the others are untouched."""
        del self.draft.devices[0]
        self.assertEqual(self.build()["network"]["nodes"],
            [EXISTING["network"]["nodes"][0], EXISTING["network"]["nodes"][2]])

    def test_add_device(self):
        """A new device gets a unique id and its strategy is declared."""
        self.draft.devices.append(model.Device(name="Voiture", switch_id="switch.b",
            power_id="sensor.b"))
        result = self.build()
        self.assertEqual(result["network"]["nodes"][-1]["id"], "voiture-2")
        self.assertIn({"class": "planner", "id": "planner"}, result["server"]["strategies"])

    def test_solar_and_surplus(self):
        """Solar panels are saved, and surplus is enabled on the planner."""
        self.draft.solar.enabled = True
        self.draft.solar.power_id = "sensor.solar"
        self.draft.devices[0].strategy = "planner"
        self.draft.devices[0].surplus_power = 1500
        result = self.build()
        self.assertIn({"id": "panneaux-solaires", "class": "solarpanel",
            "currentPower": "sensor.solar", "maxPower": 3000}, result["network"]["nodes"])
        self.assertIn({"class": "planner", "id": "planner", "surplus": True,
            "surplusDelay": 120}, result["server"]["strategies"])
        self.assertEqual(result["network"]["nodes"][1]["surplusPower"], 1500)
        validate_config(result)

    def test_battery(self):
        """The battery can be added then removed."""
        self.draft.battery = model.Battery(True, "sensor.bat", "sensor.bat_level")
        self.config = self.build()
        validate_config(self.config)
        self.draft = model.load_draft(self.config)
        self.assertTrue(self.draft.battery.enabled)
        self.draft.battery.enabled = False
        self.assertEqual(self.build(), EXISTING)

    def test_change_contract(self):
        """Changing the type of contract replaces it."""
        self.draft.contract.kind = model.OFFPEAK
        self.draft.contract.hours = "23h-7h, 12h30-14h"
        self.assertEqual(self.build()["network"]["nodes"][0]["contract"], {
            "class": "generic", "sellprice": 0.0, "outRangePrice": 0.25, "defaultPrice": 0.2,
            "offpeakhoursranges": ["23h-7h", "12h30-14h"]})

    def test_power_margin_is_renamed(self):
        """'powerMargin' is not read by the core : it becomes 'marginPower'."""
        grid = self.config["network"]["nodes"][0]
        grid["powerMargin"] = grid.pop("marginPower")
        self.draft = model.load_draft(self.config)
        self.assertEqual(self.draft.grid.margin, 2500)
        self.assertTrue(any("powerMargin" in w for w in model.get_warnings(
            self.draft, self.config)))
        self.assertEqual(self.build(), EXISTING)

    def test_checks(self):
        """Incomplete or wrong inputs are reported."""
        self.draft.contract.kind = model.OFFPEAK
        self.draft.contract.hours = "la nuit"
        self.assertEqual(len(model.check_grid(self.draft)), 1)
        self.assertEqual(len(model.check_device(model.Device())), 3)
        self.assertEqual(model.check_device(self.draft.devices[1]), [])

    def test_backup(self):
        """The previous file is kept."""
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        path = folder / "openhems.yaml"
        path.write_text("# before\n", encoding="utf-8")
        save_config(EXISTING, path, backup=True)
        self.assertEqual((folder / "openhems.yaml.bak").read_text(encoding="utf-8"), "# before\n")


class TestGeneratedConfiguration(utils.TestStrategy):
    """What the assistant generates is really understood by the core."""

    def setUp(self):  # pylint: disable=invalid-name
        """Start a fake Home-Assistant with all the sensors."""
        self.start_fake_ha(car=2000)
        self.ha.set_state("sensor.battery_power", 0)
        self.ha.set_state("sensor.battery_level", 50)

    def start(self, contract):
        """Generate a full configuration and start OpenHEMS with it."""
        config = {
            "api": {"url": self.ha.url, "long_lived_token": self.ha.token},
            "server": {"network": "homeassistant", "loglevel": "error"},
            "network": {"nodes": []},
        }
        draft = model.load_draft(config)
        draft.grid = model.Grid(True, "sensor.grid_power", 9000, 2500, True)
        draft.contract = contract
        draft.solar = model.Solar(True, "sensor.solar_power", 3000, True, 90)
        draft.battery = model.Battery(True, "sensor.battery_power", "sensor.battery_level")
        draft.devices.append(model.Device(name="car", switch_id="switch.car",
            power_id="sensor.car_power", priority=70, surplus_power=1500,
            limits=model.Limits(min_on=30)))
        path = Path(self._tmp) / "openhems.yaml"
        save_config(model.build_config(draft, config), path)
        self.init(path, now=datetime(2025, 4, 10, 12, 0))
        self.assertIsNotNone(self.app.server, self.app.warnings)
        self.assertEqual(self.app.warnings, [])
        return self.get_network()

    def test_all_nodes(self):
        """Grid, solar, battery, device and strategy are loaded with the right values."""
        network = self.start(model.Contract(model.BASE, price=0.3, sell_price=0.1))
        self.assertEqual(network.get_margin_power("publicpowergrid"), 2500)
        self.assertEqual(len(network.get_all("solarpanel")), 1)
        self.assertEqual(len(network.get_all("battery")), 1)
        car = self.nodes["car"]
        self.assertEqual(car.surplus_power, 1500)
        self.assertEqual(car.get_priority(), 70)
        self.assertEqual(car.get_constraints().duration_constraint.min_on, 1800)
        planner = self.app.server.strategies[0]
        self.assertEqual(planner.strategy_id, "planner")
        self.assertEqual(planner.surplus.delay.total_seconds(), 90)

    def test_base_contract(self):
        """Same price all the day, with a sell price."""
        network = self.start(model.Contract(model.BASE, price=0.3, sell_price=0.1))
        for hour in (3, 12, 23):
            self.assertEqual(network.get_price(attime=datetime(2025, 4, 10, hour, 30)), 0.3)
        self.assertEqual(network.get_sell_price(), 0.1)

    def test_offpeak_contract(self):
        """Peak and off-peak prices, with a sell price."""
        network = self.start(model.Contract(model.OFFPEAK, price=0.27, offpeak_price=0.2,
            sell_price=0.1, hours="22h-6h"))
        self.assertEqual(network.get_price(attime=datetime(2025, 4, 10, 12, 30)), 0.27)
        self.assertEqual(network.get_price(attime=datetime(2025, 4, 10, 23, 30)), 0.2)
        self.assertEqual(network.get_sell_price(), 0.1)

    def test_dynamic_contracts(self):
        """Sobry and Frank contracts are created, with their sell price."""
        for kind in (model.SOBRY, model.FRANK):
            with self.subTest(kind), patch(
                    "openhems.modules.contract.epex_spot_api.EpexSpotApi.get_day",
                    return_value=[]):
                network = self.start(model.Contract(kind, sell_price=0.07))
                self.assertEqual(network.get_sell_price(), 0.07)


def _page(config_path):
    import streamlit as st # pylint: disable=import-outside-toplevel, reimported
    from openhems.modules.web.assistant import run_assistant # pylint: disable=import-outside-toplevel
    st.session_state.setdefault("open", True)
    if st.session_state.open:
        st.session_state.open = run_assistant(config_path)


@patch("openhems.unix_socket_client.UnixSocketClient.list_components",
    return_value=["sensor.grid", "sensor.car", "switch.car", "sensor.solar"])
@patch("openhems.modules.web.web_streamlit.get_http_configuration", return_value={"paths": []})
@patch("openhems.modules.util.ConfigurationManager.get_main_yaml_conf_filepath",
    return_value=None)
class TestWizard(unittest.TestCase):
    """The user interface, with Streamlit AppTest."""

    def setUp(self):  # pylint: disable=invalid-name
        """A configuration file to edit."""
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        self.path = folder / "openhems.yaml"
        save_config(EXISTING, self.path)
        self.app = AppTest.from_function(_page, args=(str(self.path),), default_timeout=30)

    def click(self, key):
        """Click a button and check there is no error."""
        self.app.button(key=key).click().run()
        self.assertFalse(self.app.exception)

    def test_walk_without_change(self, *_):
        """All steps display, and there is nothing to save at the end."""
        self.app.run()
        for _step in range(5):
            self.click("assistant_next")
        self.assertTrue(self.app.button(key="assistant_save").disabled)

    def test_values_survive_navigation(self, *_):
        """Going to another step and back keeps what was typed."""
        self.app.run()
        self.click("assistant_next")
        self.app.number_input(key="assistant_grid_margin").set_value(1800).run()
        self.click("assistant_next")
        self.click("assistant_previous")
        self.assertEqual(self.app.number_input(key="assistant_grid_margin").value, 1800)

    def test_add_device_and_save(self, *_):
        """Add a device with a preset, then save."""
        self.app.run()
        for _step in range(4):
            self.click("assistant_next")
        self.click("assistant_add_device")
        self.assertTrue(self.app.button(key="assistant_device_save").disabled)
        self.app.selectbox(key="assistant_device_preset").select("Lave-linge").run()
        self.app.text_input(key="assistant_device_name").input("Lave linge").run()
        self.app.selectbox(key="assistant_device_switch_id").select("switch.car").run()
        self.app.selectbox(key="assistant_device_power_id").select("sensor.car").run()
        self.click("assistant_device_save")
        self.click("assistant_next")
        self.click("assistant_save")
        saved = yaml.safe_load(self.path.read_text(encoding="utf-8"))
        self.assertEqual(saved["network"]["nodes"][:3], EXISTING["network"]["nodes"])
        device = saved["network"]["nodes"][3]
        self.assertEqual(device["id"], "lave-linge")
        self.assertEqual(device["maxPower"], 2200)
        self.assertEqual(device["constraints"], {"minDurationOn": 7200})

    def test_linky_without_tic_uses_conso_api(self, *_):
        """Without instantaneous power : link to create the token, then it is saved in 'api'."""
        self.app.run()
        self.click("assistant_next")
        self.app.toggle(key="assistant_grid_has_tic").set_value(False).run()
        self.assertFalse(self.app.exception)
        self.assertIn("https://conso.boris.sh/", " ".join(m.value for m in self.app.markdown))
        self.assertTrue(self.app.button(key="assistant_next").disabled)
        self.app.text_input(key="assistant_grid_conso_prm").input("12345678901234").run()
        self.app.text_input(key="assistant_grid_conso_token").input("my-secret-token").run()
        self.assertFalse(self.app.button(key="assistant_next").disabled)
        for _step in range(4):
            self.click("assistant_next")
        shown = " ".join(c.value for c in self.app.code)
        self.assertNotIn("my-secret-token", shown)
        self.click("assistant_save")
        saved = yaml.safe_load(self.path.read_text(encoding="utf-8"))
        self.assertEqual(saved["driver"], {"class": "france_linky", "version": 2.0,
            "conso_prm": "12345678901234", "conso_token": "my-secret-token"})
        self.assertNotIn("currentPower", saved["network"]["nodes"][0])

    def test_cancel_device_edit(self, *_):
        """Cancelling the edition of a device discards the changes."""
        self.app.run()
        for _step in range(4):
            self.click("assistant_next")
        self.click("assistant_edit_0")
        self.app.text_input(key="assistant_device_name").input("autre").run()
        self.click("assistant_device_cancel")
        self.click("assistant_next")
        self.assertTrue(self.app.button(key="assistant_save").disabled)

    def test_quit(self, *_):
        """Leaving writes nothing."""
        before = self.path.read_text(encoding="utf-8")
        self.app.run()
        self.click("assistant_next")
        self.app.number_input(key="assistant_grid_margin").set_value(1800).run()
        self.click("assistant_quit")
        self.assertFalse(self.app.session_state.open)
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)


if __name__ == "__main__":
    unittest.main()
