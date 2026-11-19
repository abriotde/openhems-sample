#!/usr/bin/env python3
"""
OpenHEMS against a fake Home-Assistant (tests/utils/fake_ha.py): no real HA, no Internet.
Scenarios: L5-test/functional.feature (tags @T-FAKEHA-2 ... @T-FAKEHA-9).
"""
import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
# pylint: disable=wrong-import-position, import-error
sys.path.append(str(Path(__file__).parents[0]))
import utils
from utils.fake_ha import FakeHA, ha_config
from openhems.modules.network import HomeStateUpdaterException

SECRET = "SECRET-TOKEN-123"


class TestFakeHA(utils.TestStrategy):
    """OpenHEMS core + HomeAssistantAPI driver against FakeHA."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        env = patch.dict(os.environ, {"NO_PROXY": "127.0.0.1"})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("SUPERVISOR_TOKEN", None)  # would override api.url/token
        self.ha = FakeHA(token=SECRET)
        self.ha.add_switch("car", watts=1800)
        self.ha.start()
        self.addCleanup(self.ha.stop)

    def conf(self, **kwargs):
        """Write the configuration for self.ha and return its path."""
        return ha_config(Path(self._tmp.name) / "openhems.yaml", self.ha, **kwargs)

    # T-FAKEHA-2 verifies INT-F-001, STR-F-002, SCH-F-001/003
    def test_offpeak_switches_on_through_ha(self):
        """In off-peak, a scheduled car is switched on by a HA service call and its time decrements."""
        self.init(self.conf(), now=datetime(2025, 4, 10, 23, 0, 0))
        self.set_nodes_values(["car"], scheduled_durations=[3600])
        self.loop(30)
        self.assertEqual(self.ha.calls("switch/turn_on"), [{"entity_id": "switch.car"}])
        self.assertEqual(self.ha.state("switch.car"), "on")
        self.loop(30)
        self.check_values(["car"], [1800], isOn=[True])
        self.assertLess(self.nodes["car"].getSchedule().duration, 3600)

    # T-FAKEHA-3 verifies STR-F-002 (peak)
    def test_peak_does_not_switch_on(self):
        """During peak hours (no timeout) nothing is sent to HA."""
        self.init(self.conf(), now=datetime(2025, 4, 10, 12, 0, 0))
        self.set_nodes_values(["car"], scheduled_durations=[3600])
        self.loop(30)
        self.assertEqual(self.ha.calls("switch/turn_on"), [])
        self.assertEqual(self.ha.state("switch.car"), "off")

    # T-FAKEHA-4 verifies SAF-F-002
    def test_overload_switches_off_through_ha(self):
        """Negative margin => the running device is switched off with switch.turn_off."""
        self.init(self.conf(), now=datetime(2025, 4, 10, 23, 0, 0))
        self.ha.set_state("switch.car", "on")
        self.ha.base_load = 5000          # grid = 5000 + 1800 > maxPower - marginPower
        self.loop(30)
        self.assertEqual(self.ha.calls("switch/turn_off"), [{"entity_id": "switch.car"}])
        self.assertEqual(self.ha.state("switch.car"), "off")
        self.assertFalse(self.nodes["car"].isActivate())

    # T-FAKEHA-5 verifies SAF-F-006 / HA-D-001 (unavailable)
    def test_unavailable_sensor_raises_updater_exception(self):
        """A sensor reported 'unavailable' makes the loop raise HomeStateUpdaterException (run() catches it)."""
        self.init(self.conf(), now=datetime(2025, 4, 10, 23, 0, 0))
        self.ha.unavailable("sensor.grid_power")
        with self.assertRaises(HomeStateUpdaterException):
            self.loop(30)

    # T-FAKEHA-6 verifies INT-F-002
    def test_start_notification_reaches_ha(self):
        """'Start OpenHEMS.' is sent as persistent notification and push message."""
        self.init(self.conf(), now=datetime(2025, 4, 10, 23, 0, 0))
        msgs = [c["message"] for c in self.ha.calls("notify/persistent_notification")]
        self.assertIn("Start OpenHEMS.", msgs)
        self.assertEqual(len(self.ha.calls("notify/send_message")), len(msgs))

    # T-FAKEHA-7 verifies CFG-F-006, HA-D-001 (401)
    def test_wrong_token_is_a_warning(self):
        """Wrong token: the application still exists, with an explicit warning."""
        path = self.conf()
        self.ha.token = "another-token"
        self.init(path)
        self.assertTrue(any("Fail get states of Home-Assistant" in w for w in self.app.warnings))

    # T-FAKEHA-8 verifies QUA-F-004 (secrets not in logs) — F-016
    @unittest.expectedFailure
    def test_token_not_in_logs(self):
        """Secrets must not be logged (currently the 401 message prints the token: F-016)."""
        path = self.conf()
        self.ha.token = "another-token"
        with self.assertLogs(level="ERROR") as logs:
            self.init(path)
        self.assertNotIn(SECRET, "\n".join(logs.output))

    # T-FAKEHA-9 verifies SAF-F-006 / HA-D-001 (service error)
    @unittest.expectedFailure
    def test_failed_service_call_does_not_raise(self):
        """A 500 on switch.turn_on must leave the car off without an exception (F-058)."""
        self.init(self.conf(), now=datetime(2025, 4, 10, 23, 0, 0))
        self.set_nodes_values(["car"], scheduled_durations=[3600])
        self.ha.fail_next("turn_on", status=500)
        self.loop(30)
        self.assertEqual(self.ha.state("switch.car"), "off")

    # verifies WEB-F-007 (component list used by the configuration assistant)
    def test_list_components(self):
        """listComponents() returns the HA components."""
        self.init(self.conf(), now=datetime(2025, 4, 10, 23, 0, 0))
        self.assertEqual(self.get_network().listComponents(), self.ha.components)


if __name__ == '__main__':
    unittest.main()
