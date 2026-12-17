#!/usr/bin/env python3
"""
Ways to program a device : duration, energy (kWh), cycle, cheapest periods.
End to end with the core and the fake Home-Assistant.
"""
import unittest
from datetime import datetime, timedelta
from pathlib import Path
import yaml
from tests import utils
from tests.utils.fake_ha import ha_config
from openhems.modules.network.schedule import ScheduleMode, ScheduleException
from openhems.unix_socket_client import UnixSocketClient
from openhems.unix_socket_server import UnixSocketServer

# Off-peak hours are 22h-6h (0.1), else 0.2
NIGHT = datetime(2025, 4, 10, 23, 0, 0)
NOON = datetime(2025, 4, 10, 12, 0, 0)


class ProgramTest(utils.TestStrategy):
    """Common tools : a 2000 W device 'car'."""
    STRATEGY = "offpeak"
    NODE_CONF = {} # More configuration for the car

    def setUp(self):  # pylint: disable=invalid-name
        """Start a fake Home-Assistant."""
        self.start_fake_ha(car=2000)

    def start(self, now):
        """Init OpenHEMS, return the schedule of the car."""
        path = ha_config(Path(self._tmp) / "openhems.yaml", self.ha,
            strategies=[{"class": self.STRATEGY, "id": self.STRATEGY}])
        conf = yaml.safe_load(path.read_text(encoding="utf-8"))
        conf["network"]["nodes"][0]["minPower"] = -6000
        conf["network"]["nodes"][1] |= {"strategy": self.STRATEGY} | self.NODE_CONF
        path.write_text(yaml.safe_dump(conf), encoding="utf-8")
        self.init(path, now=now)
        self.t0 = now # pylint: disable=attribute-defined-outside-init
        return self.app.server.get_schedule()["car"]

    def at(self, minutes, watts=None):
        """Run a cycle 'minutes' after the start, the car consuming 'watts' when on."""
        if watts is not None:
            self.ha._devices["switch.car"] = ( # pylint: disable=protected-access
                "sensor.car_power", watts)
        self.loop(now=self.t0 + timedelta(minutes=minutes))
        return self.ha.state("switch.car")


class TestEnergy(ProgramTest):
    """Program a number of kWh."""

    def test_stops_when_energy_is_consumed(self):
        """2 kWh at 2000 W is one hour."""
        schedule = self.start(NIGHT)
        schedule = schedule.program("energy", energy=2)
        self.assertEqual(schedule.duration, 3600)
        self.assertEqual(self.at(1), "on")
        self.assertEqual(self.at(31), "on")
        self.assertAlmostEqual(schedule.__json__()["energy"], 1.0, places=1)
        self.at(62)
        self.assertEqual(self.at(63), "off")
        self.assertFalse(schedule.current().is_scheduled())

    def test_counts_real_consumption(self):
        """At half power, it takes twice the time."""
        schedule = self.start(NIGHT)
        schedule = schedule.program("energy", energy=2)
        self.assertEqual(self.at(1), "on")
        self.at(2, watts=1000)
        self.assertEqual(self.at(92), "on")
        self.assertTrue(schedule.is_scheduled())
        self.at(125)
        self.assertEqual(self.at(126), "off")

    def test_invalid(self):
        """Zero or a non-number is refused, and nothing changes."""
        schedule = self.start(NOON)
        for energy in (0, -1, "abc", float("nan"), float("inf")):
            with self.assertRaises(ScheduleException):
                schedule.program("energy", energy=energy)
        self.assertFalse(schedule.current().is_scheduled())


class TestCycle(ProgramTest):
    """Program a cycle, which ends when the device doesn't consume anymore."""

    def program(self, now=NIGHT):
        """A cycle of about one hour, finished after 10 minutes under 5 W."""
        schedule = self.start(now)
        schedule = schedule.program("cycle", duration=3600, idle_delay=600, idle_power=5)
        return schedule

    def test_ends_after_delay_without_power(self):
        """10 minutes without power end the cycle."""
        schedule = self.program()
        self.assertEqual(self.at(1), "on")
        self.assertEqual(self.at(30), "on")
        self.assertEqual(self.at(31, watts=3), "on")  # 1 minute without power
        self.assertEqual(self.at(39), "on")  # 9 minutes
        self.at(41)  # 11 minutes
        self.assertEqual(self.at(42), "off")
        self.assertFalse(schedule.current().is_scheduled())
        self.assertEqual(schedule.current().mode, ScheduleMode.DURATION)

    def test_pause_in_the_cycle(self):
        """A pause shorter than the delay doesn't end the cycle."""
        schedule = self.program()
        self.at(1)
        self.at(2, watts=0)
        self.at(9)
        self.at(10, watts=2000)
        self.at(11)
        self.at(12, watts=0)
        self.assertEqual(self.at(19), "on")
        self.assertTrue(schedule.is_scheduled())

    def test_longer_than_estimated(self):
        """The estimated duration is not a limit."""
        schedule = self.program()
        self.at(1)
        self.assertEqual(self.at(200), "on")
        self.assertTrue(schedule.must_stay_on())

    def test_not_cut_at_the_end_of_offpeak(self):
        """Peak hours begin in the middle of the cycle : it continues, then it's switched off."""
        self.program(datetime(2025, 4, 11, 5, 30))
        self.assertEqual(self.at(1), "on")
        self.assertEqual(self.at(40), "on")  # 06:10
        self.assertEqual(self.at(60), "on")
        self.assertEqual(self.ha.calls("switch/turn_off"), [])
        self.at(61, watts=0)
        self.at(72)
        self.at(73)
        self.assertEqual(self.at(74), "off")

    def test_cancel(self):
        """The user can cancel a running cycle."""
        schedule = self.program()
        self.assertEqual(self.at(1), "on")
        schedule = schedule.program("duration", duration=0)
        self.at(2)
        self.assertEqual(self.at(3), "off")

    def test_safety_is_stronger(self):
        """An over-load still switches off the device."""
        self.program()
        self.assertEqual(self.at(1), "on")
        self.ha.base_load = 5500
        self.assertEqual(self.at(2), "off")

    def test_invalid(self):
        """The delay of a cycle must be positive."""
        schedule = self.start(NOON)
        with self.assertRaises(ScheduleException):
            schedule.program("cycle", duration=3600, idle_delay=0)


class TestCycleDefaultThreshold(ProgramTest):
    """Without configuration, 5 W or less is "no power"."""

    def run_cycle(self, watts, **params):
        """Program a cycle, then let the car consume 'watts' for 15 minutes."""
        schedule = self.start(NIGHT).program("cycle", duration=3600, idle_delay=600, **params)
        self.at(1)
        self.at(2, watts=watts)
        self.at(17)
        return schedule.current().is_scheduled()

    def test_standby_ends_the_cycle(self):
        """5 W is standby."""
        self.assertFalse(self.run_cycle(5))

    def test_above_is_running(self):
        """6 W is working."""
        self.assertTrue(self.run_cycle(6))

    def test_programming_overrides(self):
        """A threshold given for one cycle wins, even 0."""
        self.assertTrue(self.run_cycle(3, idle_power=0))


class TestCycleConfiguredThreshold(ProgramTest):
    """idlePower of the device replaces the default."""
    NODE_CONF = {"idlePower": 1}

    def test_small_charger_is_running(self):
        """3 W would be standby by default, not for this device."""
        schedule = self.start(NIGHT).program("cycle", duration=3600, idle_delay=600)
        self.at(1)
        self.at(2, watts=3)
        self.at(17)
        self.assertTrue(schedule.current().is_scheduled())

    def test_ends_under_its_threshold(self):
        """1 W ends the cycle."""
        schedule = self.start(NIGHT).program("cycle", duration=3600, idle_delay=600)
        self.at(1)
        self.at(2, watts=1)
        self.at(17)
        self.assertFalse(schedule.current().is_scheduled())

    def test_given_to_the_dashboard(self):
        """The dashboard prefills its field with it."""
        self.assertEqual(self.start(NOON).__json__()["idle_power"], 1)


class TestCycleConfiguredDelay(ProgramTest):
    """idleDelay (minutes) of the device replaces the default."""
    NODE_CONF = {"idleDelay": 30}

    def test_delay(self):
        """15 minutes of standby don't end the cycle, 35 do."""
        schedule = self.start(NIGHT).program("cycle", duration=3600)
        self.at(1)
        self.at(2, watts=0)
        self.at(17)
        self.assertTrue(schedule.current().is_scheduled())
        self.at(37)
        self.assertFalse(schedule.current().is_scheduled())


class TestCheapestOffpeak(ProgramTest):
    """Cheapest periods, with the off-peak strategy."""

    def test_runs_all_offpeak_hours_until_cancelled(self):
        """On during off-peak hours, whatever the time it already ran."""
        schedule = self.start(NIGHT)
        schedule = schedule.program("cheapest")
        self.assertEqual(self.at(1), "on")
        self.assertEqual(self.at(360), "on")  # 05:00
        self.at(450)
        self.assertEqual(self.at(451), "off")  # 06:31
        self.assertTrue(schedule.is_scheduled())


class TestCheapestPlanner(ProgramTest):
    """Cheapest periods or solar surplus, with the planner."""
    STRATEGY = "planner"

    def test_follows_prices(self):
        """Off at peak price, on at the lowest price."""
        schedule = self.start(NOON)
        schedule = schedule.program("cheapest")
        self.assertEqual(self.at(1), "off")
        self.assertEqual(self.at(9 * 60), "off")  # 21:00
        self.assertEqual(self.at(10 * 60 + 5), "on")  # 22:05
        self.assertEqual(self.at(17 * 60), "on")  # 05:00
        self.at(18 * 60 + 5)
        self.assertEqual(self.at(18 * 60 + 6), "off")  # 06:06

    def test_surplus(self):
        """At peak price, on if there is solar surplus, even without 'surplus: true'."""
        schedule = self.start(NOON)
        schedule = schedule.program("cheapest")
        self.ha.solar = 3000
        self.assertEqual(self.at(1), "off")
        self.assertEqual(self.at(4), "on")
        self.ha.solar = 0
        self.assertEqual(self.at(5), "on")
        self.at(9)
        self.assertEqual(self.at(10), "off")

    def test_surplus_only_for_this_mode(self):
        """Without 'surplus: true', a device programmed for a duration waits for its plan."""
        schedule = self.start(NOON)
        schedule = schedule.program("duration", duration=3600)
        self.ha.solar = 3000
        self.at(1)
        self.assertEqual(self.at(20), "off")

    def test_until(self):
        """The programming ends at its timeout."""
        schedule = self.start(NIGHT)
        schedule = schedule.program("cheapest", timeout=NIGHT + timedelta(hours=2))
        self.assertEqual(self.at(5), "on")
        self.at(125)
        self.assertEqual(self.at(126), "off")
        self.assertFalse(schedule.current().is_scheduled())
        self.assertEqual(schedule.__json__()["duration"], 0)

    def test_cycle_is_planned_in_one_block(self):
        """A cycle is planned without cut."""
        schedule = self.start(NOON)
        schedule = schedule.program("cycle", duration=3 * 3600, idle_delay=600)
        self.at(1)
        plan = self.app.server.strategies[0].plan
        self.assertEqual(len(plan.periods("car")), 1)


class TestSocket(ProgramTest):
    """Programming from the web interface, through the unix socket."""

    def setUp(self):  # pylint: disable=invalid-name
        """Start OpenHEMS and its socket."""
        super().setUp()
        self.schedule = self.start(NOON)
        path = str(Path(self._tmp) / "t.sock")
        server = UnixSocketServer(self.app.server.get_schedule(), None, socket_path=path)
        server.start()
        self.client = UnixSocketClient(path)

    def test_program(self):
        """The mode and its values go to the core, and come back."""
        self.assertIs(self.client.program_device("car", {"mode": "cycle", "duration": 5400,
            "idle_delay": 300, "idle_power": 2, "timeout": "2025-04-11 07:00"}), True)
        data = self.client.get_schedule()["car"]
        self.assertEqual(data["mode"], "cycle")
        self.assertEqual(data["modes"], ["duration", "energy", "cycle", "cheapest"])
        self.assertEqual((data["duration"], data["idle_delay"], data["idle_power"]), (5400, 300, 2))
        self.assertEqual(data["timeout_dt"], "2025-04-11 07:00")

    def test_error(self):
        """A refused programming comes back with its reason."""
        self.assertEqual(self.client.program_device("car", {"mode": "energy", "energy": 0}),
            "The energy (kWh) must be positive.")

    def test_old_request(self):
        """Requests without mode still program a duration."""
        self.assertIs(self.client.update_schedule("car", 1800, None), True)
        self.assertEqual(self.schedule.current().mode, ScheduleMode.DURATION)
        self.assertEqual(self.schedule.current().duration, 1800)


del ProgramTest  # Not a test by itself

if __name__ == '__main__':
    unittest.main()
