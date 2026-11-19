---
id: OHEMS-CFG-D-001
name: Configuration keys, loading and completion
level: L4
document: SDD
status: DRAFT
origin: reverse-engineered
refines: [CFG-F-001, CFG-F-002, CFG-F-003, CFG-F-004, CFG-F-005]
---

# OHEMS-CFG-D-001 — Configuration

## Data model — OBSERVED

Internally a flat dict `"a.b.c" → value` (nested YAML mappings are flattened; lists and scalars are leaves). `get(key, type?, defaultValue?, deepSearch?, asTree?)`: unknown key → `defaultValue` (None); the string `"None"` → default; `deepSearch` returns all sub-keys as a dict/tree.

Defaults file `data/openhems_default.yaml` (authoritative list of keys; abridged):

| Key | Default | Meaning |
|---|---|---|
| `api.url`, `api.long_lived_token`, `api.ssl_certificate` | `http://192.168.1.202:8123/api`, "", path | HA API (url/token ignored in add-on mode) |
| `localization.latitude/longitude/altitude/timeZone/language` | 48.43…, −2.21…, 100, Europe/Paris, fr | Location; language `fr`/`en` |
| `server.htmlRoot`, `inDocker`, `port` | "/", False, 8000 | Web (`htmlRoot` currently unused) |
| `server.logformat/logfile/loglevel/loopDelay` | see CLI-D-001; ""; info; 30 | |
| `server.network` | homeassistant | `homeassistant` \| `fake` |
| `server.dryRun` | False | *(proposed, PENDING, INT-F-006)* observe only: never switch a device |
| `server.strategies` | [] | list of `{class, id, …params}` |
| `server.socketpath` | `/tmp/openhems.sock` | IPC |
| `server.db.type/path/loopDelay` | sqlite, "", 120 | persistence (inactive; code reads `loop_delay`, F-003) |
| `network.nodes` | [] | list of node dicts |
| `default.strategy.<class>.*` | emhass(freq 30, …), offpeak(improvedSecurity), switchoff(reverse, offhours, offconditions), annealing(freq 15, max_iteration_number 1000, initial_temp 1000, cooling_factor 0.95, min_temp 0.1, max_no_improve 100), nosell(ratio −1, margin 300, cycleDuration 1, refCoefficient 1), nobuy(ratio 1, margin 300), ratiosellbuy(ratio 0, margin 200) | strategy defaults |
| `default.node.<class>.*` | publicpowergrid(maxPower 6000, marginPower 1000, contract.{rtetempo, rteheurescreuses, rtetarifbleu, generic}), solarpanel(maxPower 500, marginPower 300, tilt 45, azimuth 180, …), battery(maxPowerIn/Out 2000, efficiency 0.95, capacity 10000, lowLevel 0.2, highLevel 0.8, targetLevel 0.75), switch(maxPower 2000, priority 50, `constraint.*`) | node defaults |

The full defaults file is the normative reference for default values (C-003: not duplicated here). A second, older defaults file `openhems_default_docker.yaml` has a different layout and is unused (F-028).

## Loading algorithm — OBSERVED

```
init: add(defaults, init=true)                       # defines the key space
loadYaml(path): add(path); if path has suffix: add(path.replace(suffix, ".secret"+suffix)) if it is a file
                (otherwise prints "No '<path>'" on stdout)
                completeWithDefaults()
add(key,value,init=false): dict → recurse with "key." prefix
                           else if not init and key ∉ key space → error log + raise ConfigurationException(
                                "key='<k>' is not valid in <conf>.")
                           else set
completeWithDefaults(): for hook in {"network.nodes":"node", "server.strategies":"strategy"}:
     model := tree(default.<hook>); vals := get(key)
     vals is None → ConfigurationException("Hook '<key>' is not defined in configuration.")
     each entry: _completeFromModel(entry, model)   # entry.class selects model[class.lower()]
        missing class      → ConfigurationException("No 'class' defined for id='<id>' key=<k>.")
        unknown class      → ConfigurationException("Class='<c>' not defined for id='<id>' key=<k>.")
        missing/None field → copy default (scalars, lists) ; nested dict → recurse
        present field      → cast to the default's type; cast failure only logged
     "publicpowergrid.contract" is itself a class-select (contract.class)
```
Parsing error in a YAML file → `ConfigurationException("Parsing error on '<file>' impossible to load. Ignore it witch have big consequences on behaviour. <detail>")`. A missing file (or parent directory) is created empty.

`getMainYamlConfFilepath()`: last loaded file that is neither the first, nor the defaults, nor a `.secret.` file, else None.

## Saving — OBSERVED

`save(path)`: `retrieveYamlConfig()` = tree of keys whose current value differs from defaults-file value (keys present in defaults only); an existing target is renamed `<path>.<YYYYmmddHHMMSS>`; YAML dumped; on write error the backup is copied back. Reference output: `tests/data/openhems_test_save.yaml`.

## Schema (web validation only) — OBSERVED

`data/openhems.schema.yaml` (JSON-Schema draft-07, written in YAML) validates the YAML typed in the config page. It does not match what the core accepts (F-006).
