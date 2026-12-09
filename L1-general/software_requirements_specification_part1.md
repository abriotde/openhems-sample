---
id: OHEMS-GEN-002
name: OpenHEMS software requirements specification, part 1
level: L1
document: SRS
status: DRAFT
origin: reverse-engineered
---

# OHEMS-GEN-002 — SRS part 1 (introduction and overall description)

Chapters already in the [PRD](product_requirements_document.md) (purpose, users, scope, capabilities, constraints, environment) are not repeated (C-003).

## Product perspective and operating context

OpenHEMS sits on top of a home-automation platform; it is not a home-automation system (`DOCUMENTED`, docs/architecture.rst). Deployment modes: OHEMS-GEN-C-001. Interfaces to the outside world: L2 `integration` and `SRS part 2`. Internal organisation: L3.

```
Internet (RTE Tempo API, weather) ─┐
Home-Assistant (sensors, switches) ┼─► OpenHEMS (core + web) ─► Home-Assistant services ─► devices
Browser / HA dashboard tile ───────┘
```

## User characteristics

| Actor (see PRD) | Characteristics | Origin |
|---|---|---|
| Home occupant | Uses the dashboard on desktop or phone (HA app); no technical knowledge needed. | DOCUMENTED |
| Installer / advanced user | Comfortable with YAML and Home-Assistant entity ids; the readme asks for "some software skills". | DOCUMENTED |

## Assumptions and dependencies

| ID | Statement | Origin |
|---|---|---|
| OHEMS-GEN-A-001 | A reachable Home-Assistant instance exposing its REST API (or the fake network for simulation). Without it the core does not start (the web does). | OBSERVED |
| OHEMS-GEN-A-002 | Controllable devices are exposed by HA as `switch` entities; devices starting on plug-in need a power sensor. | DOCUMENTED |
| OHEMS-GEN-A-003 | Core and web run on the same host or container (shared Unix socket, session file, configuration files). | OBSERVED |
| OHEMS-GEN-A-004 | Optional Internet access: `api-couleur-tempo.fr` for Tempo colours, weather for EMHASS. | OBSERVED |
| OHEMS-GEN-A-005 | The user has an advantage in delaying consumption (off-peak contract, variable prices or solar production). | DOCUMENTED |
| OHEMS-GEN-A-006 | Network latency/Wi-Fi quality of the home are outside OpenHEMS's control. | DOCUMENTED |

## Definitions

| Term | Meaning |
|---|---|
| Node | An element of the electrical installation in the model: public grid, solar panel, battery, switch (consumer). |
| Switch / schedulable device | Consumer OpenHEMS can switch on/off through HA. |
| Strategy | Algorithm deciding when its devices run (offpeak, switchoff, nosell, annealing, emhass). |
| Schedule | A user request on a switch: duration and optional timeout (deadline). |
| Margin power on | Power that can still be added without exceeding the installation's limits (L4 `network`). |
| Off-peak / peak | Cheaper / dearer time ranges of a supplier contract. |
| Tempo | French RTE contract with day colours bleu/blanc/rouge. |
| Feedback device | A switch controlled by a sensor target (water heater, heating). |
| Core / web | The decision loop process part / the Streamlit UI process. |
| HA | Home-Assistant. |

## References

Project readme and `docs/source/*.rst`; `CHANGELOG.md`; ISO/IEC/IEEE 29148 (structure of this document); OpenSpec change `add-timeline-persistence` (pending, outside this specification).
