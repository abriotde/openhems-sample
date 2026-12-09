---
id: OHEMS-RES-D-001
name: Resources, timings and caches
level: L4
document: SDD
status: DRAFT
origin: reverse-engineered
refines: [ARC-R-001, ARC-R-005, QUA-F-006]
---

# OHEMS-RES-D-001 — Resources (SDD resource viewpoint)

All `OBSERVED`. Values are those in code/defaults; the authoritative behaviour is in the referenced documents.

## Processes and threads

| Unit | Kind | Notes |
|---|---|---|
| Main process | OS process | main thread returns after starting two threads |
| Core thread | thread (non-daemon) | IPC server start, then infinite loop (COR-D) |
| IPC accept thread | daemon thread | sequential, one connection at a time; dies on unhandled error (F-014) |
| Launcher thread | thread (non-daemon) | blocks in the Streamlit subprocess (WEB-D-003) |
| Streamlit process | OS process | one per OpenHEMS; one script run per browser interaction |
| EMHASS / optimiser | in-process, CPU-bound, run inside the core loop at their `freq` | may delay the loop (ARC-R-005) |

## External resources

| Resource | Default | Defined in |
|---|---|---|
| HTTP port (web) | 8000 (`server.port`, `-p`) | WEB-D-001 |
| Unix socket | `/tmp/openhems.sock` (`server.socketpath`) | IPC-D |
| Session file | `<package>/data/streamlit_session.yaml` | WEB-D-002 |
| Configuration files | `<repo>/config/openhems.yaml` (+ `.secret.yaml`, timestamped backups) | CFG-D-001 |
| Log file | `server.logfile` or `-l`; daily rotation, 5 backups; none in Docker | CLI-D-001 |
| SQLite file | `server.db.path` (unused today) | PER-D-001 |
| VPN files | `/opt/vpn/{request,response}` (container), `/data/vpn` (host) | WEB-D-007 |
| Docker volumes / port | `/log`, `/app/config`; `EXPOSE 8000` | WEB-D-007 |

## Timings (seconds)

| Item | Value | Where |
|---|---|---|
| Core loop period | `server.loopDelay`, default 30, min 1 | COR-D-001 |
| HA GET / POST timeout | 5 / 15 | HA-D-001 |
| HA error back-off | 2 → ×2 up to 64, halves to min 1 | HA-D-001 |
| Tempo API timeout, retries | 10; 3 tries on HTTP 502 with 2 s pause | TIM-D-001 |
| IPC socket read | single read, 4096 (server) / 8192 (client) bytes; client no timeout set | IPC-D |
| Web readiness probe | 1 s × 30 | WEB-D-003 |
| Notification grouping | 5 min silence, compaction by 8, history 1 day | COR-D-001 |
| VPN helper poll | 10 | WEB-D-007 |
| DB snapshot period (inactive) | `loop_delay` 120 | PER-D-001 |
| Strategy evaluation frequency | default 60 min; emhass 30, annealing 15 (config) | STR-D-001 |

## Caches

HA entity values: once per core cycle; margin power on: once per cycle; Tempo colour: per hour; strategy plan per schedule: until the schedule changes; offpeak ranges list: until the range flips; web: configuration/translations/logger `st.cache_data` (process lifetime), HA component list 1 h. Memory growth: notification history purged daily; recorder queues grow while the DB is inactive (`raise_event`/`record` lists never flushed — `ASSUMPTION`, F-001).
