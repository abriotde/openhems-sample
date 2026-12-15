#!/usr/bin/env python3
"""
OpenHEMS against a fake Jeedom JSON-RPC API: no real Jeedom, no Internet.
"""
import json
import sys
import threading
import unittest
import unittest.mock
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import yaml
# pylint: disable=wrong-import-position, import-error, duplicate-code
sys.path.append(str(Path(__file__).parents[0]))
import utils
from openhems.modules.network import HomeStateUpdaterException

def command(cmd_id, name, kind="info", eq_logic=1, **kwargs):
    """A command as exported by Jeedom."""
    return {"id": str(cmd_id), "name": name, "type": kind, "eqLogic_id": str(eq_logic),
            "logicalId": "", "generic_type": None, "value": "", "currentValue": None, **kwargs}


class FakeJeedom(ThreadingHTTPServer):
    """Fake Jeedom: a grid meter and a plug for the car."""

    def __init__(self):
        super().__init__(("127.0.0.1", 0), _Handler)
        self.commands = {c["id"]: c for c in [
            command(1, "Power", eq_logic=2, currentValue=300),
            command(2, "State", currentValue=0),
            command(3, "Power", currentValue=0),
            command(4, "Turn on", "action", generic_type="ENERGY_ON", value="2"),
            command(5, "off", "action", value="#2#"),
        ]}
        self.requests = []
        self.refuse_switch = False

    def handle_call(self, method, params):
        """Return the "result" of a method."""
        if method == "jeeObject::all":
            return [{"id": "7", "name": "Garage"}]
        if method == "eqLogic::all":
            return [{"id": "1", "name": "Plug", "object_id": "7"},
                    {"id": "2", "name": "Meter", "object_id": None}]
        if method == "cmd::all":
            return list(self.commands.values())
        if method == "cmd::byId":
            return self.commands[params["id"]]
        if method == "cmd::execCmd":
            is_on = params["id"] == "4"
            self.commands["2"]["currentValue"] = int(is_on)
            self.commands["3"]["currentValue"] = 1800 if is_on else 0
        return []

    def calls(self, method):
        """Parameters of all requests of this method."""
        return [r["params"] for r in self.requests if r["method"] == method]


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self):  # pylint: disable=invalid-name
        """POST"""
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests.append(request)
        method = request["method"]
        if self.server.refuse_switch and method == "cmd::execCmd":
            answer = {"error": {"code": -32005, "message": "access code needed"}}
        else:
            answer = {"result": self.server.handle_call(method, request["params"])}
        data = json.dumps({"jsonrpc": "2.0", "id": 1, **answer}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        """Silence."""


class TestJeedom(utils.TestStrategy):
    """OpenHEMS core + JeedomAPI driver against FakeJeedom."""

    def setUp(self):  # pylint: disable=invalid-name
        """Start a fake Jeedom (start_fake_ha() set the temporary directory)."""
        self.start_fake_ha()
        self.jeedom = FakeJeedom()
        threading.Thread(target=self.jeedom.serve_forever, daemon=True).start()
        self.addCleanup(self.jeedom.server_close)
        self.addCleanup(self.jeedom.shutdown)

    def start(self, is_on="#[Garage][Plug][State]#"):
        """Init OpenHEMS in off-peak with a grid and the car."""
        conf = {
            "api": {"url": f"http://127.0.0.1:{self.jeedom.server_address[1]}",
                    "long_lived_token": "api-key"},
            "server": {"loglevel": "error", "network": "jeedom",
                       "socketpath": str(Path(self._tmp) / "openhems.sock"),
                       "strategies": [{"class": "offpeak", "id": "offpeak"}]},
            "network": {"nodes": [
                {"id": "linky", "class": "PublicPowerGrid",
                 "currentPower": "[Aucun][Meter][Power]",
                 "maxPower": 6000, "minPower": 0, "marginPower": 1000,
                 "contract": {"class": "generic", "hoursRanges": ["22h-6h"],
                              "defaultPrice": 0.1, "outRangePrice": 0.2}},
                {"id": "car", "class": "switch", "currentPower": "cmd:3",
                 "maxPower": 2000, "isOn": is_on, "strategy": "offpeak"},
            ]},
        }
        path = Path(self._tmp) / "openhems.yaml"
        path.write_text(yaml.safe_dump(conf), encoding="utf-8")
        self.init(path, now=datetime(2025, 4, 10, 23, 0, 0))

    def test_offpeak_switches_on(self):
        """In off-peak, the linked "on" action is executed and values are read."""
        self.start()
        self.set_nodes_values(["car"], scheduled_durations=[3600])
        self.loop(30)
        self.loop(30)
        self.assertEqual([c["id"] for c in self.jeedom.calls("cmd::execCmd")], ["4"])
        self.assertEqual(self.jeedom.calls("cmd::execCmd")[0]["apikey"], "api-key")
        self.check_values(["car"], [1800], is_on=[True])
        self.assertTrue(self.jeedom.calls("message::add"))

    def test_refused_switch_stays_off(self):
        """A switch refused by Jeedom (access code...) let the device off."""
        self.start()
        self.jeedom.refuse_switch = True
        self.set_nodes_values(["car"], scheduled_durations=[3600])
        with unittest.mock.patch("time.sleep"):
            self.loop(30)
        self.loop(30)
        self.assertFalse(self.nodes["car"].is_on())

    def test_no_value_is_unavailable(self):
        """A command without value raise HomeStateUpdaterException."""
        self.start()
        self.jeedom.commands["1"]["currentValue"] = ""
        with self.assertRaises(HomeStateUpdaterException):
            self.loop(30)

    def test_unusable_switch_is_a_warning(self):
        """Unknown command, or no linked action: the node is not loaded."""
        for is_on, expected in (("[Garage][Plug][Stat]", "Unknown Jeedom device"),
                                ("cmd:3", "exactly one linked action")):
            self.start(is_on=is_on)
            self.assertTrue(any(expected in w for w in self.app.warnings), self.app.warnings)
            self.assertNotIn("car", self.nodes)


if __name__ == '__main__':
    unittest.main()
