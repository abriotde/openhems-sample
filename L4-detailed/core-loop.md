---
id: OHEMS-COR-D-001
name: Core decision loop, safety check and notifications
level: L4
document: SDD
status: DRAFT
origin: reverse-engineered
refines: [SAF-F-002, SAF-F-003, SAF-F-006, SAF-F-007, ARC-C-002]
---

# OHEMS-COR-D-001 — Core loop

## Strategy initialisation — OBSERVED

For each entry of `server.strategies`: `class` lowercased, `id` defaults to the class. Mapping: `offpeak`→OffPeak; `switchoff`→Switchoff (params `offhours` default `"[22h-6h]"`, `condition` default True, `reverse`); `emhass`→Emhass (imported lazily); `annealing`→SimulatedAnnealing; `nosell`/`nobuy`/`ratiosellbuy`→SolarNoSell (lazily, avoids the `astral` dependency). Errors: unknown class → critical log and warning `OpenHEMSServer() : Unknown strategy '<class>'`; `ConfigurationException`/`CastException` → warning `Error initializing strategy '<id>': <message>`. Warnings returned to the UI = core warnings + updater warnings.
Decrement-time registry (nodes whose `decrementTime(dt)` is called each loop): every FeedbackSwitch, every node with constraints, plus nodes registered at runtime (a switch registered by `switchOn(register=True)` or detected on). `register=False` unregisters.

## Loop — OBSERVED (`loop(now)`)
```
dt := (now − previous now) seconds, 0 on first loop ; cycleId += 1
network.updateStates()                 # HA: one GET /states, refresh cached entities
check()
for node in registry: try node.decrementTime(dt) except ConstraintsException → log "Constraint error : <msg>"; notify "Constraint error: <msg>"
for s in strategies: s.updateNetwork(dt, now)
db.loop(now)                           # no-op today
```
Safety `check()` (SAF-F-002/003):
```
m := network.marginPowerOn ; debug "Security margin power:<m>"
m < 0 : warn "Margin power On is negativ (<m>): Need to sitch off devices." ; for sw in switches ascending priority while m<0:
          if switchable and on: info "Switch off '<id>' due to missing power margin."; if sw.switchOn(False) truthy: error "DevicesDue2OverLoad: Fail switch off '<id>'."
                                else m += sw.currentPower(before) ; sw.deactivate ; overloadMode := true
m > 0 and overloadMode: for sw in switches (priority desc): if deactivated: if sw.maxPower > m: sw.activate; return m  (one per loop)
                         remember if any remains deactivated ; overloadMode := that
```
Run loop (`run()`): repeat `loop()`; exceptions:

| Exception | Log | Notification |
|---|---|---|
| HomeStateUpdaterException | `Fail update network : <e>` | if `code == UNAVAILABLE`: `Could you solve that problem? It seam we can't get information from <message>`; then always `Fail update network : <message>` |
| ConstraintsException | `Constraint error : <msg>` | `Constraint error : <msg>` |
| any other | `Fail update network : <e>` | none |

Then sleep until `start + loopDelay` (`server.loopDelay`, default 30 s); if late: warning `OpenHomeEnergyManagement::run() : missing time for loop : <n> seconds`.

## Notification grouping — OBSERVED

`network.notify(msg)` logs `Network.notify(<msg>)` and goes through the *NotificationManager*, per distinct message: the first occurrence is sent at once; later ones are delayed by a timer of 5 min of silence; every 8 recorded occurrences are compacted (counts multiply by 8); delayed summaries read `"<msg>" occured <n> more times` or `"<msg>" occured <n> times between <YYYY-MM-DD HH:MM:SS> and <…>` (the seconds field uses `%s` — epoch seconds on glibc — F-048). History older than 1 day is purged. Reference (test T-NOTIFY-1): 65 identical notifications then `loop()` ⇒ exactly 3 outputs: the message, `"…" occured 7 more times`, `"…" occured 56 more times`.
