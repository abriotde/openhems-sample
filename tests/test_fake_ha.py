#!/usr/bin/env python3
"""
OpenHEMS against a fake Home-Assistant (tests/utils/fake_ha.py): no real HA, no Internet.
Scenarios: L5-test/functional.feature (tags @T-FAKEHA-2 ... @T-FAKEHA-9).
"""
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
import yaml
from tests import utils
from tests.utils.fake_ha import ha_config
from openhems.modules.network import HomeStateUpdaterException
from openhems.modules.energy_strategy.energy_strategy import EnergyStrategy

SECRET = "SECRET-TOKEN-123"


class TestFakeHA(utils.TestStrategy):
    """OpenHEMS core + HomeAssistantAPI driver against FakeHA."""

    def setUp(self):  # pylint: disable=invalid-name
        """Start a fake Home-Assistant."""
        self.start_fake_ha(token=SECRET, car=1800)

    def conf(self, **kwargs):
        """Write the configuration for self.ha and return its path."""
        return ha_config(Path(self._tmp) / "openhems.yaml", self.ha, **kwargs)

    def init_with_wrong_token(self):
        """Init with a refused token, return the logs (expected errors are not printed)."""
        path = self.conf()
        self.ha.token = "another-token"
        # Skip the back-off delay the driver applies after each failed call
        with patch("time.sleep"), self.assertLogs(level="DEBUG") as logs:
            self.init(path)
        return "\n".join(logs.output)

    # T-FAKEHA-2 verifies INT-F-001, STR-F-002, SCH-F-001/003
    def test_offpeak_switches_on_through_ha(self):
        """In off-peak, a scheduled car is switched on by HA service call and its time decreases."""
        self.init(self.conf(), now=datetime(2025, 4, 10, 23, 0, 0))
        self.set_nodes_values(["car"], scheduled_durations=[3600])
        self.loop(30)
        self.assertEqual(self.ha.calls("switch/turn_on"), [{"entity_id": "switch.car"}])
        self.assertEqual(self.ha.state("switch.car"), "on")
        self.loop(30)
        self.check_values(["car"], [1800], is_on=[True])
        self.assertLess(self.nodes["car"].get_schedule().duration, 3600)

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
        self.assertFalse(self.nodes["car"].is_activate())

    # verifies SAF-F-002 (recovery after overload)
    def test_device_is_reactivated_when_overload_is_over(self):
        """Once the overload is gone and the device fits in the margin, it can be used again."""
        self.init(self.conf(), now=datetime(2025, 4, 10, 23, 0, 0))
        self.ha.set_state("switch.car", "on")
        self.ha.base_load = 5000
        self.loop(30)
        self.assertFalse(self.nodes["car"].is_activate())
        self.ha.base_load = 300  # plenty of margin for the 2000 W car
        self.loop(30)
        self.assertTrue(self.nodes["car"].is_activate())

    # verifies STR-F-001 (evaluation only when the schedule changes)
    def test_strategy_is_not_reevaluated_every_cycle(self):
        """A scheduled device (even running) doesn't trigger an evaluation at each cycle."""
        self.init(self.conf(), now=datetime(2025, 4, 10, 23, 0, 0))
        # Strategies using EnergyStrategy.updateNetwork(): emhass, annealing
        strategy = EnergyStrategy("offpeak", self.get_network())
        with patch.object(strategy, "eval", wraps=strategy.eval) as evaluation:
            self.set_nodes_values(["car"], scheduled_durations=[3600])
            self.loop(30)  # offpeak strategy of the server switches the car on
            self.assertEqual(self.ha.state("switch.car"), "on")
            strategy.check(self._now)
            self.assertEqual(evaluation.call_count, 1)
            for _ in range(3):  # countdown while on is not a change
                self.loop(30)
                strategy.check(self._now)
            self.assertEqual(evaluation.call_count, 1)
            self.set_nodes_values(["car"], scheduled_durations=[7200])  # user extends it
            self.loop(30)
            strategy.check(self._now)
            self.assertEqual(evaluation.call_count, 2)

    # verifies STR-F-006 (a strategy only controls its own devices)
    def test_emhass_without_plan_only_switches_off_its_devices(self):
        """EMHASS with no plan switches off its devices, not those of other strategies."""
        # pylint: disable=import-outside-toplevel
        import pytz
        from openhems.modules.energy_strategy.emhass_strategy import EmhassStrategy
        self.ha.add_switch("heater", watts=1000)
        nodes = [
            {"id": "linky", "class": "PublicPowerGrid", "currentPower": "sensor.grid_power",
             "maxPower": 6000, "minPower": 0, "marginPower": 1000,
             "contract": {"class": "generic", "hoursRanges": ["22h-6h"],
                          "defaultPrice": 0.1, "outRangePrice": 0.2}},
            {"id": "car", "class": "switch", "currentPower": "sensor.car_power",
             "maxPower": 2000, "isOn": "switch.car", "strategy": "emhass", "priority": 50},
            {"id": "heater", "class": "switch", "currentPower": "sensor.heater_power",
             "maxPower": 1000, "isOn": "switch.heater", "strategy": "offpeak", "priority": 40},
        ]
        self.init(self.conf(nodes=nodes), now=datetime(2025, 4, 10, 23, 0, 0))
        self.ha.set_state("switch.car", "on")
        self.ha.set_state("switch.heater", "on")
        network = self.get_network()
        # New cycle (values are cached by cycle) without running the other strategies.
        self.app.server._cycle_id += 1  # pylint: disable=protected-access
        network.update_states()
        # Only apply() is tested: EMHASS (and its Home-Assistant) is not needed.
        strategy = EmhassStrategy.__new__(EmhassStrategy)
        # Initialize the base class only. pylint: disable-next=unnecessary-dunder-call
        EnergyStrategy.__init__(strategy, "emhass", network)
        strategy._data = None  # pylint: disable=protected-access
        strategy.timezone = pytz.utc
        strategy.apply(30, self._now)  # The strategy only asks,
        network.arbiter.apply()  # the arbiter switches.
        self.assertEqual(self.ha.calls("switch/turn_off"), [{"entity_id": "switch.car"}])
        self.assertEqual(self.ha.state("switch.heater"), "on")

    # T-FAKEHA-5 verifies SAF-F-006 / HA-D-001 (unavailable)
    def test_unavailable_sensor_raises_updater_exception(self):
        """
        A sensor reported 'unavailable' makes the loop raise HomeStateUpdaterException
        (run() catches it).
        """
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

    def test_notification_id_is_stable_per_message(self):
        """The same message replaces its previous notification in HA, not stacks up."""
        self.init(self.conf(), now=datetime(2025, 4, 10, 23, 0, 0))
        updater = self.get_network().network_updater
        updater.notify("Same message")
        updater.notify("Same message")
        updater.notify("Other message")
        notifications = {c["message"]: [] for c in self.ha.calls("notify/persistent_notification")}
        for call in self.ha.calls("notify/persistent_notification"):
            notifications[call["message"]].append(call["data"]["notification_id"])
        self.assertEqual(len(set(notifications["Same message"])), 1)
        self.assertEqual(len(notifications["Same message"]), 2)
        self.assertNotEqual(notifications["Same message"][0], notifications["Other message"][0])

    # T-FAKEHA-7 verifies CFG-F-006, HA-D-001 (401)
    def test_wrong_token_is_a_warning(self):
        """Wrong token: the application still exists, with an explicit warning."""
        logs = self.init_with_wrong_token()
        self.assertIn("Unable to access Home Assistance instance", logs)
        self.assertTrue(any("Fail get states of Home-Assistant" in w for w in self.app.warnings))

    # T-FAKEHA-8 verifies QUA-F-004 (secrets not in logs) — F-016
    def test_token_not_in_logs(self):
        """Secrets must not be logged, even when Home-Assistant refuses the token (F-016)."""
        self.assertNotIn(SECRET, self.init_with_wrong_token())

    # T-FAKEHA-9 verifies SAF-F-006 / HA-D-001 (service error)
    def test_failed_service_call_does_not_raise(self):
        """A 500 on switch.turn_on must leave the car off without an exception (F-058)."""
        self.init(self.conf(), now=datetime(2025, 4, 10, 23, 0, 0))
        self.set_nodes_values(["car"], scheduled_durations=[3600])
        self.ha.fail_next("turn_on", status=500)
        self.loop(30)
        self.assertEqual(self.ha.state("switch.car"), "off")

    # T-FAKEHA-11 verifies SAF-F-005 (minPower) — F-012
    def test_min_power_pauses_remaining_time(self):
        """Under minPower: stays on, time paused, one notification, off after off-peak."""
        path = self.conf()
        conf = yaml.safe_load(path.read_text(encoding="utf-8"))
        conf["network"]["nodes"][1]["constraints"] = {"minPower": 1, "minPowerDelay": 60}
        path.write_text(yaml.safe_dump(conf), encoding="utf-8")
        self.ha.add_switch("car", watts=0)  # battery full: on but draws nothing
        self.init(path, now=datetime(2025, 4, 10, 5, 55, 0))
        self.set_nodes_values(["car"], scheduled_durations=[3600])
        schedule = self.nodes["car"].get_schedule()
        for _ in range(4):
            self.loop(30)
        paused = schedule.duration
        for _ in range(3):
            self.loop(30)
        self.assertEqual(schedule.duration, paused)
        self.assertEqual(self.ha.state("switch.car"), "on")
        self.ha.add_switch("car", watts=1800, state="on")  # consumes again
        self.loop(30)
        self.assertEqual(schedule.duration, paused - 30)
        self.ha.add_switch("car", watts=0, state="on")
        for _ in range(4):  # off-peak ends at 06:00
            self.loop(30)
        self.assertEqual(self.ha.calls("switch/turn_off"), [{"entity_id": "switch.car"}])
        msgs = [c["message"] for c in self.ha.calls("notify/persistent_notification")]
        self.assertEqual(len([m for m in msgs if "Offending minPower" in m]), 1)

    # T-FAKEHA-12 verifies SAF-F-001 (power margin) — F-010
    def test_margin_is_reduced_by_each_switch_on(self):
        """With 3000 W available, only one of two 2000 W devices is switched on."""
        self.ha.add_switch("heater", watts=2000)
        self.ha.base_load = 2000  # 6000 - 2000 - marginPower 1000 = 3000 W available
        path = self.conf()
        conf = yaml.safe_load(path.read_text(encoding="utf-8"))
        conf["network"]["nodes"].append(
            {"id": "heater", "class": "switch", "currentPower": "sensor.heater_power",
             "maxPower": 2000, "isOn": "switch.heater", "strategy": "offpeak", "priority": 40})
        path.write_text(yaml.safe_dump(conf), encoding="utf-8")
        self.init(path, now=datetime(2025, 4, 10, 23, 0, 0))
        self.set_nodes_values(["car", "heater"], scheduled_durations=[3600, 3600])
        self.loop(30)
        self.assertEqual(self.ha.calls("switch/turn_on"), [{"entity_id": "switch.car"}])
        self.loop(30)  # next cycle: the running car is counted, still no room
        self.assertEqual(self.ha.calls("switch/turn_on"), [{"entity_id": "switch.car"}])

    # verifies WEB-F-007 (component list used by the configuration assistant)
    def test_list_components(self):
        """listComponents() returns the HA components."""
        self.init(self.conf(), now=datetime(2025, 4, 10, 23, 0, 0))
        self.assertEqual(self.get_network().list_components(), sorted(self.ha.states))

    def test_removed_entity_has_no_stale_value(self):
        """An entity removed from HA raise on use, it's last value is not kept."""
        self.init(self.conf(), now=datetime(2025, 4, 10, 23, 0, 0))
        del self.ha.states["sensor.car_power"]
        self.ha._devices.clear()  # pylint: disable=protected-access
        with patch("time.sleep"), self.assertRaises(HomeStateUpdaterException):
            self.loop(30)
            self.nodes["car"].get_current_power()

    def test_unknown_switch_entity_is_a_warning(self):
        """A typo on 'isOn' doesn't load the node."""
        path = self.conf()
        conf = yaml.safe_load(path.read_text(encoding="utf-8"))
        conf["network"]["nodes"][1]["isOn"] = "switch.cra"
        path.write_text(yaml.safe_dump(conf), encoding="utf-8")
        self.init(path, now=datetime(2025, 4, 10, 23, 0, 0))
        self.assertNotIn("car", self.nodes)
        self.assertTrue(any("Unknown HomeAssistant device" in w for w in self.app.warnings))


if __name__ == '__main__':
    unittest.main()
