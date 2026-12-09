#!/usr/bin/env python3
"""
Planner : cost-based planning of scheduled devices (src/openhems/modules/planner), alone
and as a strategy (src/openhems/modules/energy_strategy/planner_strategy.py).
"""
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
import yaml
# pylint: disable=wrong-import-position, import-error
sys.path.append(str(Path(__file__).parents[0]))
import utils
from utils.fake_ha import FakeHA, ha_config
from openhems.modules.persistence import SqliteRepository, SampleDB
from openhems.modules.planner import (
    Slot, Need, HistoryProfile, buildSlots, selectSlots, makePlan
)

T0 = datetime(2025, 4, 10, 18, 0, 0)
HOUR = 3600


def slots_from(prices, sells=None, start=T0, minutes=60):
    """Slots of `minutes`, with these buy prices."""
    delta = timedelta(minutes=minutes)
    return [Slot(start + delta * i, start + delta * (i + 1), price,
                 sells[i] if sells else 0.0) for i, price in enumerate(prices)]


class TestSelectSlots(unittest.TestCase):
    """Choice of slots by dynamic programming."""

    def test_cheapest(self):
        """The cheapest slots are chosen."""
        costs = [5, 1, 4, 2, 3]
        self.assertEqual(selectSlots(costs, [True]*5, 2), [1, 3])

    def test_only_allowed(self):
        """Not allowed slots are never chosen."""
        costs = [5, 1, 4, 2, 3]
        self.assertEqual(selectSlots(costs, [True, False, True, False, True], 2), [2, 4])

    def test_not_enough_room(self):
        """If there are not enough slots, all that we can are taken."""
        self.assertEqual(selectSlots([1, 1, 1], [True, False, True], 3), [0, 2])

    def test_min_run(self):
        """A run can't be shorter than minRun, even if isolated slots are cheaper."""
        costs = [1, 9, 1, 9, 4, 4]
        self.assertEqual(selectSlots(costs, [True]*6, 2), [0, 2])
        self.assertEqual(selectSlots(costs, [True]*6, 2, minRun=2), [4, 5])

    def test_start_penalty(self):
        """A start has a cost : one run of 2 slots is better than 2 runs, if cheap enough."""
        costs = [1, 9, 1, 2, 2]
        self.assertEqual(selectSlots(costs, [True]*5, 2), [0, 2])  # 2
        # Two runs cost 2 + 2 x 1.5 = 5, slots 2 and 3 : 1 + 2 + 1.5 = 4.5
        self.assertEqual(selectSlots(costs, [True]*5, 2, startPenalty=1.5), [2, 3])

    def test_already_on_is_not_a_start(self):
        """Continuing a running device doesn't pay the start penalty."""
        costs = [3, 9, 2, 2]
        self.assertEqual(selectSlots(costs, [True]*4, 1, startPenalty=2), [2])
        self.assertEqual(selectSlots(costs, [True]*4, 1, startPenalty=2, wasOn=True), [0])


class TestMakePlan(unittest.TestCase):
    """Planning of needs on slots with prices."""

    def test_cheapest_hours_before_deadline(self):
        """The car runs the cheapest hours, before its deadline."""
        slots = slots_from([0.2, 0.2, 0.1, 0.1, 0.2, 0.05, 0.05])  # The cheapest are too late
        need = Need("car", 2000, 2 * HOUR, deadline=T0 + timedelta(hours=5))
        plan = makePlan(T0, [need], slots, gridLimit=5000)
        self.assertEqual(plan.periods("car"), [(T0 + timedelta(hours=2), T0 + timedelta(hours=4))])
        self.assertAlmostEqual(plan.cost, 2 * 2 * 0.1)  # 2 kWh/h x 2 h x 0.1
        self.assertEqual(plan.nodes["car"].shortfall, 0)
        self.assertTrue(plan.isOn("car", T0 + timedelta(hours=2, minutes=30)))
        self.assertFalse(plan.isOn("car", T0 + timedelta(hours=1)))
        self.assertFalse(plan.isOn("unknown", T0))

    def test_same_price_as_soon_as_possible(self):
        """Without price difference, the sooner the better."""
        plan = makePlan(T0, [Need("car", 2000, HOUR)], slots_from([0.2]*6), gridLimit=5000)
        self.assertEqual(plan.periods("car"), [(T0, T0 + timedelta(hours=1))])

    def test_solar_surplus_is_cheaper(self):
        """Solar surplus costs the sell price : the sunny slot is chosen, even if the price is higher."""
        slots = slots_from([0.1, 0.1, 0.2, 0.1], sells=[0.0, 0.0, 0.05, 0.0])
        slots[2].solar = 3000  # 3000 W of sun, nothing else consumed
        plan = makePlan(T0, [Need("car", 2000, HOUR)], slots, gridLimit=5000)
        self.assertEqual(plan.periods("car"), [(T0 + timedelta(hours=2), T0 + timedelta(hours=3))])
        self.assertAlmostEqual(plan.cost, 2 * 0.05)

    def test_solar_surplus_is_shared_by_priority(self):
        """The surplus used by a device is not available for the next one."""
        slots = slots_from([0.2, 0.2, 0.2], sells=[0.0, 0.0, 0.0])
        slots[1].solar = 2000
        needs = [Need("heater", 2000, HOUR, priority=40), Need("car", 2000, HOUR, priority=50)]
        plan = makePlan(T0, needs, slots, gridLimit=5000)
        self.assertEqual(plan.periods("car"), [(T0 + timedelta(hours=1), T0 + timedelta(hours=2))])
        self.assertNotEqual(plan.periods("heater"), plan.periods("car"))  # Sun already used

    def test_grid_limit(self):
        """Devices are planned by priority and never ask more than the grid can supply."""
        slots = slots_from([0.1, 0.2, 0.2, 0.2])
        needs = [Need("heater", 2000, HOUR, priority=40), Need("car", 2000, HOUR, priority=50)]
        plan = makePlan(T0, needs, slots, gridLimit=3000)
        self.assertEqual(plan.periods("car"), [(T0, T0 + timedelta(hours=1))])  # Priority
        self.assertEqual(plan.periods("heater"), [(T0 + timedelta(hours=1), T0 + timedelta(hours=2))])
        slots[0].base = 2000  # Others consumers : only 1000 W left in the first slot
        plan = makePlan(T0, needs, slots, gridLimit=3000)
        self.assertNotIn(T0, [start for start, _ in plan.periods("car")])

    def test_deadline_too_close(self):
        """If the deadline is too close, plan all we can and say what is missing."""
        need = Need("car", 2000, 3 * HOUR, deadline=T0 + timedelta(hours=2))
        plan = makePlan(T0, [need], slots_from([0.1]*6), gridLimit=5000)
        self.assertEqual(plan.periods("car"), [(T0, T0 + timedelta(hours=2))])
        self.assertEqual(plan.nodes["car"].shortfall, HOUR)

    def test_current_slot_needs_half_of_it(self):
        """The current slot is usable only if at least half of it is left."""
        slots = slots_from([0.1, 0.2, 0.2])
        need = Need("car", 2000, HOUR)
        self.assertEqual(makePlan(T0 + timedelta(minutes=20), [need], slots, 5000).periods("car"),
            [(T0, T0 + timedelta(hours=1))])
        self.assertEqual(makePlan(T0 + timedelta(minutes=40), [need], slots, 5000).periods("car"),
            [(T0 + timedelta(hours=1), T0 + timedelta(hours=2))])

    def test_build_slots(self):
        """Slots are aligned on the clock and priced at their middle."""
        buy = lambda t: 0.1 if (t.hour>=22 or t.hour<6) else 0.2
        slots = buildSlots(datetime(2025, 4, 10, 21, 40), 2, 30, buy, lambda t: 0.0)
        self.assertEqual([s.start for s in slots], [
            datetime(2025, 4, 10, 21, 30), datetime(2025, 4, 10, 22, 0),
            datetime(2025, 4, 10, 22, 30), datetime(2025, 4, 10, 23, 0)])
        self.assertEqual([s.buy for s in slots], [0.2, 0.1, 0.1, 0.1])


class TestHistoryProfile(unittest.TestCase):
    """Forecast from recorded history."""

    def test_profile(self):
        """Mean by time of the day, other consumptions = grid + solar - devices."""
        repo = SqliteRepository(":memory:")
        self.addCleanup(repo.close)
        now = datetime(2025, 4, 10, 12, 0)
        for day in (1, 2):
            noon = datetime(2025, 4, 10 - day, 12, 10)
            solar = 1000.0 * day  # 1000 W then 2000 W
            repo.save_sample(SampleDB(None, noon, "linky", "publicpowergrid", 500.0, None))
            repo.save_sample(SampleDB(None, noon, "pv", "solarpanel", solar, None))
            repo.save_sample(SampleDB(None, noon, "car", "switch", 1000.0, True))
        # Other time of the day
        repo.save_sample(SampleDB(None, datetime(2025, 4, 9, 3, 0), "pv", "solarpanel", 0.0, None))
        profile = HistoryProfile(30).fit(repo, now, days=7)
        self.assertEqual(profile.solar(datetime(2025, 4, 10, 12, 20)), 1500.0)  # Mean
        self.assertEqual(profile.solar(datetime(2025, 4, 10, 3, 0)), 0.0)
        self.assertIsNone(profile.solar(datetime(2025, 4, 10, 15, 0)))
        # (500 + 1000 - 1000) = 500, (500 + 2000 - 1000) = 1500
        self.assertEqual(profile.base(datetime(2025, 4, 10, 12, 0)), 1000.0)
        self.assertIsNone(HistoryProfile(30).fit(None, now).solar(now))
        # Older than 'days'
        self.assertIsNone(HistoryProfile(30).fit(repo, now, days=0).solar(
            datetime(2025, 4, 10, 12, 0)))


class TestPlannerStrategy(utils.TestStrategy):
    """The strategy with the core and the fake Home-Assistant."""

    def setUp(self):  # pylint: disable=invalid-name
        self._tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self._tmp)
        env = patch.dict(os.environ, {"NO_PROXY": "127.0.0.1"})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("SUPERVISOR_TOKEN", None)
        self.ha = FakeHA(token="token")
        self.ha.add_switch("car", watts=2000)
        self.ha.start()
        self.addCleanup(self.ha.stop)

    def start(self, now, constraints=None, **params):
        """Init OpenHEMS with the planner (Offpeak 22h-6h : 0.1, else 0.2) and a car."""
        path = ha_config(Path(self._tmp) / "openhems.yaml", self.ha,
            strategies=[{"class": "planner", "id": "planner"} | params])
        conf = yaml.safe_load(path.read_text(encoding="utf-8"))
        conf["network"]["nodes"][1]["strategy"] = "planner"
        if constraints:
            conf["network"]["nodes"][1]["constraints"] = constraints
        path.write_text(yaml.safe_dump(conf), encoding="utf-8")
        self.init(path, now=now)
        return self.app.server.strategies[0]

    def test_waits_for_offpeak(self):
        """The car, scheduled 1 hour at 18:00, waits for off-peak hours and is switched off after."""
        self.start(T0)
        self.set_nodes_values(["car"], scheduled_durations=[HOUR],
            scheduled_timeout=[datetime(2025, 4, 11, 7, 0)])
        for hour, minute in ((18, 0), (19, 0), (20, 30), (21, 59)):
            self.loop(now=datetime(2025, 4, 10, hour, minute))
            self.assertEqual(self.ha.state("switch.car"), "off", f"at {hour}:{minute}")
        self.loop(now=datetime(2025, 4, 10, 22, 0, 30))
        self.assertEqual(self.ha.calls("switch/turn_on"), [{"entity_id": "switch.car"}])
        self.assertEqual(self.ha.state("switch.car"), "on")
        self.loop(now=datetime(2025, 4, 10, 22, 30))
        self.assertEqual(self.ha.state("switch.car"), "on")
        self.loop(now=datetime(2025, 4, 10, 23, 5))  # Done : the time elapsed
        self.assertEqual(self.ha.calls("switch/turn_off"), [{"entity_id": "switch.car"}])
        self.assertEqual(self.ha.state("switch.car"), "off")

    def test_deadline_before_offpeak(self):
        """If the deadline is before off-peak hours, the car starts at once."""
        self.start(T0)
        self.set_nodes_values(["car"], scheduled_durations=[HOUR],
            scheduled_timeout=[datetime(2025, 4, 10, 20, 0)])
        self.loop(now=datetime(2025, 4, 10, 18, 0, 30))
        self.assertEqual(self.ha.state("switch.car"), "on")

    def test_plan_is_known_and_recorded(self):
        """The plan is readable, and its execution is traced in the history."""
        strategy = self.start(T0)
        self.set_nodes_values(["car"], scheduled_durations=[HOUR])
        self.loop(now=datetime(2025, 4, 10, 18, 0, 30))
        self.assertEqual(strategy.plan.periods("car"), [
            (datetime(2025, 4, 10, 22, 0), datetime(2025, 4, 10, 23, 0))])
        self.assertAlmostEqual(strategy.plan.cost, 0.2)
        runs = self.app.server.getBDServer().getRepository().connection.execute(
            "select strategy, score from optimization_run").fetchall()
        self.assertEqual([(r[0], round(r[1], 3)) for r in runs], [("planner", 0.2)])

    def test_replan_on_change_and_after_freq(self):
        """A new schedule is planned at once, then the plan is refreshed every 'freq' minutes."""
        strategy = self.start(T0, freq=15)
        with patch.object(strategy, "eval", wraps=strategy.eval) as evaluation:
            self.loop(now=datetime(2025, 4, 10, 18, 1))  # Nothing scheduled
            self.set_nodes_values(["car"], scheduled_durations=[HOUR])
            self.loop(now=datetime(2025, 4, 10, 18, 2))
            self.assertEqual(evaluation.call_count, 1)
            self.loop(now=datetime(2025, 4, 10, 18, 10))
            self.assertEqual(evaluation.call_count, 1)
            self.loop(now=datetime(2025, 4, 10, 18, 20))  # 15 minutes after the plan
            self.assertEqual(evaluation.call_count, 2)

    def test_min_duration_on_makes_one_run(self):
        """With minDurationOn of 1 hour, the car runs in one block of 2 hours."""
        strategy = self.start(T0, constraints={"minDurationOn": HOUR})
        self.set_nodes_values(["car"], scheduled_durations=[2 * HOUR])
        self.loop(now=datetime(2025, 4, 10, 18, 0, 30))
        self.assertEqual(len(strategy.plan.periods("car")), 1)

    def test_other_strategies_requests_go_through_arbiter(self):
        """Orders from the planner are executed by the arbiter, with the planner as source."""
        self.start(T0)
        self.set_nodes_values(["car"], scheduled_durations=[HOUR])
        self.loop(now=datetime(2025, 4, 10, 22, 0, 30))
        events = self.app.server.getBDServer().getRepository().get_events(device="car")
        self.assertEqual([(e.source) for e in events], ["planner"])


if __name__ == '__main__':
    unittest.main()
