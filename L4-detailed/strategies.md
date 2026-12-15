---
id: OHEMS-STR-D-001
name: Strategy algorithms
level: L4
document: SDD
status: DRAFT
origin: reverse-engineered
refines: [STR-F-001, STR-F-002, STR-F-003, STR-F-004, STR-F-005, STR-F-006, STR-F-007, SCH-F-002]
---

# OHEMS-STR-D-001 — Strategies

> Depth of analysis: *common*, *offpeak*, *switchoff*, *nosell*, *emhass apply* read in full; `annealing` and the optimisation algorithm (`optimization_algorithm.py`), the EMHASS adapter (`emhass_adapter.py`) and the vendored EMHASS were **not** analysed in depth (`ASSUMPTION` for their internals).

## Common behaviour (STR-D-001) — OBSERVED

Strategy = (id, network, eval frequency in minutes, default 60). `updateNetwork(dt, now)` = `check(now)` then `apply(dt, now)`; the return value is the number of seconds the core may sleep (used only if sleeping is enabled, which it is not in `run()`). `check`: rebuild the *deferrables* (scheduled nodes of this strategy); if the set or any duration changed, or `now > nextEvalDate`, call `eval()` and set `nextEvalDate = wall-clock now + frequency`.

**Since the arbiter (ARC-C-016), strategies never call `Node.switchOn`: `switchSchedulable`, `switchOffAll`, `switchOnMax`... send requests to the arbiter, which executes them at the end of the cycle (conflicts, priority, margin). The return values below are therefore *optimistic*: "the request is accepted", checked with `Arbiter.canSwitchOn` (activation, margin shared with devices of higher priority already requested). `switchOffAll` and the switch-offs/ons of `switchoff` are persistent requests (retried until done).**

`switchSchedulable(node, doSwitchOn)` → True iff node is on afterwards:
```
if not node.switchable: debug; return False
if node.isOn:
    if node not scheduled or not doSwitchOn:
        log "Switch off '<id>' due to elapsed time|strategy."; if node.switchOn(False, register=False) is truthy: warn "Fail switch off '<id>'."; return True
        return False
    return True
else (doSwitchOn and node scheduled):
    if node.maxPower > network.marginPowerOn: info "Not enough power margin (<m>) to switch on '<id>' witch need <p> Kw."; return False
    if not node.isActivate: info "Can't switch on '<id>' due to deactivation for margin power security."; return False
    if node.switchOn(True, register=True): info "Switch on '<id>' successfully."; return True
    warn "Fail switch on '<id>'."; return False
```
`switchOffAll()`: for each node: Switch → `switchSchedulable(node, False)` (truthy = failure → warn `Fail to switch off '<id>'`); FeedbackSwitch → `setToMin()`. `switchOnMax()`: if `marginPowerOn ≤ 0` → info `Can't switch on devices: not enough power margin : <m>` and stop; else iterate nodes by priority calling `switchSchedulable(node, True)` (Switch) or `setToMax()` (FeedbackSwitch). Every schedulable node is attempted each loop, limited by the per-node margin test; each successful off→on `Node.switchOn` deducts the node `maxPower` from the cached margin for the rest of the cycle (all strategies).

## offpeak (STR-D-002) — OBSERVED

Init: `hoursRanges = network.getHoursRanges()`; if falsy (no public grid) → `ConfigurationException("OffPeak-strategy is useless without offpeak hours. In Server configuration, add a node 'PublicPowerGrid' with a contract using offpeak time-slots.")` (core then reports `Error initializing strategy '<id>': <msg>`). A grid with a contract without off-peak ranges is *not* detected (F-046).
```
updateNetwork(dt, now):
  if now > rangeEnd: checkRange(now)       # sets inOffpeak, rangeEnd; refreshes hoursRanges on change (tempo colour)
  if inOffpeak: switchOnMax(); return 0
  if not rangeChangeDone:
       if switchOffAll(): rangeChangeDone := true; wait := time to next range end
       else warn "Fail to switch off all. We will try again on next loop."
  check4MissingOffpeakTime(now)            # always during peak
  return wait
```
Peak-period plan for a scheduled node with a timeout (cached in `schedule.strategy_cache[strategyId]`):
```
missing  := duration − (off-peak time between now and timeout)         # ≤ 0 → no plan
peaks    := peak ranges before timeout as [start, length, end, cost]
choose   := peaks sorted by cost ascending, taken until missing covered (last one truncated to start+missing),
            result sorted by start
if still missing: extend last period's end by missing; warn "Pushing back last end (until <end>) due to missing time (<n> minutes)."
if missing > total peak time: warn "Missing <n> minutes to respect timeout."
```
During peak, for each planned period `[s,e]`: if `s < now < e` → `switchSchedulable(node, True)` (info `Switch on '<id>' due to missing time on offpeak periods to respect constraints.`); if `now ≥ e` → `node.switchOn(False)`. A 10 % margin mentioned in a comment is not implemented.

## switchoff (STR-D-003) — OBSERVED

Params: `offhours` (hours ranges, class default `"[22h-6h]"` when absent), `condition` (default True), `reverse` (default False). Let `inOff` = now inside an off range.
```
each cycle: if now ≥ rangeEnd: recompute inOff; on change: rangeChangeDone := false, todo := all nodes
            if not rangeChangeDone: if switchOnAll(not (inOff xor reverse)): rangeChangeDone := true; return time to next range end
                                    else warn "Fail to switch all. We will try again on next loop."
switchOnAll(on):   margin<0 → info "Can't switch on devices: not enough power margin : <m>"; return false
   start := (not on) xor reverse                     # entering the "forced" period
   if start and not testCondition(): return true     # cancelled for this period
   for node in todo: start → backup[node] := isOn; target := on unless already equal
                     end   → target := backup[node] (None = nothing)
                     failing nodes stay in todo (retried next loop)
```
`testCondition()`: not a string → True; evaluates the string with Python `eval`; `NameError` → error log `testCondition(<c>) = ERROR : <e> : Ignore this condition.` and True; non-boolean result → `ConfigurationException("SwitchoffCondition is not valid : not boolean : <c>")`. (Security: F-018.)

## nosell / nobuy / ratiosellbuy (STR-D-004) — OBSERVED

Params `ratio r`, `margin m`, `cycleDuration c`, `refCoefficient k`. `X = ((r−1)² − 4)/4`, which stays in [−1, 0] for r ∈ [−1, 1]; per the code comments r=−1 never sells and r=1 never buys.
```
apply(dt): P := Σ solar.currentPower − Σ all.currentPower + Σ battery.currentPower ; margin m
   P > m: switchOnDevices(P)  ; P < m: switchOffDevices(P) ; returns max(dt/5, 3) if a device was switched else dt
on  (off nodes, priority order): coef = P + X·node.maxPower − r·m ; if coef>0: counter++ ; if counter ≥ c or Σcoefs > k → switchSchedulable(node,true); P -= node.maxPower; stop when P ≤ 0
off (on nodes, reverse order) : coef = P + (1+X)·node.currentPower − r·m ; if coef<0: counter-- ; same threshold → switchSchedulable(node,false); P += node.maxPower; stop when P ≥ 0
```
Current behaviour: the first positive coefficient raises `IndexError` (`_coefs` is an empty list; F-008). `check()` is a no-op. A `SolarBasedStrategy` base computes day/night with `astral` (bugged, F-009) and is the parent of the unused stub strategies (STR-F-008).

## annealing (STR-D-005) — OBSERVED (shallow)

Params (all numeric, defaults in config): `freq` (minutes), `initial_temp`, `min_temp`, `cooling_factor`, `max_iteration_number` (`max_no_improve` unused). `eval()` gathers grid consumption, solar production, mean battery level, buy/sell/off-peak prices and runs the optimisation algorithm (algorithm id hard-wired to GENETIC) over the strategy's nodes, keeping best solution. `apply()` switches each node on iff its requested power > 0 (`switchSchedulable`), and calls `setControlledPower` for nodes with controllable power (none exist today).

## planner (STR-D-007) — NEW (cost-based, see `modules/planner`)

Params: `freq` (min, 15), `slot` (min, 30), `horizonHours` (24), `startPenalty` (0.001; 0 = no limit on cuts), `historyDays` (7). For dynamic contracts (`sobry`, `frank`) use `slot: 15` and a low `startPenalty`: a device can run a quarter here, an hour later, ... Needs: scheduled `Switch` nodes (`FeedbackSwitch` are ignored), `remaining duration`, `timeout` (deadline; a past one means "as soon as possible"), `maxPower`, priority, `constraints.minDurationOn`.
```
eval() (first check, schedule change, or every freq):
  slots   := clock-aligned slots over the horizon, priced at their middle (buy = contract price, sell = contract sell price; a failing price keeps the last known)
  slots   := slots which end before `network.getKnownPriceUntil()` (dynamic contracts: tomorrow is unknown before ~13h, its price is not a real one); all kept if none is known
  solar   := history mean at that time of day (0 without history); base := history mean of (grid + solar - devices), else the live value
  limit   := grid maxPower - grid marginPower
  for need by priority desc: capacity[i] = limit - base[i] + solar[i] (minus devices already planned)
     allowed(i) = at least half of the slot left, slot.end <= deadline, capacity >= need.power
     cost(i)    = (min(P,surplus)*sell + (P-min(P,surplus))*buy) * P/1000 * slot hours   (+ i*1e-9: sooner when equal)
     choose ceil(duration/slot) slots minimizing cost, by dynamic programming, where each run has >= minDurationOn slots and a start costs startPenalty (not for a running device at the first slot)
     not enough allowed slots => all of them, and the missing seconds are logged (shortfall)
apply(): for each node: switchSchedulable(node, plan.isOn(node, now))   # requests to the arbiter
```
The planning is recorded in `optimization_run` (strategy, duration, estimated cost).

## emhass (STR-D-006) — OBSERVED

Params `freq` (minutes) and the EMHASS options in defaults. `eval()`: if there are deferrables, `adapter.performOptim()` → table indexed by timestamp with column `P_deferrable<i>` per deferrable (i = index in the deferrable order), else no plan. `apply(dt, now)` (now localised to `localization.timeZone`):
```
rows (prev, cur, next) around now ; none → network.switchOffAll(); return True
a := seconds since cur.start ; d := slot length
rates := ( max(d−2a,0)/(2d), (d+2·min(a,d−a))/(2d), max(d−2(d−a),0)/(2d) )     # sum = 1
for each deferrable i: vals := [row[P_deferrable i] for 3 rows] ; v := max(vals)
    rate := v==0 ? 0 : 100·(vals·rates)/v
    on  := rate≠0 and node.schedule.duration>0 and (rate>40 if node.isOn else rate>50)
    switchSchedulable(node, on)
```
At DEBUG level the plan logging crashes (`row` variable reused as string, F-032).

## Feedback devices — see `network.md` (FeedbackSwitch).
