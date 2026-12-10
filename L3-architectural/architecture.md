---
id: OHEMS-ARC-001
name: OpenHEMS architecture
level: L3
document: SDD
status: DRAFT
origin: reverse-engineered
refines: [OHEMS-GEN-C-001, OHEMS-GEN-C-003]
---

# OHEMS-ARC-001 — Architecture

Central idea (`DOCUMENTED`, docs/architecture.rst): the **Network** is an in-memory model of the installation; the **updater** synchronises it with the outside; **feeders** supply single values; **strategies** decide. Strategies never talk to HA directly (they call node methods, which delegate to the updater); the Network contains no communication code.

## Context viewpoint (SDD)

External entities: Home-Assistant (REST, bidirectional), Tempo API (read-only), the user's browser (HTTP/WebSocket to the web process), the host (files, Unix socket, optional VPN helper). Context diagram: SRS part 1 *Product perspective*; interfaces: SRS part 2 EXT-F-001..008.

## Design patterns and principles (SDD) — OBSERVED

| ID | Pattern | Where |
|---|---|---|
| ARC-P-001 | Strategy | energy strategies behind one `updateNetwork(dt, now)` contract (ARC-C-008) |
| ARC-P-002 | Adapter / driver | HomeStateUpdater with HA and fake implementations; EMHASS adapter (ARC-C-007, ARC-C-008) |
| ARC-P-003 | Provider (feeder) | values fetched lazily, cached per core cycle (ARC-C-006) |
| ARC-P-004 | Observer-like registry | nodes registered for `decrementTime` each loop (ARC-C-002) |
| ARC-P-005 | Layered configuration with model completion | defaults < user < secret (ARC-C-010) |
| ARC-P-006 | Process separation + local IPC | core ↔ web (ARC-C-011) |
| ARC-P-008 | Mediator | the arbiter (ARC-C-016) is the single point between the sources of decisions (strategies) and devices | ARC-C-016 |
| ARC-P-007 | Graceful degradation | errors become warnings, services keep running (SAF-F-006, CFG-F-006) |

## Components

| ID | Component | Responsibility | Refines |
|---|---|---|---|
| ARC-C-001 | Application | Build configuration, logger, network, core server, web server from CLI args; run core and web. | CFG-F-006 |
| ARC-C-002 | Core server | The decision loop: update network, safety check, decrement times, run strategies, DB hook; error isolation. | SAF-F-002, SAF-F-006 |
| ARC-C-003 | Network | Collection of nodes, filtered views, power aggregates, margin power, notify entry point. | SAF-F-001 |
| ARC-C-004 | Nodes | Public grid, solar panel, battery (in/out sources); out-node (guessed on/off), switch, feedback switch; appliance constraints; on/off manager. | SAF-F-005, STR-F-007 |
| ARC-C-005 | Schedule | Per-switch (duration, timeout, condition, strategy cache). | SCH-F-001..007 |
| ARC-C-006 | Feeders | Value providers: source (HA entity, cached per cycle), const, random, rotation, state, sum, solar simulation, fake switch. | INT-F-001, INT-F-003 |
| ARC-C-007 | Home-state updater | Abstract: builds nodes from config, refreshes values, switches, notifies. Implementations: Home-Assistant API, Fake network. | INT-F-001, INT-F-003 |
| ARC-C-008 | Strategies | offpeak, switchoff, nosell family, annealing (+ optimisation algorithm), emhass (+ adapter to vendored EMHASS). | STR-F-002..006 |
| ARC-C-009 | Contracts | Price/off-peak model (generic, RTE Tempo, heures creuses, tarif bleu). | INT-F-004 |
| ARC-C-010 | Util | Configuration manager, cast, time/hours ranges, notification manager, logging, project metadata, JSON helper. | CFG-F-001..005, SAF-F-007 |
| ARC-C-011 | IPC | Unix-socket JSON request/response between core (server) and web (client). | WEB-F-007 |
| ARC-C-012 | Web application | Streamlit pages (Dashboard, Timeline, Configuration, VPN, About), custom device component, session bootstrap, VPN drivers. Detailed in [web.md](web.md). | WEB-F-001..010 |
| ARC-C-013 | Persistence | DB server (called by core loop), Recorder, SQLite repository, models, migrations. **Inactive.** | INT-F-005 |
| ARC-C-015 | *(proposed, `status: PENDING`)* Dry-run decorator | Wraps the home-state updater (adapter pattern ARC-P-002) so that every device-changing command is intercepted, logged and remembered as a *virtual* switch state instead of being sent; all reads and notifications pass through. Chosen by the Application (ARC-C-001) from configuration. Rest of the system (strategies, nodes, network) is unchanged and unaware. | INT-F-006, CFG-F-009 |
| ARC-C-017 | Planner | Cost-based strategy `planner` (energy_strategy/planner_strategy.py) over a pure planning package (`modules/planner`: slots with prices, optimal choice of slots by dynamic programming, history-based forecasts of solar and other consumptions). Plans scheduled devices on the cheapest slots before their deadline, within the grid power, then sends requests to the arbiter (ARC-C-016) each cycle. | STR-F-001 |
| ARC-C-016 | Arbiter | The only component which gives orders to devices (owned by the Network). Strategies send *requests* (node, on/off, source, reason, persistent?); at the end of each cycle the arbiter keeps one request per node (source listed first in `server.strategies` wins, then the latest), switches off, then switches on by device priority while the device is active and fits in the power margin (each switch on consumes it). A *persistent* request that failed (constraint, command failure, margin) is retried each cycle until done or replaced. Safety orders (over-load, constraints, feedback regulation) use `force()`: immediate, never arbitrated. Min/max durations stay checked by the device (`Node.switchOn`), so the arbiter honours them. Source of each order is recorded in the history. | SAF-F-001, SAF-F-002, STR-F-001 |
| ARC-C-014 | VPN helper | Optional privileged helper (request/response files) for Docker. | WEB-F-004 |

## Structure (UML)

```plantuml
@startuml
component Application
component "Core server" as Core
component Network
component Nodes
component Feeders
component "Home-state updater" as Updater
component Strategies
component Contracts
component Util
component IPC
component "Web application" as Web
component Persistence
cloud "Home-Assistant" as HA
cloud "api-couleur-tempo.fr" as Tempo
component "EMHASS (vendored)" as Emhass

Application --> Core
Application --> Web : spawns Streamlit process
Application --> IPC : starts server
Core --> Network
Core --> Strategies
Core --> Persistence
Network --> Nodes
Network --> Updater
Nodes --> Feeders
Updater --> Feeders : creates
Updater --> HA : REST /api
Strategies --> Network
Strategies ..> Emhass
Nodes --> Contracts : public grid
Contracts --> Tempo
Contracts --> Updater : colour entity
Web --> IPC : client
IPC --> Core : schedule, network
Nodes --> Persistence : Recorder
Core ..> Util
@enduml
```

## Runtime / concurrency (`OBSERVED`)

| ID | Statement |
|---|---|
| ARC-R-001 | Application process: thread 1 = core (IPC server thread started first, then the infinite decision loop); thread 2 = web launcher, which runs Streamlit as a **separate OS process** (blocking subprocess). The IPC server is started before the web thread so the web finds the socket. |
| ARC-R-002 | Core ↔ web data flow only through the IPC socket (schedules, component list) and a session YAML file written by the application for the web process (socket path, language, log path, configuration file paths). |
| ARC-R-003 | The web process reads configuration files itself (config page) and writes them; the core is not notified of config changes (restart assumed). `ASSUMPTION`. |
| ARC-R-004 | Schedules are shared between loop thread and IPC thread through a per-node lock. |
| ARC-R-005 | Loop pacing: each iteration lasts ≥ `server.loopDelay` seconds; if an iteration is longer, a warning is logged and the next starts immediately. |

## Decision loop (sequence)

```plantuml
@startuml
Core -> Network : updateStates()
Network -> Updater : updateNetwork()  (HA: GET /states)
Core -> Arbiter : checkOverload()  (safety: immediate orders)
Core -> Nodes : decrementTime(dt)  (constraints: immediate orders through the arbiter)
loop each strategy
  Core -> Strategies : updateNetwork(dt, now)
  Strategies -> Arbiter : submit(request)  (nothing is switched yet)
end
Core -> Arbiter : apply()  (conflicts, priority, power margin)
Arbiter -> Nodes : switchOn(...)
Nodes -> Updater : switchOn → HA service call
Core -> Persistence : loop(now)
@enduml
```
