#!/usr/bin/env python3
"""
History : power, prices and switching decisions are recorded in the database.
Scenarios use the fake Home-Assistant (tests/utils/fake_ha.py), like test_fake_ha.py.
"""
import os
import shutil
import sqlite3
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
from openhems.modules.persistence import (
    SqliteRepository, EventDB, EventType, SampleDB, PriceDB, RecordDB
)

NIGHT = datetime(2025, 4, 10, 23, 0, 0)  # Off-peak (22h-6h)
DAY = datetime(2025, 4, 10, 12, 0, 0)


class TestRepository(unittest.TestCase):
    """The SQLite repository alone."""

    def setUp(self):  # pylint: disable=invalid-name
        self.repo = SqliteRepository(":memory:")
        self.addCleanup(self.repo.close)

    def test_samples_prices_events(self):
        """What is saved can be read back, filtered by node/time."""
        t0 = datetime(2025, 4, 10, 23, 0, 0)
        for i in range(3):
            t = t0 + timedelta(minutes=i)
            self.repo.save_sample(SampleDB(None, t, "car", "switch", 1800.0*i, i>0))
            self.repo.save_sample(SampleDB(None, t, "linky", "publicpowergrid", 300.0, None))
            self.repo.save_price(PriceDB(None, t, 0.1, None))
        self.repo.save_event(EventDB(
            None, t0, EventType.SWITCH_ON, "car", "SWITCH(on)", "offpeak", "because"))
        self.repo.commit()
        cars = self.repo.get_samples(node="car")
        self.assertEqual([s.power for s in cars], [0.0, 1800.0, 3600.0])
        self.assertEqual([s.is_on for s in cars], [False, True, True])
        self.assertEqual(self.repo.get_samples(node="linky")[0].is_on, None)
        self.assertEqual(len(self.repo.get_samples(start=t0+timedelta(minutes=1))), 4)
        self.assertEqual(len(self.repo.get_samples(end=t0)), 2)
        prices = self.repo.get_prices()
        self.assertEqual([(p.buy, p.sell) for p in prices], [(0.1, None)]*3)
        events = self.repo.get_events(device="car")
        self.assertEqual(len(events), 1)
        self.assertEqual((events[0].type, events[0].source, events[0].reason, events[0].timestamp),
            (EventType.SWITCH_ON, "offpeak", "because", t0))
        self.assertEqual(self.repo.get_events(device="other"), [])

    def test_records(self):
        """Records used to model devices come back by device/subtype, in order."""
        t0 = datetime(2025, 4, 10, 23, 0, 0)
        for i in range(3):
            self.repo.save_record(RecordDB(None, t0+timedelta(seconds=i), "FeedbackSwitch",
                "pump", "ON", 1, 12.0+i))
        self.repo.save_record(RecordDB(None, t0, "FeedbackSwitch", "pump", "OFF", 2, 20.0))
        rows = list(self.repo.get_records("FeedbackSwitch", "pump", "ON"))
        self.assertEqual([r.value for r in rows], [12.0, 13.0, 14.0])
        self.assertEqual(rows[1].timestamp, t0+timedelta(seconds=1))

    def test_purge_and_reopen(self):
        """Old datas are deleted; an existing database can be opened again."""
        old = datetime(2024, 1, 1)
        new = datetime(2025, 4, 10)
        for t in (old, new):
            self.repo.save_sample(SampleDB(None, t, "car", "switch", 1.0, True))
            self.repo.save_price(PriceDB(None, t, 0.1, 0.0))
            self.repo.save_event(EventDB(None, t, EventType.SWITCH_OFF, "car", "a", "s", None))
        self.repo.purge(datetime(2025, 1, 1))
        self.assertEqual([s.timestamp for s in self.repo.get_samples()], [new])
        self.assertEqual([p.timestamp for p in self.repo.get_prices()], [new])
        self.assertEqual([e.timestamp for e in self.repo.get_events()], [new])
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "db.sqlite3")
            first = SqliteRepository(path)
            first.save_sample(SampleDB(None, new, "car", "switch", 1.0, True))
            first.commit()
            first.close()
            second = SqliteRepository(path)  # tables already exist
            self.assertEqual(len(second.get_samples()), 1)
            second.close()


class TestRollingHistory(unittest.TestCase):
    """The history is rolling : the database can't grow indefinitely."""

    @staticmethod
    def fill(repo, days, start=datetime(2025, 1, 1), step=600):
        """Save a sample (and a record) every 'step' seconds for 'days' days."""
        for i in range(days * 86400 // step):
            t = start + timedelta(seconds=i * step)
            for node in ("a", "b", "c"):
                repo.save_sample(SampleDB(None, t, node, "switch", 1234.5, True))
            repo.save_record(RecordDB(None, t, "FeedbackSwitch", "pump", "ON", 1, 12.0))
        repo.commit()

    def test_purge_also_cleans_records_and_gives_space_back(self):
        """Deleting old history shrinks the file (SQLite doesn't do it by itself)."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "db.sqlite3"
            repo = SqliteRepository(str(path))
            self.fill(repo, days=10)
            full = path.stat().st_size
            repo.purge(datetime(2025, 1, 10))
            self.assertLess(path.stat().st_size, full / 2)  # 1 day kept of 10
            self.assertEqual(min(s.timestamp for s in repo.get_samples()), datetime(2025, 1, 10))
            records = list(repo.get_records("FeedbackSwitch", "pump", "ON"))
            self.assertEqual(min(r.timestamp for r in records), datetime(2025, 1, 10))
            repo.close()

    def test_purge_to_size_keeps_the_newest(self):
        """Over the size limit, the oldest history is deleted, never the newest."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "db.sqlite3"
            repo = SqliteRepository(str(path))
            self.fill(repo, days=10)
            limit = repo.size() // 3
            self.assertGreater(repo.purge_to_size(limit), 0)
            self.assertLessEqual(repo.size(), limit)
            self.assertLessEqual(path.stat().st_size, limit * 1.2)
            times = [s.timestamp for s in repo.get_samples(node="a")]
            self.assertEqual(max(times), datetime(2025, 1, 10, 23, 50))  # last one
            self.assertGreater(min(times), datetime(2025, 1, 1))
            self.assertEqual(repo.purge_to_size(limit), 0)  # Nothing more to do
            repo.close()


class TestHistory(utils.TestStrategy):
    """Core + fake Home-Assistant: what is recorded while OpenHEMS runs."""

    def setUp(self):  # pylint: disable=invalid-name
        self._tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self._tmp)
        env = patch.dict(os.environ, {"NO_PROXY": "127.0.0.1"})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("SUPERVISOR_TOKEN", None)
        self.ha = FakeHA(token="token")
        self.ha.add_switch("car", watts=1800)
        self.ha.start()
        self.addCleanup(self.ha.stop)

    def conf(self, **db):
        """Configuration for self.ha, with the 'server.db' section 'db'."""
        path = ha_config(Path(self._tmp) / "openhems.yaml", self.ha)
        if db:
            conf = yaml.safe_load(path.read_text(encoding="utf-8"))
            conf["server"]["db"] = db
            path.write_text(yaml.safe_dump(conf), encoding="utf-8")
        return path

    def test_database_path(self):
        """Default and relative paths are relative to the configuration file, not to '.'."""
        for db in ({}, {"path": "sub-openhems.sqlite3"}, {"path": "openhems.sqlite3"}):
            with self.subTest(db=db):
                self.init(self.conf(**db), now=NIGHT)
                name = db.get("path", "openhems.sqlite3")
                self.assertTrue((Path(self._tmp) / name).exists())
                self.app.server.getBDServer().close()

    def repo(self):
        """The repository used by the server."""
        return self.app.server.getBDServer().getRepository()

    def test_power_prices_and_decisions(self):
        """Offpeak switches the car on: power, price and the decision are in the DB."""
        self.init(self.conf(loopDelay=30), now=NIGHT)
        self.set_nodes_values(["car"], scheduled_durations=[3600])
        self.loop(30)
        self.loop(30)
        # Decision, with who and why
        events = self.repo().get_events(device="car")
        self.assertEqual(len(events), 1)
        self.assertEqual((events[0].type, events[0].action, events[0].source),
            (EventType.SWITCH_ON, "SWITCH(on)", "offpeak"))
        self.assertIn("Scheduled", events[0].reason)
        self.assertEqual(events[0].timestamp, NIGHT+timedelta(seconds=30))
        # Power of the car and the grid
        car = self.repo().get_samples(node="car")
        self.assertEqual([(s.is_on, s.power) for s in car][:1], [(False, 0.0)])
        self.assertEqual((car[-1].is_on, car[-1].power, car[-1].kind), (True, 1800.0, "switch"))
        grid = self.repo().get_samples(node="linky")
        self.assertEqual(grid[-1].kind, "publicpowergrid")
        self.assertEqual(grid[-1].power, 300.0+1800.0)
        # Prices (off-peak price is the default price of the contract)
        prices = self.repo().get_prices()
        self.assertEqual(len(prices), len(car))
        self.assertEqual((prices[-1].buy, prices[-1].sell), (0.1, 0.0))
        # It is really saved on disk, not only in memory.
        with sqlite3.connect(Path(self._tmp)/"openhems.sqlite3") as db:
            self.assertEqual(db.execute("select count(*) from event").fetchone()[0], 1)

    def test_peak_price(self):
        """The price recorded follows the contract."""
        self.init(self.conf(), now=DAY)
        self.loop(30)
        self.assertEqual(self.repo().get_prices()[-1].buy, 0.2)

    def test_sample_every_loop_delay(self):
        """Power is not recorded at each loop but each loopDelay seconds."""
        self.init(self.conf(loopDelay=120), now=NIGHT)
        for _ in range(8):  # 8 x 30 s = 240 s after init
            self.loop(30)
        times = [s.timestamp for s in self.repo().get_samples(node="car")]
        self.assertEqual(times, [NIGHT+timedelta(seconds=s) for s in (0, 120, 240)])

    def test_overload_decision(self):
        """The device switched off because of overload is recorded with the reason."""
        self.init(self.conf(), now=NIGHT)
        self.ha.set_state("switch.car", "on")
        self.ha.base_load = 5000
        self.loop(30)
        events = [e for e in self.repo().get_events(device="car")
                  if e.type==EventType.SWITCH_OFF]
        self.assertEqual([(e.source, e.reason) for e in events],
            [("overload", "Missing power margin")])

    def test_external_change(self):
        """A switch changed outside of OpenHEMS is recorded as external."""
        self.init(self.conf(loopDelay=30), now=DAY)
        self.ha.set_state("switch.car", "on")
        self.loop(30)
        events = self.repo().get_events(device="car")
        self.assertEqual([(e.type, e.source) for e in events],
            [(EventType.SWITCH_ON, "external")])

    def test_retention(self):
        """Server purges history older than retentionDays, about once a day."""
        self.init(self.conf(loopDelay=30, retentionDays=2), now=NIGHT)
        self.loop(30)
        old = len(self.repo().get_samples())
        self.assertGreater(old, 0)
        self.loop(now=NIGHT+timedelta(days=1))  # Less than the retention : all is kept
        self.assertEqual(self.repo().get_samples(end=NIGHT+timedelta(seconds=30))[0].timestamp, NIGHT)
        self.loop(now=NIGHT+timedelta(days=3))  # Older than 2 days are deleted
        samples = self.repo().get_samples(node="car")
        self.assertEqual([s.timestamp for s in samples],
            [NIGHT+timedelta(days=1), NIGHT+timedelta(days=3)])
        self.assertEqual(len(self.repo().get_prices()), 2)

    def test_max_size(self):
        """Over maxSizeMB the server deletes the oldest history."""
        self.init(self.conf(loopDelay=30), now=NIGHT)
        repo = self.repo()
        for i in range(6000):  # 2 days of history, saved at once
            repo.save_sample(SampleDB(
                None, NIGHT - timedelta(seconds=30*i), "car", "switch", 1800.0, True))
        repo.commit()
        full = repo.size()
        self.app.server.getBDServer()._maxSize = full // 2  # pylint: disable=protected-access
        with self.assertLogs(level="WARNING") as logs:
            self.loop(now=NIGHT+timedelta(days=1))
        self.assertIn("server.db.maxSizeMB", "\n".join(logs.output))
        self.assertLessEqual(repo.size(), full // 2)
        samples = repo.get_samples(node="car")
        self.assertEqual(samples[-1].timestamp, NIGHT+timedelta(days=1))  # newest kept
        self.assertGreater(samples[0].timestamp, NIGHT - timedelta(seconds=30*6000))

    def test_disabled(self):
        """enabled: false => nothing is recorded, nothing is created."""
        self.init(self.conf(enabled=False), now=NIGHT)
        self.set_nodes_values(["car"], scheduled_durations=[3600])
        self.loop(30)
        self.assertEqual(self.ha.state("switch.car"), "on")  # Still works
        self.assertIsNone(self.repo())
        self.assertFalse((Path(self._tmp)/"openhems.sqlite3").exists())

    def test_unusable_database_does_not_stop_openhems(self):
        """A database which can't be opened gives an error, but the car is switched on."""
        path = str(Path(self._tmp) / "missing-dir" / "db.sqlite3")
        with self.assertLogs(level="ERROR") as logs:
            self.init(self.conf(path=path), now=NIGHT)
        self.assertIn("history is not recorded", "\n".join(logs.output))
        self.set_nodes_values(["car"], scheduled_durations=[3600])
        self.loop(30)
        self.assertEqual(self.ha.state("switch.car"), "on")


if __name__ == '__main__':
    unittest.main()
