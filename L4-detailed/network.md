---
id: OHEMS-NET-D-001
name: Network model, nodes, feeders, constraints, schedule
level: L4
document: SDD
status: DRAFT
origin: reverse-engineered
refines: [SAF-F-001, SAF-F-002, SAF-F-004, SAF-F-005, SCH-F-001, SCH-F-003, INT-F-001, INT-F-003]
---

# OHEMS-NET-D-001 — Network model

## Node kinds and construction — OBSERVED

| Config `class` (case-insens.) | Built object | Role |
|---|---|---|
| `publicpowergrid` | PublicPowerGrid (InOut) | grid: currentPower, maxPower, minPower, marginPower, contract |
| `solarpanel` | SolarPanel (InOut) | production; its `maxPower` *value used in margin* = its current power |
| `battery` | Battery (InOut) | currentPower, maxPowerIn (→ `maxPower`), maxPowerOut (→ `minPower`, default −maxPowerIn), levels, efficiencies, capacity |
| `switch` | OutNode; if `isOn` set → Switch; if `sensor` set → FeedbackSwitch | consumer |
| other | `ConfigurationException("HomeStateUpdater.getNodes : Unknown classname '<c>'")` → wrapped (below) | |

Node construction errors (`ConfigurationException`, `CastException`, `HomeStateUpdaterException`) are caught per node: warning `"Impossible to load <class>(<id>) due to <error>"` is logged and appended to the updater warnings; the node is skipped (SAF-F-008). Node `id` defaults to `node_<i>`; `Node.id` = `id.strip()` with spaces → `_`.

Feeder resolution for a node field `k`: value in node config; if `None` or `''` → `default.node.<class>.<k>`. Then `getFeeder(value, expectedType)`: HA mode: a string equal to a known HA entity id → *SourceFeeder* (cached per core cycle id), else *ConstFeeder* (cast to type), except a string for a boolean field → `ConfigurationException("Unknown HomeAssistant device '<v>'.")`. `None` → `ConfigurationException("Argument '<k>' is required for node '<class>'")`; cast `ValueError` → `ConfigurationException("Impossible to convert <k> = '<v>' to type <t> for node '<class>'")`. Fake mode: see HA doc (FAKE-D).

Switch options: `priority` (default 50), `strategy` (id; **if absent calls undefined `Network.getDefaultStrategy()`**, F-007), `nbCycleWithoutPowerForOff` (default 1), `condition` (L4 `schedule`), `constraints` (ApplianceConstraints; **defaults file spells the key `constraint`**, F-045), `sensor`/`target` (feedback).

## Value rules — OBSERVED

`Node.getCurrentPower()`: value must be int/float else `TypeError("Invalid currentPower (<v>) for node '<id>'. Usual causes are Home-Assistant service is not ready (restart latter), or it is a wrong configuration.")`; node construction converts this to `ConfigurationException`. A switchable node that is off but reports power ≠ 0 logs warning `'<id>' is off but current power=<p>`.

OutNode on/off is *guessed* (`GuessIsOnFeeder`): on if current power > 0; else off once `nbCycleWithoutPowerForOff` consecutive distinct cycles without power have occurred (counter reset when power > 0). `OutNode.isSwitchable()` = False; `Switch.isSwitchable()` = True.

## Network aggregates (NET-D-005) — OBSERVED

Let I = inout nodes, O = out nodes (all OutNode and Switch).
```
currentPower(f)   = Σ n.currentPower for n in nodes(filter f)               # default filter I
maxPowerProd      = Σ_{n∈I} n.maxPower                                      # solar: current power
maxPowerCons      = currentPower(I) + Σ_{o∈O, o.isOn} (o.maxPower − o.currentPower)
marginPower       = max_{n∈I} n.marginPower  (0 if none)
marginPowerOn     = min( maxPowerProd − (currentPower(I) + marginPower),
                         maxPowerProd − maxPowerCons )                      # cached once per core cycle
```
Filters: `inout`, `out`, `switch` (sorted by priority **descending**), `publicpowergrid`, `battery`, `solarpanel`, `""` (all); unknown → error log `Network.getAll() : unknown filterId '<f>'` and `None`. `getHoursRanges()`, `getPrice()`, `getSellPrice()` use the contract of the (last / first) public grid; no grid → warning `No PublicPowerGrid on the network.` and 0. `getNodesForStrategy(id)` = switches whose strategy id is None or equals `id`. `getBattery()` = the single battery, or a zero fake battery, or (several) a shallow copy of the first (TODO in code). `getMarginPowerOff()` is unused (F-013).

## Switching — OBSERVED

`Node.switchOn(connect, register=None)` → returns the *state of the device after the call* (True = on); callers treat a truthy result as failure when asking off.
1. Not switchable or not activated → warning `Try to switchOn/Off a not switchable device : <id>` → returns `connect`.
2. If constraints exist: `constraints.switch(connect)`; on `ConstraintsException` warning `Cancel switch on|off '<id>' due to constraints : <msg>` → returns `not connect`.
3. `ok := updater.switchOn(connect, node)`; if `ok == connect` remember (OnNodeManager). If `ok` and `register` given → (un)register node for time decrement.
FeedbackSwitch.switchOn always returns True (F-031).

`OnNodeManager.getValue()` detects state changes not caused by OpenHEMS (once per cycle); when a node is found on, it is registered for time decrement (SCH-F-006).

## Appliance constraints (SAF-F-005) — OBSERVED

Config keys: `minPower`, `minPowerDelay`, `maxPower`, `minDurationOn`, `minDurationOff`, `maxDurationOn`, `maxDurationOff` (durations in seconds). Registered for time decrement at core start; `decrementTime(t)` adds `t` to `_duration` then `check(t)`:

| Condition (node on) | Action | Exception (prefix `For node <name> : `) |
|---|---|---|
| `currentPower < minPower` for ≥ `minPowerDelay` s (or no delay) | stay on, schedule duration not decremented while the condition holds | `Offending minPower (<min>), device stays on but its remaining time is paused.` (MIN_POWER) |
| `currentPower > maxPower` | switch off | `Offending maxPower (<max>) < currentPower (<cur>)` (MAX_POWER) |
| `_duration > maxDurationOn` | switch off | `Offending maxDurationOn (<max>) < currentDuration (<d>)` |
| (node off) `_duration > maxDurationOff` | switch on | `Offending maxDurationOff (<max>) < currentDuration (<d>)` |
| `switch(off)` while `_duration < minDurationOn` | refuse | `Offending minDurationOn (<min>) > currentDuration (<d>).` (no prefix) |
| `switch(on)` while `_duration < minDurationOff` | refuse | `Offending minDurationOff (<min>) > currentDuration (<d>).` |

A successful `switch()` resets duration counters. The core catches `ConstraintsException`, logs `Constraint error : <msg>` and notifies `Constraint error: <msg>` (note: no space before `:` here, a space in the run-loop variant).

## Schedule (SCH-F-001..007, WEB IPC) — OBSERVED

Per `Switch`: `duration` (int seconds, default 0), `timeout` (datetime or None), `condition` (None), `strategy_cache` (dict), lock = node lock.
- `set_condition(c)`: render `c` with Jinja2, function `getVal(haId[, type])` registers the entity in the updater and expands to a code string reading its cached value; stored as a Python expression.
- `is_scheduled()`: if condition and `eval(condition)` truthy → True; `NameError` → error log + `ConfigurationException`; else `duration > 0`. (`eval` of configuration text: F-018.)
- `set_schedule(duration=None, timeout=None)`: `None` duration keeps the current one; non-datetime timeout is converted with `toTypeDatetime`; non-int duration branch is defective (F-011); stores under lock and clears the strategy cache.
- `decrement_time(d)`: `duration = max(duration − d, 0)`. `Switch.decrementTime(t)` decrements only when the node is on.
- JSON export `__json__()`: `{"name", "duration" (seconds), "timeout": "HH:MM" or "0", "timeout_dt": "YYYY-MM-DD HH:MM" or null}`.
- `str`: `Schedule(<name>, duration:<d>, timeout:<YYYY-MM-DD HH:MM:SS or empty>)`.

## FeedbackSwitch — OBSERVED

Config: `sensor` (feeder), `target` = number | `[min, max]` | list of `[hoursRange, value|[min,max]]` (a `HoursRanges` whose "cost" is the target), direction UP (sensor rises when on; DOWN is declared but not configurable from YAML). Every loop (as decrement callback) `check()` records the sensor (only while not in RUN mode), refreshes optimums when the target range ended, and switches: `sensor > max` → off (UP) ; `sensor < min` → on (UP). `isScheduled()` is always False. Strategies call `setToMin()` (starving: band = [min, min+1]) / `setToMax()` (abundant: band [max−1, max], at range end schedules the switch to the high band `model time ×1.1` earlier). Modeliser modes EVAL → (after 4 recorded ON/OFF steps) analyse → RUN: polynomial fits of degree 1–4 (lowest squared error) of sensor vs. time for steps ON and OFF, giving `getTimeToReach(from, to)`. Recording goes through the persistence Recorder (inactive: F-001).
