---
id: OHEMS-PER-D-001
name: Persistence (current, inactive state)
level: L4
document: SDD
status: DRAFT
origin: reverse-engineered
refines: [INT-F-005, ARC-C-013]
---

# OHEMS-PER-D-001 — Persistence

> Describes the **current** (unfinished) code. The target design is the pending OpenSpec change `add-timeline-persistence` (outside this specification).

## Structures — OBSERVED

Models: `NetworkSnapshot(id, timestamp, network_json)`, `EventDB(id, timestamp, type: SWITCH_ON=0|SWITCH_OFF=1, device, action, source, reason)`, `RecordDB(id, timestamp, type, device, subtype, step, value)` (sensor sample of a device, subtype ON/OFF, step = on/off cycle number), `ForecastDB`, `OptimizationRun`.
Schema (`migrations.py`): tables `network_snapshot`, `forecast`, `optimization_run`, `decision`, `event`, `record`; **`event` and `record` contain `device: TEXT`-style columns, invalid SQL** (F-002); `migrate()` is never called (F-001).
Repository (SQLite file; rows as `sqlite3.Row`): `save_snapshot`, `save_event`, `save_record` (timestamps stored as integer epoch seconds), `commit`, `get_records(type, device, subtype)` (ordered by id; iterator of `RecordDB`), `save_forecast`, `save_optimization` (both use fields that do not exist on the models, never called). The constructor registers datetime adapters that print debug lines.

## DB server — OBSERVED

Created by the core; reads `server.db.path` (None → computation that raises `TypeError`, F-003) and `server.db.loop_delay` (default 120; the shipped key is `loopDelay`, F-003). `loop(now)` **returns `True` immediately**; the code after it (increment cycle, honour `enable()`, save a snapshot every `loop_delay` s, flush queued events/records, `commit`) is unreachable. `raise_event()` / `record()` queue items; `enable(bool)` toggles. A process-wide instance is reachable with `getInstance()`.

`Recorder(tablename)` (used by FeedbackSwitch): `newStep(device, type)`, `record(value, now)` (queues a `RecordDB` unless no step was started), `getDatas(device, type)` → list (one per step) of `(seconds since step start, value)`. `getDatas` queries the DB directly and therefore raises `sqlite3.OperationalError: no such table: record` today (observed in test T-FEEDBACK-1).
