---
id: OHEMS-CLI-D-001
name: Command line, startup and logging
level: L4
document: SDD
status: DRAFT
origin: reverse-engineered
refines: [ARC-C-001]
---

# OHEMS-CLI-D-001 — Command line, startup and logging

## CLI (captured by running `python src/openhems/main.py -h`; width-dependent wrapping) — OBSERVED

```
usage: main.py [-h] [-c CONF] [-p PORT] [-d] [-l LOGFILE]

options:
  -h, --help            show this help message and exit
  -c, --conf CONF       File path to YAML configuration file.
  -p, --port PORT       HTTP web server port.
  -d, --docker          If this option is set, run as it run on docker
                        container. If not set, consider it is not in docker
                        except if configuration key server.inDocker = True
  -l, --logfile LOGFILE
                        Log file path.
```

**Proposed addition (PENDING, CFG-F-009; wording to be captured from the real program once implemented, C-014):** option `-n, --dry-run` — "Observe only: take decisions but never send a command that changes a device (overrides server.dryRun)." At start-up, after loading the configuration: `dryRun := arg or server.dryRun`; if true and the network is `homeassistant`, the updater is wrapped by the dry-run decorator (HA-D-DRY).

There is no `--version`: `main.py --version` ends with `main.py: error: unrecognized arguments: --version`.
Defaults: `-c` = `<repo>/config/openhems.yaml` (two levels above the package); `-p` 0 (= use `server.port`, default 8000); `-l` '' (= `server.logfile`). Importing the program prints Streamlit "No runtime found" warnings (cosmetic).

## Startup algorithm — OBSERVED

```
conf := ConfigurationManager(defaults)
try conf.load(yaml, secret overlay, complete defaults) except ConfigurationException → warnings += msg
logger := getLogger(loglevel, logformat, logfile or arg, inDocker)
try
   network := HomeAssistantAPI(conf) | FakeNetwork(conf)   by server.network
              else raise ConfigurationException("Invalid server.network configuration '<x>'")
   core := Core(network, conf); warnings += core warnings; schedule := core.schedule
catch HomeStateUpdaterException|CastException|ConfigurationException:
   log + warnings += "Error during network initialization : <Class> : <message> : <traceback>"
port := arg>0 ? arg : server.port ; inDocker := arg or server.inDocker
web := HttpServer(schedule, warnings, port, ...)
if network: network.notify("Start OpenHEMS.")
run(): start core thread (IPC server then loop; if core is None only the IPC server on a FakeNetwork + log
       "Core server cannot start because of previous errors during initialization."); wait IPC started; start web thread.
```

## Logging — OBSERVED

Level mapping: `debug`→DEBUG; `warn`/`warning`→WARNING; `error`→ERROR; `critical`/`no`→CRITICAL; anything else→INFO. Always logs to stdout; additionally to a daily-rotating file (5 backups, name `openhems.YYYY-MM-DD.log`) unless in Docker or the file's directory does not exist. Default format `%(levelname)s : %(asctime)s : %(message)s`.
