#!/usr/bin/env python3
"""
The arbiter is the only one which gives orders to devices :
strategies only send requests (see src/openhems/modules/arbiter/arbiter.py).
Scenarios use the fake Home-Assistant (tests/utils/fake_ha.py).
"""
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
# pylint: disable=wrong-import-position, import-error
sys.path.append(str(Path(__file__).parents[0]))
import utils
from utils.fake_ha import FakeHA, ha_config

NIGHT = datetime(2025, 4, 10, 23, 0, 0)  # Off-peak (22h-6h)


def grid():
    """The public grid node : 6000 W, margin 1000 W"""
    return {"id": "linky", "class": "PublicPowerGrid", "currentPower": "sensor.grid_power",
            "maxPower": 6000, "minPower": 0, "marginPower": 1000,
            "contract": {"class": "generic", "hoursRanges": ["22h-6h"],
                         "defaultPrice": 0.1, "outRangePrice": 0.2}}


def switch(name, strategy, priority, watts=2000, **kwargs):
    """A switch node (switch.<name>, sensor.<name>_power)"""
    return {"id": name, "class": "switch", "currentPower": f"sensor.{name}_power",
            "maxPower": watts, "isOn": f"switch.{name}", "strategy": strategy,
            "priority": priority} | kwargs


class TestArbiter(utils.TestStrategy):
    """OpenHEMS core + fake Home-Assistant."""

    def setUp(self):  # pylint: disable=invalid-name
        self._tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self._tmp)
        env = patch.dict(os.environ, {"NO_PROXY": "127.0.0.1"})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("SUPERVISOR_TOKEN", None)
        self.ha = FakeHA(token="token")
        self.ha.add_switch("car", watts=2000)
        self.ha.add_switch("heater", watts=2000)
        self.ha.start()
        self.addCleanup(self.ha.stop)

    def start(self, nodes, strategies, now=NIGHT):
        """Init OpenHEMS with this nodes and strategies, return its arbiter."""
        path = ha_config(Path(self._tmp) / "openhems.yaml", self.ha,
            nodes=[grid()]+nodes, strategies=strategies)
        self.init(path, now=now)
        return self.get_network().arbiter

    def new_cycle(self):
        """Read again the Home-Assistant states (Values are cached by cycle)."""
        self.app.server._cycleId += 1  # pylint: disable=protected-access
        self.get_network().updateStates()

    def test_priority_between_strategies(self):
        """The device with the higher priority gets the power margin, whatever the strategy."""
        arbiter = self.start(
            [switch("heater", "first", 40), switch("car", "second", 50)],
            [{"class": "offpeak", "id": "first"}, {"class": "offpeak", "id": "second"}])
        self.ha.base_load = 2000  # 6000 - 2000 - 1000 = 3000 W : room for only one device
        self.set_nodes_values(["car", "heater"], scheduled_durations=[3600, 3600])
        self.loop(30)
        # 'first' is the first strategy, but the car has the highest priority.
        self.assertEqual(self.ha.calls("switch/turn_on"), [{"entity_id": "switch.car"}])
        refused = [d for d in arbiter.decisions if not d.applied]
        self.assertEqual([(d.node, d.source) for d in refused], [("heater", "first")])
        self.assertIn("power margin", refused[0].why)

    def test_first_strategy_has_precedence(self):
        """When two sources disagree about a device, the first strategy of the configuration wins."""
        arbiter = self.start([switch("car", "first", 50)],
            [{"class": "offpeak", "id": "first"}, {"class": "offpeak", "id": "second"}])
        network = self.get_network()
        car = self.nodes["car"]
        self.ha.set_state("switch.car", "on")
        self.new_cycle()
        arbiter.submit(car, True, "second", "I want it")
        arbiter.submit(car, False, "first", "I don't")
        decisions = arbiter.apply()
        self.assertEqual(self.ha.calls("switch/turn_off"), [{"entity_id": "switch.car"}])
        self.assertEqual([(d.node, d.on, d.source, d.applied) for d in decisions],
            [("car", True, "second", False), ("car", False, "first", True)])
        self.assertIn("'first' has precedence", decisions[0].why)
        # The opposite order of configuration, the opposite decision.
        self.ha.set_state("switch.car", "on")
        self.new_cycle()
        network.arbiter.setPrecedence(["second", "first"])
        arbiter.submit(car, True, "second")
        arbiter.submit(car, False, "first")
        arbiter.apply()
        self.assertEqual(len(self.ha.calls("switch/turn_off")), 1)  # no more
        self.assertEqual(self.ha.state("switch.car"), "on")

    def test_last_request_of_a_source_wins(self):
        """A source can change its mind during the cycle."""
        arbiter = self.start([switch("car", "offpeak", 50)], [{"class": "offpeak", "id": "offpeak"}])
        car = self.nodes["car"]
        arbiter.submit(car, False, "offpeak")
        arbiter.submit(car, True, "offpeak")
        arbiter.apply()
        self.assertEqual(self.ha.state("switch.car"), "on")

    def test_deactivated_device_is_not_switched_on(self):
        """A device deactivated for security is never switched on."""
        arbiter = self.start([switch("car", "offpeak", 50)], [{"class": "offpeak", "id": "offpeak"}])
        car = self.nodes["car"]
        car.setActivate(False)
        arbiter.submit(car, True, "offpeak")
        decisions = arbiter.apply()
        self.assertEqual(self.ha.calls("switch/turn_on"), [])
        self.assertIn("Deactivated", decisions[0].why)

    def test_refused_request_is_forgotten_unless_persistent(self):
        """A refused request is not kept, a persistent one is retried until accepted."""
        arbiter = self.start([switch("car", "offpeak", 50)], [{"class": "offpeak", "id": "offpeak"}])
        car = self.nodes["car"]
        self.ha.base_load = 4500  # 6000 - 4500 - 1000 = 500 W : not enough for the car
        self.new_cycle()
        arbiter.submit(car, True, "offpeak")
        arbiter.submit(self.nodes["car"], True, "offpeak", persistent=True)
        self.assertFalse(arbiter.apply()[0].applied)
        self.ha.base_load = 300
        self.new_cycle()
        decisions = arbiter.apply()  # Nobody asked again : the persistent request is retried
        self.assertEqual(self.ha.calls("switch/turn_on"), [{"entity_id": "switch.car"}])
        self.assertEqual([d.applied for d in decisions], [True])
        # A request which is not persistent is not retried.
        self.ha.set_state("switch.car", "off")
        self.new_cycle()
        self.assertEqual(arbiter.apply(), [])
        self.assertEqual(self.ha.state("switch.car"), "off")

    def test_end_of_offpeak_is_retried_until_constraints_allow_it(self):
        """
        The offpeak strategy asks to switch off once. The device has to stay on minDurationOn
        seconds : the arbiter retries until it can be switched off.
        """
        self.start([switch("car", "offpeak", 50, constraints={"minDurationOn": 600})],
            [{"class": "offpeak", "id": "offpeak"}], now=datetime(2025, 4, 10, 5, 58, 0))
        self.set_nodes_values(["car"], scheduled_durations=[3600])
        self.loop(30)  # 05:58:30 : switch on
        self.assertEqual(self.ha.state("switch.car"), "on")
        for _ in range(8):  # until 06:02:30 : off-peak is over, but on since only 4 minutes
            self.loop(30)
        self.assertEqual(self.ha.calls("switch/turn_off"), [])
        self.assertEqual(self.ha.state("switch.car"), "on")
        for _ in range(12):  # until 06:08:30 : minDurationOn elapsed
            self.loop(30)
        self.assertEqual(self.ha.calls("switch/turn_off"), [{"entity_id": "switch.car"}])
        self.assertEqual(self.ha.state("switch.car"), "off")
        for _ in range(4):  # Done : no more order
            self.loop(30)
        self.assertEqual(len(self.ha.calls("switch/turn_off")), 1)

    def test_strategies_do_not_switch_devices_themselves(self):
        """Between the request of a strategy and the end of the cycle, nothing is switched."""
        self.start([switch("car", "offpeak", 50)], [{"class": "offpeak", "id": "offpeak"}])
        strategy = self.app.server.strategies[0]
        self.set_nodes_values(["car"], scheduled_durations=[3600])
        strategy.updateNetwork(30, self._now)
        self.assertEqual(self.ha.calls("switch/turn_on"), [])
        self.get_network().arbiter.apply()
        self.assertEqual(self.ha.calls("switch/turn_on"), [{"entity_id": "switch.car"}])

    def test_overload_is_not_arbitrated(self):
        """Safety is immediate : strategies requests (and their order) don't matter."""
        self.start([switch("car", "offpeak", 50)], [{"class": "offpeak", "id": "offpeak"}])
        self.ha.set_state("switch.car", "on")
        self.ha.base_load = 5000
        self.loop(30)
        self.assertEqual(self.ha.calls("switch/turn_off"), [{"entity_id": "switch.car"}])
        self.assertFalse(self.nodes["car"].isActivate())

    def test_overload_does_not_reorder_nodes(self):
        """After an overload, the network still gives the switches by decreasing priority."""
        self.start([switch("car", "offpeak", 50), switch("heater", "offpeak", 40)],
            [{"class": "offpeak", "id": "offpeak"}])
        self.ha.set_state("switch.car", "on")
        self.ha.set_state("switch.heater", "on")
        self.ha.base_load = 5000
        self.loop(30)
        self.assertEqual([n.id for n in self.get_network().getAll("switch")], ["car", "heater"])


if __name__ == '__main__':
    unittest.main()
