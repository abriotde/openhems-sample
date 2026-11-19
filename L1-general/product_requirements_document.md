---
id: OHEMS-GEN-001
name: OpenHEMS product requirements
level: L1
document: PRD
status: DRAFT
origin: reverse-engineered
---

# OHEMS-GEN-001 — Product requirements document (PRD)

> Reverse-engineered from the implementation (v0.3.5, branch `dev`) and its user documentation.
> **Not approved (C-010).** Origin tags: `DOCUMENTED`, `OBSERVED`, `ASSUMPTION`.
> Anomalies are in [findings](../L4-detailed/findings.md) (`F-nnn`). Product perspective, assumptions, definitions and references: [SRS part 1](software_requirements_specification_part1.md).

## Purpose and objectives

| ID | Statement | Origin |
|---|---|---|
| OHEMS-GEN-F-001 | OpenHEMS is a local, open-source Home Energy Management System. It decides *when* flexible electrical appliances run so as to lower cost and/or raise self-consumption of local production. It does not drive devices itself: it asks a home-automation platform to do so. | DOCUMENTED |
| OHEMS-GEN-F-002 | Everything runs locally (privacy); no cloud service is required, except optional ones (RTE Tempo day colours, weather for EMHASS). | DOCUMENTED / OBSERVED |
| OHEMS-GEN-F-003 | Target: private homes, not industry or buildings. Not safety-critical: no reaction-time guarantee (typical loop delay 30 s, practical reaction > 10 s). | DOCUMENTED |

## Users and actors

| Actor | Role |
|---|---|
| Home occupant | Schedules devices (duration, deadline) from a web dashboard, usually embedded as a Home-Assistant tile. |
| Installer / advanced user | Writes or edits the YAML configuration (YAML editor or step-by-step assistant). |
| Home-Assistant (HA) | Sole supported home-automation platform: source of sensor values, executor of switch commands, notification display. |
| Electricity supplier / RTE | Contract model (off-peak ranges, prices, Tempo colours). |
| EMHASS | Optional optimisation engine (vendored copy) used by one strategy. |

## Scope and exclusions

In scope: periodic evaluation of the home electrical network; switching appliances on/off through HA; overload protection; web UI (dashboard, configuration, VPN toggle, about, timeline stub); notifications.

Out of scope (announced, not implemented — `DOCUMENTED` as ❌ in readme): variable-power switches (wall-box, solar router), hybrid/standard inverter control, Domoticz and Jeedom integration, dynamic tariffs, vehicle-to-grid, heat pumps, learning strategy.

## Main capabilities

Scheduling of devices with duration/timeout (→ L2 `scheduling`), strategy-based decision making (→ `strategies`), electrical safety (→ `safety`), layered YAML configuration (→ `configuration`), web UI (→ `web`), Home-Assistant integration and simulation (→ `integration`), history persistence (→ `persistence`, **currently inactive**).

## Success criteria

| ID | Statement | Origin |
|---|---|---|
| OHEMS-GEN-F-004 | Success is a lower electricity bill and/or higher self-consumption / lower CO₂ for the household, and smaller batteries when solar panels and a battery exist. No quantitative target is stated anywhere. | DOCUMENTED (readme, usage); targets `ASSUMPTION` (none) |
| OHEMS-GEN-F-005 | A user without software skills cannot be assumed: installation as HA add-on and configuration through the web UI are the intended low-effort path. | DOCUMENTED (readme: "some software skills") |

## Global constraints

| ID | Statement | Origin |
|---|---|---|
| OHEMS-GEN-C-001 | Three deployment modes: Linux server (standalone), Docker container, Home-Assistant add-on (special Docker app). | DOCUMENTED |
| OHEMS-GEN-C-002 | In add-on mode HA credentials are injected by the supervisor and take precedence over configured URL/token. | OBSERVED |
| OHEMS-GEN-C-003 | Two cooperating activities: a *core* (decision loop + IPC server) and a *web* application; the web application starts even when the core failed to initialise, to let the user fix the configuration. | DOCUMENTED (changelog 0.2.14, 0.3.2) |
| OHEMS-GEN-C-004 | Licence GPL-3.0-or-later. | DOCUMENTED |

## Implementation environment (C-001: language recorded here only)

Target `python` (see `open-specification-framework.yaml`): Python ≥ 3.12 (venv currently 3.13), Linux; Streamlit ≥ 1.57 (web, custom v2 component with JavaScript), pandas, numpy, pyyaml, jinja2, jsonschema, requests, astral, pvlib, scikit-opt, SQLite (stdlib); EMHASS vendored in `src/openhems/emhass` (git submodule, excluded from the target). Build: setuptools (`pyproject.toml`); tests: pytest; docs: Sphinx/ReadTheDocs. Source: `src/openhems/`.
