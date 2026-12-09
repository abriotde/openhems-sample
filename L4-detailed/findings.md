---
id: OHEMS-FND-001
name: Findings register
level: L4
status: DRAFT
origin: reverse-engineered
---

# OHEMS-FND-001 — Findings register

Anomalies, doc-vs-code contradictions and probable bugs found while reverse-engineering. None is a requirement (§8.1). All decisions are `OPEN`. IDs are stable, not contiguous. Severity: H (safety/security/data), M (feature broken), L (minor). "Evidence": **run** = reproduced by running code during this analysis; **read** = from source reading only (probable).

| ID | Sev | Finding | Evidence | Handled in | Decision |
|---|---|---|---|---|---|
| F-001 | M | Persistence is inactive: `OpenHEMSDBServer.loop()` begins with `return True`; `migrate()` is never called, so no table exists. FeedbackSwitch EVAL mode then fails in `Recorder.getDatas` with `no such table: record`. | run: `test_feedbackswitch_cycle` fails with `sqlite3.OperationalError: no such table: record` (sqlite.py:107) | PER-D-001, INT-F-005 | OPEN |
| F-002 | M | Schema SQL invalid: columns written `device: TEXT`, `action: TEXT`, … (colon) in tables `event`, `record`. | read | PER-D-001 | OPEN |
| F-003 | M | DB config mismatch: code reads `server.db.loop_delay`, defaults/schema define `loopDelay`; default `path` is `""` (SQLite opens a temporary DB) and the None-fallback `Path(__file__).parent[0]` raises `TypeError`. | run: `get("server.db.loop_delay")` → None while `loopDelay` → 120 | config.md, PER-D-001 | OPEN |
| F-004 | L | Debug `print` calls in production paths (SQLite adapters, fake network, `Time`/config loader "No '<secret>'", `ProjectConfiguration.getMaintainers`, `GenericContract.getPeakPrice` prints `SSSS`). | read | – | OPEN |
| F-005 | M | Timeline page opens `timeline_data.json` from the working directory; the only copy is `src/timeline_data.json` (outside the package) ⇒ page fails. | read + `ls` | ipc-web.md, WEB-F-006 | OPEN |
| F-006 | M | JSON schema ≠ core: strategy `class` enum lacks `nosell/nobuy/ratiosellbuy`; node `class` enum lists `PublicPowerGrid, switch, battery, pv, heater, ev` (core: `publicpowergrid, solarpanel, battery, switch`; `pv/heater/ev` unknown); `currentPower`/`maxPower` required for every node (core defaults them); `db.loopDelay` vs code; contract `class` enum `Base/HeuresCreuses` vs code `generic/rteheurescreuses`. YAML valid for the core can be refused by the editor. | read | config.md | OPEN |
| F-007 | H | `Switch.__init__` and `HomeStateUpdater.getSwitch` call `Network.getDefaultStrategy()` when a switch has no `strategy`; the method does not exist ⇒ `AttributeError` at start-up. | read (grep: no definition) | network.md | OPEN |
| F-008 | M | `SolarNoSellStrategy`: `_coefs` is `[]` and is assigned by index (`self._coefs[c-1] = coef`) ⇒ `IndexError` at the first positive coefficient; the test only checks the initial state. | read | strategies.md STR-D-004 | OPEN |
| F-009 | M | `SolarBasedStrategy.isDayTime` assigns `self._nightime = sunParams['sunset']` (probably `_sunset`), returns nothing, so day/night and autonomy ratio are meaningless. | read | strategies.md | OPEN |
| F-010 | L | `EnergyStrategy.getNodes(True)` builds `StrategyNode(node, self.logger)` (2nd arg is `isOn`); `switchOnMax` calls `changed()` with a variable that never becomes True ⇒ the intended margin decrement is dead code. | read | strategies.md | FIXED |
| F-011 | M | `OpenHEMSSchedule.set_schedule`: for a non-int duration the code assigns `timeout = toTypeInt(duration)` instead of `duration`. | run: `set_schedule(10.5)` leaves `duration=10.5`, `timeout=10` | network.md | OPEN |
| F-012 | M | `ApplianceConstraints.check`: min-power message built with `message += (<tuple>)` ⇒ `TypeError` instead of `ConstraintsException(MIN_POWER)`. | run: `TypeError: can only concatenate str (not "tuple") to str` | network.md | FIXED |
| F-013 | L | `Network.getMarginPowerOff` is unused and can loop forever; it reads `elem.maxPower` (attribute does not exist). | read | network.md | OPEN |
| F-014 | H | IPC server: an `update_schedule` with an unknown `id` raises an unhandled `KeyError` that ends the accept thread; every later web request then times out (dashboard dead until restart). Also: single `recv(4096)`/`recv(8192)` truncates large payloads; unknown actions get no reply. | run: after bad id, thread `is_alive()` = False, next `get_schedule` → `TimeoutError` | ipc-web.md | OPEN |
| F-015 | L | Dashboard component calls `update_schedule` on every rerun while the component state holds a node (not only on change); seconds are dropped by the HH:MM input. | read | ipc-web.md | OPEN (ASSUMPTION) |
| F-016 | H | Secrets/privacy: a HA 401 error message (logged and sent as notification) includes the long-lived token; `notify()` hard-codes `device_tracker.2410fpcc5g` (a personal device). | run: token visible in test logs | ha-integration.md | OPEN (token leak fixed; hard-coded device remains) |
| F-017 | H | A real-looking HA long-lived token is committed in `tests/data/openhems.yaml` (seen in test logs). Rotate and remove. | run | – | OPEN |
| F-018 | H | Config-supplied strings are executed with Python `eval` (switch `condition` via Jinja2→`eval`; switchoff `condition`). Anyone who can edit the configuration (web editor has no authentication, F-019) can run code. | read | network.md, strategies.md | OPEN |
| F-019 | H | The web UI (configuration editor, VPN toggle, schedules) has no authentication/authorisation in the code. Exposure depends on deployment (HA ingress / reverse proxy). | read | ipc-web.md | OPEN (ASSUMPTION on deployment) |
| F-020 | L | Docs describe a decision loop that retrieves forecasts and builds a model at each cycle, and a NetworkUpdater that "refreshes forecasts"; only the EMHASS adapter does anything like it. | doc vs code | L1 | OPEN |
| F-021 | L | `docs/configure_nodes.rst` documents a node key `direction`; the code never reads it (always UP). | doc vs read | network.md | OPEN |
| F-023 | L | OffPeak comment announces a 10 % duration margin; not implemented. | read | strategies.md | OPEN |
| F-025 | L | `callAPI` formats an already-interpolated message with `format_map(locals())`; only `KeyError` is caught, a `ValueError` (unbalanced brace in data) would escape. | read | ha-integration.md | OPEN |
| F-028 | L | `data/openhems_default_docker.yaml` uses an obsolete layout (`strategy`, `network.in/out`) and is referenced nowhere. | grep | config.md | OPEN |
| F-029 | M | Contracts: `rtetarifbleu` crashes (`TypeError … unexpected keyword argument 'defaultPrice'`); unknown contract class returns `None` (grid then fails later); generic contract reads `hoursRanges` while defaults/doc use `offpeakhoursranges`; `rteheurescreuses` reads `peakPrice/offpeakPrice/offpeakHoursRanges` whereas defaults use lower-case keys (probable lookup miss). | run (TarifBleu) + read | time-contracts.md | OPEN |
| F-031 | L | `FeedbackSwitch.switchOn` always returns True; the `switchOn` return convention ("state after", truthy = failure when asking off) is easy to misuse. | read | network.md | OPEN |
| F-032 | L | EMHASS debug logging reuses `row` as string then indexes it ⇒ `TypeError` at DEBUG level. | read | strategies.md | OPEN |
| F-033 | L | `EmhassStrategy.apply` returns `True` where other strategies return seconds to sleep. | read | strategies.md | OPEN |
| F-034 | M | Tests depend on external services: `test_emhass_adapter` (real HA URL/token in config; fails here: `'NoneType' object has no attribute 'loop'`), `test_contract_module` (Internet, api-couleur-tempo.fr), `test_offpeak_strategy::test_fake_call_homeassistant` (expects connection errors to 192.168.1.202), `test_streamlit` (starts a server on port 8000). | run: 2 failed, 16 passed | L5 | OPEN |
| F-037 | M | VPN page unusable: `st.session_state.context` is never assigned (`AttributeError`); WireGuard default interface is `wgo` (letter o; docstring says `wg0`). | read | ipc-web.md | OPEN |
| F-045 | M | Defaults declare switch constraints under `constraint:`; code, schema and docs use `constraints:` ⇒ defaults never apply and a user-written `constraint:` block is ignored. | read | network.md | OPEN |
| F-046 | L | "No off-peak hours" checks (`if not self.hoursRanges`) are always false for a `HoursRanges` object (no `__bool__/__len__`); only the "no public grid" case (`[]`) is caught. | read | strategies.md | OPEN |
| F-047 | – | Analysis gap (not a defect): not analysed in depth — `optimization_algorithm.py`, `emhass_adapter.py` and vendored EMHASS, `02_Configuration.py` assistant, `energy_supplier` data, install scripts, Docker/add-on packaging, `FeedbackSwitch` modeliser maths. | – | all | OPEN |
| F-048 | L | Notification summary dates use `%s` in `strftime` (epoch seconds on glibc, not seconds of the minute); `NotificationManager.loop` deletes `timers[<return of notify()>]`, which is `None` for HA/Fake updaters (probable `KeyError` when a timer expires). | read | core-loop.md | OPEN (ASSUMPTION) |
| F-050 | L | `toTypeFloat` regex `^[0-9]+(.[0-9]*)??$` rejects negative numbers (e.g. battery/grid power flowing out) given as strings, and `.` is unescaped. | read | ha-integration.md | OPEN |
| F-051 | L | Fake `SOLAR(x)` passes `x` (a word) to `SolarFeeder` as the number of panels. | read | ha-integration.md | OPEN |
| F-052 | L | `server.htmlRoot` (config, schema, docs "configure HTML root for proxy" in todo) is accepted but ignored: the launcher deletes `html_root` and Streamlit gets no `baseUrlPath`. | read | web-launch.md WEB-D-003 | OPEN |
| F-053 | L | Dead code: `web_pyramid.py` (Pyramid UI, replaced in 0.3.0) is imported nowhere and Pyramid is not a dependency. | run: grep | WEB-C-009 | OPEN |
| F-054 | L | Packaging drift: `systemd/openhems.service` hard-codes `/home/olimex/openhems-sample/...`; Docker label `io.hass.version="0.3.0"` vs project 0.3.5. | read | web-launch.md WEB-D-007 | OPEN |
| F-055 | M | The Streamlit process is unsupervised: `subprocess.run` returns when it exits (crash, port already in use) and the web thread ends silently while the core keeps running; no retry, no message in the UI-less state. | read | WEB-R-005, WEB-D-004 | OPEN |
| F-056 | L | The session file is written inside the package/source tree (`<package>/data/streamlit_session.yaml`): fails on read-only installs and is shared by two instances. It also holds the log path and configuration paths. | read | WEB-D-002 | OPEN |
| F-057 | M | `OpenhemsHTTPServer.stop()` assumes a `Popen` (`proc.pid`); in normal mode `proc` is the `CompletedProcess` of `subprocess.run`, which has no `pid` ⇒ `AttributeError`. | run: `hasattr(subprocess.run(['true']),'pid')` → False | WEB-D-003 | OPEN |
| F-058 | M | A failing `switch.turn_on/turn_off` call (HTTP 500, 401…) makes `HomeAssistantAPI.switchOn` index the error body (a dict) with `[0]` ⇒ `KeyError: 0` out of `Node.switchOn`; the strategy and the loop iteration abort (run() catches it as a generic error, without notification). | run: `test_failed_service_call_does_not_raise` (expected failure) | ha-integration.md | OPEN |

Evidence added by the fake-HA tests (2026-11-19): F-016 (token in 401 logs **and** in the notification payload) = `test_token_not_in_logs`; F-014 = `test_unknown_id_does_not_kill_server`; F-034 is mitigated for the HA driver paths by `tests/utils/fake_ha.py`, but `test_emhass_adapter` still uses a real HA.

## Completeness check (§8.2)

An implementer with L1–L4 only could reproduce the default config, hours-range arithmetic, margin power, loop/safety logic, offpeak/switchoff/nosell algorithms, IPC and dashboard behaviour. They could **not** reproduce: annealing/GENETIC optimiser internals, EMHASS integration, the feedback modeliser's numerical details, the configuration assistant and supplier catalogue, packaging/installation (F-047).
