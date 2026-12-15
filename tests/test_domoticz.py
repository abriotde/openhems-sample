#!/usr/bin/env python3
"""
OpenHEMS against a fake Domoticz JSON API: no real Domoticz, no Internet.
"""
import base64
import json
import sys
import threading
import unittest
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
import yaml
# pylint: disable=wrong-import-position, import-error, duplicate-code
sys.path.append(str(Path(__file__).parents[0]))
import utils
from openhems.modules.network import HomeStateUpdaterException

class FakeDomoticz(ThreadingHTTPServer):
    """Fake Domoticz: a P1 grid meter, a car switch and it's power meter."""

    def __init__(self):
        super().__init__(("127.0.0.1", 0), _Handler)
        self.devices = {
            "1": {"idx": "1", "Name": "Grid", "Usage": "300 Watt", "UsageDeliv": "0 Watt",
                  "Data": "1;2;3;4;300;0", "HaveTimeout": False},
            "2": {"idx": "2", "Name": "Car", "Status": "Off", "Data": "Off",
                  "HaveTimeout": False},
            "3": {"idx": "3", "Name": "Car power", "Usage": "0 Watt", "Data": "12.345 kWh",
                  "HaveTimeout": False},
        }
        self.requests = []
        self.auth = []
        self.refuse_switch = False

    def handle_command(self, params):
        """Answer like Domoticz does."""
        command = params["param"]
        if command == "getdevices":
            rid = params.get("rid")
            return {"status": "OK", "result": [
                d for idx, d in self.devices.items() if rid in (None, idx)]}
        if command == "switchlight":
            if self.refuse_switch:
                return {"status": "ERR", "message": "WRONG CODE"}
            device = self.devices[params["idx"]]
            device["Status"] = device["Data"] = params["switchcmd"]
            self.devices["3"]["Usage"] = "1800 Watt" if params["switchcmd"] == "On" else "0 Watt"
        return {"status": "OK"}

    def calls(self, command):
        """Parameters of all requests of this command."""
        return [r for r in self.requests if r["param"] == command]


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # pylint: disable=invalid-name
        """GET"""
        params = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
        self.server.requests.append(params)
        self.server.auth.append(self.headers.get("Authorization"))
        data = json.dumps(self.server.handle_command(params)).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        """Silence."""


class TestDomoticz(utils.TestStrategy):
    """OpenHEMS core + DomoticzAPI driver against FakeDomoticz."""

    def setUp(self):  # pylint: disable=invalid-name
        """Start a fake Domoticz (start_fake_ha() set the temporary directory)."""
        self.start_fake_ha()
        self.domoticz = FakeDomoticz()
        threading.Thread(target=self.domoticz.serve_forever, daemon=True).start()
        self.addCleanup(self.domoticz.server_close)
        self.addCleanup(self.domoticz.shutdown)

    def start(self, is_on="Car"):
        """Init OpenHEMS in off-peak with a grid and the car."""
        conf = {
            "api": {"url": f"http://127.0.0.1:{self.domoticz.server_address[1]}",
                    "username": "user", "password": "secret"},
            "server": {"loglevel": "error", "network": "domoticz",
                       "socketpath": str(Path(self._tmp) / "openhems.sock"),
                       "strategies": [{"class": "offpeak", "id": "offpeak"}]},
            "network": {"nodes": [
                {"id": "linky", "class": "PublicPowerGrid", "currentPower": "Grid",
                 "maxPower": 6000, "minPower": 0, "marginPower": 1000,
                 "contract": {"class": "generic", "hoursRanges": ["22h-6h"],
                              "defaultPrice": 0.1, "outRangePrice": 0.2}},
                {"id": "car", "class": "switch", "currentPower": "idx:3",
                 "maxPower": 2000, "isOn": is_on, "strategy": "offpeak"},
            ]},
        }
        path = Path(self._tmp) / "openhems.yaml"
        path.write_text(yaml.safe_dump(conf), encoding="utf-8")
        self.init(path, now=datetime(2025, 4, 10, 23, 0, 0))

    def test_offpeak_switches_on(self):
        """In off-peak, a scheduled car is switched on and it's values are read."""
        self.start()
        self.set_nodes_values(["car"], scheduled_durations=[3600])
        self.loop(30)
        self.loop(30)
        self.assertEqual([(c["idx"], c["switchcmd"]) for c in self.domoticz.calls("switchlight")],
                         [("2", "On")])
        self.check_values(["car"], [1800], is_on=[True])
        self.assertEqual(self.domoticz.auth[0],
                         "Basic " + base64.b64encode(b"user:secret").decode())
        self.assertTrue(self.domoticz.calls("sendnotification"))

    def test_refused_switch_stays_off(self):
        """A switch refused by Domoticz (protected switch...) let the device off."""
        self.start()
        self.domoticz.refuse_switch = True
        self.set_nodes_values(["car"], scheduled_durations=[3600])
        self.loop(30)
        self.loop(30)
        self.assertFalse(self.nodes["car"].is_on())

    def test_power_returned_to_grid_is_negative(self):
        """P1 meter: power delivered to the grid is substracted."""
        self.start()
        self.domoticz.devices["1"].update({"Usage": "0 Watt", "UsageDeliv": "500 Watt"})
        self.loop(30)
        self.assertEqual(self.get_network().get_current_power(), -500)

    def test_sensor_timeout(self):
        """A sensor in timeout raise HomeStateUpdaterException."""
        self.start()
        self.domoticz.devices["1"]["HaveTimeout"] = True
        with self.assertRaises(HomeStateUpdaterException):
            self.loop(30)

    def test_unknown_or_ambiguous_switch_is_a_warning(self):
        """A typo, or two devices with the same name, never switch anything."""
        for name, expected in (("Cra", "Unknown Domoticz device"), ("Car", "idx:2, idx:4")):
            if name == "Car":
                self.domoticz.devices["4"] = dict(self.domoticz.devices["2"], idx="4")
            self.start(is_on=name)
            self.assertTrue(any(expected in w for w in self.app.warnings), self.app.warnings)
            self.assertNotIn("car", self.nodes)


if __name__ == '__main__':
    unittest.main()
