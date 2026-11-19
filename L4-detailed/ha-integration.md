---
id: OHEMS-HA-D-001
name: Home-Assistant driver and fake network
level: L4
document: SDD
status: DRAFT
origin: reverse-engineered
refines: [INT-F-001, INT-F-002, INT-F-003]
---

# OHEMS-HA-D-001 — Home-Assistant driver and fake network

## Home-Assistant REST (external API, not controlled by the project) — OBSERVED

Base URL: env `SUPERVISOR_TOKEN` present → `http://supervisor/core/api` with that token; else `api.url` and `api.long_lived_token`. Header `Authorization: Bearer <token>`, `content-type: application/json`. Calls used: `GET /states` (timeout 5 s), `GET /states/<id>`, `GET /components`, `POST /services/switch/turn_on|turn_off` `{"entity_id"}` (timeout 15 s), `POST /services/notify/persistent_notification`, `POST /services/notify/send_message`.

| Situation | Behaviour |
|---|---|
| network error (HTTPError, timeouts, ConnectionError) | `HomeStateUpdaterException("Unable to access Home Assistance instance, check URL : <url><path> (<data>) : <error>")` |
| status ≠ 200 | sleep (starts 2 s, doubles to max 64 s on each error, halves to min 1 s on success); message by code: 500 `Unable to access Home Assistance due to error, check devices are up (<path>, <data>)`; 401 `Unable to access Home Assistance instance, (url=<path>, token=<TOKEN>, <data>)If using addon, try setting url and token to 'empty'` (token printed, F-016); 404 `Invalid URL <url><path>`; other >299 `Request Get Error: <status>` (the text goes through `format_map(locals())`; a `KeyError` from braces in interpolated data is swallowed, other errors are not, F-025); logged and notified (except for the two notify URLs) |
| `GET /states` fails | `ConfigurationException("Fail get states of Home-Assistant. Check the Home-Assistant server is up and check 'Api' tab's parameters.")` |
| non-JSON body | `{}` |

Entity cache: `initNetwork` loads all states (entity ids available for feeders). Each *registered* entity (with its expected type) is refreshed once per loop from the single `GET /states`; cast failure → `HomeStateUpdaterException("Home-Assitant entity_id='<id>' : <msg>")`; `"unavailable"` for int → CastException(code UNAVAILABLE). `switchOn(on, node)`: if device state differs, call the service; the response list is empty ⇒ no change (returns `on`); else success iff `response[0].state` equals `on`/`off`. `notify(msg)`: persistent notification `{"message": msg, "title": "Notification from OpenHEMS."}` then `send_message` `{"entity_id": "device_tracker.2410fpcc5g", message, title}` (hard-coded device, F-016).

Cast rules (`toType`): int ← int | str (`int(float(s))`, `"unavailable"`→UNAVAILABLE) | float; bool ← int (>0) | str (`on|true|1|vrai`, case-insens.) | bool; float ← number | str matching `^[0-9]+(.[0-9]*)??$` (negative numbers rejected, F-050); list ← list | JSON string starting `[` (fallback: bare words); datetime ← datetime | `H:M`/`HhM` (next occurrence); `None`/`"None"` → None; unknown type → `CastException(".toType(<t>,<v>) : Unknwon type")`.

## HA-D-DRY Dry-run decorator — PROPOSED (`status: PENDING`, refines INT-F-006, ARC-C-015; not implemented)

```
DryRunUpdater(inner: HomeStateUpdater):
  virtual : dict entityId → bool                      # commanded states, empty at start
  switchOn(on, node):                                 # the only intercepted command
      entity := node's isOn entity id
      if virtual.get(entity, inner state) != on:      # log once per change
          info "DRY-RUN: would switch <on|off> '<node.id>' (<entity>)"
      virtual[entity] := on ; return on               # "success": the node believes it
  getEntityValue(entity): virtual[entity] ("on"/"off" cast like HA) if entity in virtual else inner value
  everything else (updateNetwork, notify, listComponents, getFeeder, registerEntity): delegated unchanged
```
Consequences (all `ASSUMPTION`, to confirm — see open questions): (1) a device the user changes by hand in HA is not seen after OpenHEMS has "commanded" it; (2) remaining durations decrement as if the device were on; (3) `currentPower` stays the real sensor value, so margin power uses the real consumption plus the max power of virtually-on devices (`maxPower − currentPower`, NET-D-005); (4) the constraints/overload actions are only logged.
Start-up text (proposed): notification `Start OpenHEMS in dry-run mode: no device will be switched.` instead of `Start OpenHEMS.`; log line `OpenHEMS is running in DRY-RUN mode: no command will be sent to devices.`; the same sentence is appended to the application warnings so the dashboard shows it (CFG-F-009). With `server.network: fake` the flag has no effect (nothing real to protect) and is only logged.

## Fake network — OBSERVED

Used when `server.network: fake` (tests, demo). Start time `server.start_time` (default `2024-01-01 00:00:00`); each update adds the cycle duration. Value grammar (case-insensitive strings): `RANDOM(min, max, step)` (bounded Gaussian walk), `SUM(<filter>)` (sum of current power of `inout|out|…` nodes), `SOLAR(<x>)` (pvlib clear-sky production simulation; argument is mis-used as panel count, F-051), a list → value rotating with the cycle id, anything else constant. Switch `isOn` → in-memory state; node power is 0 while off. Energy balance each cycle: consumption of on devices − solar production, absorbed by batteries then the grid; grid over `maxPower` → `DangerousStateException("Reach PublicPowerGrid max power : <p> > <max>")`; residual → `Run out of energy of <kWh> kWh (<ws> ws)`. It prints trace lines to stdout and `FakeNetwork.notify(<msg>)` for notifications.
