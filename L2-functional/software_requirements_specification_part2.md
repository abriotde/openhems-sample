---
id: OHEMS-GEN-003
name: OpenHEMS software requirements specification, part 2
level: L2
document: SRS
status: DRAFT
origin: reverse-engineered
refines: OHEMS-GEN-002
---

# OHEMS-GEN-003 — SRS part 2 (specific requirements not covered by the FRD)

The functional requirements are in the area documents (`scheduling`, `strategies`, `safety`, `configuration`, `web`, `integration`; all `document: FRD`). This file only holds the chapters they do not cover, and points to the authoritative definitions.

## External interface requirements

| ID | Interface | Requirement | Authoritative detail |
|---|---|---|---|
| EXT-F-001 | Home-Assistant REST | Read states, call `switch` and `notify` services, list components. Credentials: URL + long-lived token, or supervisor token. | INT-F-001, INT-F-002, L4 `ha-integration` |
| EXT-F-002 | RTE Tempo public API | Day colour lookup, used when no HA entity gives it. | INT-F-004, L4 `time-contracts` |
| EXT-F-003 | Configuration files | YAML, layered with a `.secret` overlay; validated by a JSON schema in the UI. | CFG-F-001..005, L4 `config` |
| EXT-F-004 | Core ↔ web IPC | Local Unix socket, JSON messages. | WEB-F-007, L4 `ipc-web` |
| EXT-F-005 | User interface | Web pages, light mode for HA tiles. | WEB-F-001..010 |
| EXT-F-006 | Command line | `-c -p -d -l -h`. | L4 `cli` |
| EXT-F-007 | VPN host helper (Docker) | Request/response files `/opt/vpn` ↔ `/data/vpn`. | WEB-F-004, L4 `web-launch` |
| EXT-F-008 | Persistence file | SQLite file (inactive today). | INT-F-005, L4 `persistence` |

## Quality requirements

| ID | Requirement | Origin |
|---|---|---|
| QUA-F-001 | *Reaction time*: no guarantee; default loop delay 30 s, minimum 1 s, practical reaction > 10 s. | DOCUMENTED |
| QUA-F-002 | *Reliability*: no single failure (HA error, bad value, constraint, invalid node/strategy configuration) stops the core or the web UI. | DOCUMENTED (SAF-F-006, SAF-F-008, CFG-F-006) |
| QUA-F-003 | *Safety*: never exceed installation limits (margin power). Not suitable for critical uses. | DOCUMENTED (SAF-F-001) |
| QUA-F-004 | *Privacy*: no data leaves the home except the optional external calls (OHEMS-GEN-F-002). Secrets must not be disclosed in logs — **not met today** (F-017; the token leak of F-016 is fixed). | DOCUMENTED / OBSERVED |
| QUA-F-005 | *Security*: no built-in access control (F-019) and configuration text is executed (F-018) — **current behaviour, not a requirement**; target to be decided by a human. | OBSERVED (ASSUMPTION on intent) |
| QUA-F-006 | *Resource use*: runs on small hardware (Raspberry-Pi class / HA add-on, ARM 32/64 images); EMHASS and annealing strategies are opt-in because of CPU/RAM cost. | DOCUMENTED / OBSERVED |
| QUA-F-007 | *Localisation*: UI French (hard-coded) with English/French keys for tooltips; documentation English/French. | OBSERVED |
| QUA-F-008 | *Observability*: logs with configurable level/format/file (daily rotation); user notifications grouped to avoid flooding. | OBSERVED (SAF-F-007, L4 `cli`) |

## Design constraints

| ID | Constraint | Origin |
|---|---|---|
| DES-F-001 | Strategies never talk to HA directly; the network model contains no communication code; feeders only supply values. | DOCUMENTED (L3 `architecture`) |
| DES-F-002 | Optional heavy dependencies (EMHASS, `astral`) are loaded only when the corresponding strategy is configured. | OBSERVED |
| DES-F-003 | Linux only (Unix socket, `wg-quick`, `incron`); Python ≥ 3.12. | OBSERVED (PRD environment) |
| DES-F-004 | One public power grid expected ("should have just one"). | OBSERVED |
