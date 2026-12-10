"""
SQLite implementation of the persistence repository.
Timestamps are stored as integers (seconds since epoch).
"""
import sqlite3
import threading
from datetime import datetime

from .migrations import migrate
from .models import (
    EventDB, EventType, NetworkSnapshot, PriceDB, RecordDB, SampleDB
)
from .repository import Repository


class WrongSqlType(Exception):
    """
    Raised when asked to iterate on an unknown kind of rows.
    """


def _ts(value):
    """
    datetime => integer timestamp (None stay None)
    """
    return None if value is None else int(value.timestamp())


def _dt(value):
    """
    integer timestamp => datetime
    """
    return datetime.fromtimestamp(value)


class SqliteIterator:
    """
    Used to iterate over rows
    """
    def __init__(self, cursor, rowtype):
        self._cursor = cursor
        self._type = rowtype

    def __iter__(self):
        return self

    def __next__(self):
        """
        Return next item. Use it after get_records() in while.
        """
        row = self._cursor.fetchone()
        if row is None:
            raise StopIteration
        if self._type is RecordDB:
            return RecordDB(row["id"], _dt(row["timestamp"]), row["type"], row["device"],
                row["subtype"], row["step"], row["value"])
        raise WrongSqlType(f"Unknown Iterator type : {self._type}")


class SqliteRepository(Repository):
    """
    Store OpenHEMS datas in a SQLite file (or ":memory:").
    The connection is shared between threads (core loop, tests), protected by a lock.
    """

    def __init__(self, filename: str = "openhems.sqlite3"):
        self._lock = threading.RLock()
        self.connection: sqlite3.Connection = sqlite3.connect(
            filename, check_same_thread=False)
        self.connection.row_factory = sqlite3.Row
        # Only effective on a new database : freed pages can then be given back to the disk.
        self.connection.execute("PRAGMA auto_vacuum=INCREMENTAL")
        migrate(self.connection)

    def close(self):
        """
        Close the database.
        """
        with self._lock:
            self.connection.close()

    def commit(self):
        with self._lock:
            self.connection.commit()

    def save_snapshot(self, snapshot: NetworkSnapshot):
        with self._lock:
            self.connection.execute(
                "INSERT INTO network_snapshot (timestamp, network_json) VALUES (?, ?)",
                (_ts(snapshot.timestamp), snapshot.network_json))

    def save_event(self, event: EventDB):
        with self._lock:
            self.connection.execute(
                "INSERT INTO event (timestamp, event_type, device, action, source, reason) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (_ts(event.timestamp), event.type.value, event.device, event.action,
                    event.source, event.reason))

    def save_record(self, record: RecordDB):
        with self._lock:
            self.connection.execute(
                "INSERT INTO record (timestamp, type, device, subtype, step, value) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (_ts(record.timestamp), record.type or "", record.device,
                    record.subtype, record.step, record.value))

    def save_sample(self, sample: SampleDB):
        with self._lock:
            self.connection.execute(
                "INSERT INTO sample (timestamp, node, kind, power, is_on) VALUES (?, ?, ?, ?, ?)",
                (_ts(sample.timestamp), sample.node, sample.kind, sample.power,
                    None if sample.is_on is None else int(sample.is_on)))

    def save_price(self, price: PriceDB):
        with self._lock:
            self.connection.execute(
                "INSERT INTO price (timestamp, buy, sell) VALUES (?, ?, ?)",
                (_ts(price.timestamp), price.buy, price.sell))

    @staticmethod
    def _where(conditions):
        """
        conditions: list of (sql, value) where value None means "no condition".
        Return (where clause, parameters).
        """
        used = [(sql, value) for sql, value in conditions if value is not None]
        if not used:
            return "", ()
        return " WHERE " + " AND ".join(sql for sql, _ in used), tuple(v for _, v in used)

    def _select(self, table, conditions, order="timestamp, id"):
        where, params = self._where(conditions)
        with self._lock:
            return self.connection.execute(
                f"SELECT * FROM {table}{where} ORDER BY {order}", params).fetchall()

    def get_samples(self, node=None, start=None, end=None):
        rows = self._select("sample", [
            ("node=?", node), ("timestamp>=?", _ts(start)), ("timestamp<=?", _ts(end))])
        return [SampleDB(r["id"], _dt(r["timestamp"]), r["node"], r["kind"], r["power"],
            None if r["is_on"] is None else bool(r["is_on"])) for r in rows]

    def get_prices(self, start=None, end=None):
        rows = self._select("price", [
            ("timestamp>=?", _ts(start)), ("timestamp<=?", _ts(end))])
        return [PriceDB(r["id"], _dt(r["timestamp"]), r["buy"], r["sell"]) for r in rows]

    def get_events(self, device=None, start=None, end=None):
        rows = self._select("event", [
            ("device=?", device), ("timestamp>=?", _ts(start)), ("timestamp<=?", _ts(end))])
        return [EventDB(r["id"], _dt(r["timestamp"]), EventType(r["event_type"]), r["device"],
            r["action"], r["source"], r["reason"]) for r in rows]

    def get_records(self, type, device, subtype=None):  # pylint: disable=redefined-builtin
        with self._lock:
            cursor = self.connection.execute(
                "SELECT * FROM record WHERE type=? AND device=? AND subtype=? ORDER BY id",
                (type, device, subtype))
        return SqliteIterator(cursor, RecordDB)

    HISTORY_TABLES = ("sample", "price", "event", "record", "optimization_run")

    def purge(self, before):
        limit = _ts(before)
        with self._lock:
            for table in self.HISTORY_TABLES:
                self.connection.execute(f"DELETE FROM {table} WHERE timestamp<?", (limit,))
            self.connection.commit()
            self._release_space()

    def _release_space(self):
        """
        Give freed pages back to the disk (the file would never shrink otherwise).
        """
        # The pages are freed while we read the result.
        self.connection.execute("PRAGMA incremental_vacuum").fetchall()
        self.connection.commit()

    def size(self):
        """
        Size in bytes of the datas stored (without free pages).
        """
        with self._lock:
            pageSize = self.connection.execute("PRAGMA page_size").fetchone()[0]
            pages = self.connection.execute("PRAGMA page_count").fetchone()[0]
            free = self.connection.execute("PRAGMA freelist_count").fetchone()[0]
        return pageSize * (pages - free)

    def purge_to_size(self, max_bytes, fraction=0.1):
        """
        While the database is bigger than max_bytes, delete the oldest 'fraction'
        (of the time covered) of the history.
        :return: Number of rounds of deletion done.
        """
        rounds = 0
        while self.size() > max_bytes and rounds < 50:
            with self._lock:
                row = self.connection.execute(
                    "SELECT MIN(timestamp), MAX(timestamp) FROM sample").fetchone()
                if row[0] is None: # No more samples : the rest is small, can't do better.
                    break
                cutoff = row[0] + max(1, int((row[1] - row[0]) * fraction))
                for table in self.HISTORY_TABLES:
                    self.connection.execute(
                        f"DELETE FROM {table} WHERE timestamp<?", (cutoff,))
                self.connection.commit()
                self._release_space()
            rounds += 1
        return rounds

    def save_forecast(self, forecast):
        with self._lock:
            self.connection.execute(
                "INSERT INTO forecast (source, timestamp, valid_from, valid_to, payload_json) "
                "VALUES (?, ?, ?, ?, ?)",
                (forecast.source, _ts(forecast.timestamp), _ts(forecast.valid_from),
                    _ts(forecast.valid_to), forecast.payload_json))

    def save_optimization(self, optimization):
        with self._lock:
            cursor = self.connection.execute(
                "INSERT INTO optimization_run "
                "(timestamp, finished_at, strategy, duration_ms, score) VALUES (?, ?, ?, ?, ?)",
                (_ts(optimization.timestamp), _ts(optimization.finished_at),
                    optimization.strategy, optimization.duration_ms, optimization.score))
            self.connection.commit()
            return cursor.lastrowid
