---
id: OHEMS-SCH-001
name: Device scheduling
level: L2
document: FRD
status: DRAFT
origin: reverse-engineered
refines: OHEMS-GEN-F-001
---

# OHEMS-SCH-001 — Device scheduling

A *schedulable device* is a switch node (L4 `network`) that OpenHEMS can switch (`isOn` configured). Each owns one *schedule* = (duration, optional timeout) — L4 `schedule`.

| ID | Requirement | Origin | Verified by |
|---|---|---|---|
| SCH-F-001 | A user can ask a device to run for a *duration* (seconds). The system runs it only at the times the device's strategy deems best, so completion may take up to 24 h. | DOCUMENTED | T-OFFPEAK-1 |
| SCH-F-002 | A user may add a *timeout* (date-time). The system shall ensure the duration has run before the timeout, accepting peak-price periods if needed (with the cheapest peak periods chosen). | DOCUMENTED | T-OFFPEAK-1 (partly) |
| SCH-F-003 | Remaining duration decreases by elapsed time only while the device is on, never below 0. When it reaches 0 the device is no longer scheduled and is switched off. | OBSERVED | T-OFFPEAK-1 |
| SCH-F-004 | A device may have a *condition* (templated expression over HA entity values). While the condition holds the device is considered scheduled, independently of duration. Usage example: charge a car until 80 %. | DOCUMENTED | none |
| SCH-F-005 | Devices are served by decreasing priority (default 50): high priority devices are switched on first, low priority ones are switched off first on overload. | DOCUMENTED | T-OFFPEAK-1 |
| SCH-F-006 | If the user switches a device on outside OpenHEMS, its remaining duration is still decremented while it is on. | OBSERVED | none |
| SCH-F-007 | Changing a schedule invalidates any plan cached by strategies for that device. | OBSERVED | none |
| SCH-F-008 | Schedules are in memory only; they are lost on restart. | OBSERVED | none |
| SCH-F-009 | A *Feedback* device (sensor-controlled, e.g. water heater, heating) is never "scheduled" by the user: it is controlled by its sensor target (see `strategies` STR-F-007). | DOCUMENTED | T-FEEDBACK-1 |
