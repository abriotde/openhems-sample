---
id: OHEMS-SAF-001
name: Electrical safety and robustness
level: L2
document: FRD
status: DRAFT
origin: reverse-engineered
refines: OHEMS-GEN-F-001
---

# OHEMS-SAF-001 — Electrical safety and robustness

| ID | Requirement | Origin | Verified by |
|---|---|---|---|
| SAF-F-001 | The system always checks maximum capacities to avoid black-out: a device is switched on only if its max power fits within the *margin power on* (L4 `network` NET-D-005). | DOCUMENTED | T-OFFPEAK-1, T-FAKEHA-12 |
| SAF-F-002 | If margin power on is negative (overload), the system switches off switchable devices, lowest priority first, until the margin is non-negative, and deactivates them (they cannot be started by strategies). | OBSERVED | T-OFFPEAK-1 (margin −500 case) |
| SAF-F-003 | While in overload mode, at most one deactivated device is re-activated per loop, when its max power fits in the margin. | OBSERVED | none |
| SAF-F-004 | Non-switchable consumers (plug with power sensor only) are counted: their on-state is guessed from measured power (> 0), so their max power is reserved in the margin. | DOCUMENTED | none |
| SAF-F-005 | Per-device constraints are always enforced: max power (stop), min power with optional delay (alert, device stays on, scheduled time not counted down), min/max duration on/off (refuse early switch / force switch). Violations notify the user. | DOCUMENTED | none |
| SAF-F-006 | A failure of one loop (HA unreachable, bad value, constraint violation, any error) never stops the core: it is logged, the user is notified, and the next loop runs. | DOCUMENTED | none |
| SAF-F-007 | Repeated identical notifications are grouped to avoid flooding. | OBSERVED | T-NOTIFY-1 |
| SAF-F-008 | A configuration problem on one node (missing key, bad type) skips that node only; the rest of the network is still managed and the problem is shown as a warning on the dashboard. | OBSERVED | T-MISSING-1 |
