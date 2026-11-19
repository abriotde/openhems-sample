---
id: OHEMS-INT-001
name: External integration and persistence
level: L2
document: FRD
status: DRAFT
origin: reverse-engineered
refines: OHEMS-GEN-F-001
---

# OHEMS-INT-001 — External integration and persistence

| ID | Requirement | Origin | Verified by |
|---|---|---|---|
| INT-F-001 | **Home-Assistant**: every sensor/switch value in the configuration may be an HA entity id (read from HA each loop) or a constant. Switches are commanded through HA's `switch.turn_on` / `switch.turn_off`. | DOCUMENTED | T-FAKEHA-1 (failure path only) |
| INT-F-002 | **Notifications** go to HA (persistent notification and a mobile push). | DOCUMENTED | none |
| INT-F-003 | **Simulation**: `server.network: fake` runs with no HA; values may be constants, lists (rotating), random walks or sums, and switches are simulated. Used by tests. | OBSERVED | T-OFFPEAK-1 |
| INT-F-004 | **Contracts**: RTE Tempo (colours from an HA entity or the public API `api-couleur-tempo.fr`), RTE heures creuses, RTE tarif bleu (broken, F-029), and a generic contract with off-peak ranges and prices. A contract provides off-peak/peak ranges, buy price and sell price at any time. | DOCUMENTED | T-TEMPO-1, T-TEMPO-2 |
| INT-F-006 | **Dry-run** *(proposed change, `status: PENDING`, origin: change request — not in the implementation)*: when dry-run is active, OpenHEMS reads the home and takes all its decisions as usual but **never sends a command that changes a device** (no `switch.turn_on/turn_off`, including those caused by overload protection SAF-F-002 and constraints SAF-F-005). Each decision that would have changed a device is logged once per change as a dry-run decision. Reads, strategies, schedules, web UI and notifications behave normally. Dry-run is meant for observing OpenHEMS on a real installation; it gives **no overload protection** since nothing is switched. | change request | T-DRY-1…4 (planned) |
| INT-F-005 | **History persistence** (SQLite: network snapshots, decision events, sensor records): partially implemented and **inactive** (the snapshot/event saver returns immediately; schema never created). Only the Feedback device recorder reaches it, and fails. Intended design is in the pending OpenSpec change `add-timeline-persistence` (not part of this specification). | OBSERVED | T-FEEDBACK-1 (fails) |
