---
id: OHEMS-STR-001
name: Energy strategies
level: L2
document: FRD
status: DRAFT
origin: reverse-engineered
refines: OHEMS-GEN-F-001
---

# OHEMS-STR-001 — Energy strategies

A *strategy* decides when its devices start/stop. Each switch is bound to one strategy by id (config `strategy`). Strategies are declared in `server.strategies` (L4 `config`). All are evaluated at each core loop.

| ID | Requirement | Origin | Verified by |
|---|---|---|---|
| STR-F-001 | A strategy acts only on nodes bound to its id. A strategy whose class is unknown or whose configuration is invalid is reported as a warning and skipped; the others keep running. | OBSERVED | none |
| STR-F-002 | **offpeak**: scheduled devices run during off-peak ranges of the grid contract (as many as the power margin allows, highest priority first); at the start of a peak range all devices are switched off; during peak ranges a device is started only where needed to meet its timeout. Requires a public grid with off-peak hours, else the strategy is rejected. | DOCUMENTED | T-OFFPEAK-1, T-OFFPEAK-2 |
| STR-F-003 | **switchoff**: switch devices off (or, if `reverse`, on) during configured hours, optionally only if a condition holds; restore the previous state at the end of the period. For Wi-Fi box, pool pump, ventilation. | DOCUMENTED | none |
| STR-F-004 | **nosell / nobuy / ratiosellbuy** (solar, no AI): start a device when production exceeds consumption by a margin, stop it when it falls below; `ratio` ∈ [-1, 1] tunes between "never sell" (-1) and "never buy" (1). | DOCUMENTED (as "basic solar management without AI") | T-NOSELL-1 (initial state only) |
| STR-F-005 | **annealing**: periodic optimisation of the on/off combination (genetic / simulated-annealing library) from consumption, production, battery state, buy/sell/off-peak prices. | OBSERVED | T-ANNEAL-1 (initial state only) |
| STR-F-006 | **emhass**: periodic optimisation by EMHASS (AI forecast); the plan is converted to on/off decisions with hysteresis (on above 50 %, stay on above 40 %). | DOCUMENTED | T-EMHASS-1 (fails here, F-034) |
| STR-F-007 | **Feedback devices** (node with `sensor` + `target`): keep a sensor value in a [min, max] band by switching the device; at the end of cheap periods push the band high to store energy ("thermal battery"), in expensive periods lower it. The system learns the heating/cooling curve (polynomial regression) from recorded sensor data. | DOCUMENTED | T-FEEDBACK-1 (fails here, F-001) |
| STR-F-008 | Hybrid-inverter, off-grid and source-inverter strategy classes exist as stubs, are not selectable in configuration and do nothing. | OBSERVED | none |
