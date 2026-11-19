---
id: OHEMS-WEB-D-001
name: Web launch, lifecycle, session and deployment
level: L4
document: SDD
status: DRAFT
origin: reverse-engineered
refines: [WEB-F-001, WEB-F-002, WEB-F-003, WEB-F-008, WEB-F-009, WEB-C-001, WEB-C-002, WEB-C-004, WEB-R-004, WEB-R-005]
---

# OHEMS-WEB-D-001 — Web launch, lifecycle, session and deployment

## WEB-D-001 Launcher construction — OBSERVED

`OpenhemsHTTPServer(logger, schedule, warning_messages, port=8000, html_root="/", in_docker=False, configurator=None)`:
- `html_root` is ignored (deleted on entry; F-052). `warning_messages` and `schedule` are stored but not used by the web process.
- configurator: None → a fresh `ConfigurationManager`; a *str* → treated as a YAML path (loaded over the defaults); else used as is. `yaml_config_file_path = configurator.getMainYamlConfFilepath()`.
- `lang = localization.language`. VPN driver: `in_docker` → file-based client (`/opt/vpn`), else WireGuard (interface `wgo`); then `test_vpn()` is called once (in Docker this reads `/opt/vpn/response`, which must exist — the Dockerfile creates it).
- Writes the session file (WEB-D-002).
In `main.py` the launcher is created **always**, even if the core failed to initialise (CFG-F-006); `port` = CLI `-p` if > 0, else `server.port`; `in_docker` = CLI `-d` or `server.inDocker`.

## WEB-D-002 Session file — OBSERVED

Path `<package>/data/streamlit_session.yaml` (inside the installed/source tree, F-056), rewritten at every launcher construction. Keys: `socket_path` (= `server.socketpath`), `lang`, `log_path` (= `server.logfile`, or the first file handler of the logger if empty, or null), `paths` (list of absolute paths of loaded configuration files in load order: defaults, user file, secret file). The web reads it once per process (`st.cache_data`); a new browser session reuses the cached value. Reference content (captured from the repository checkout):
```
lang: fr
log_path: null
paths:
- <repo>/src/openhems/data/openhems_default.yaml
- <repo>/config/openhems.yaml
- <repo>/config/openhems.secret.yaml
socket_path: /tmp/openhems.sock
```

## WEB-D-003 Launch and stop — OBSERVED

`run(test_mode=False)`:
```
streamlit_app := <ROOT>/openhems/modules/web/Dashboard.py            # ROOT = parent of the package directory
cmd := [python, "-m", "streamlit", "run", "--server.port=<port>", streamlit_app]
normal : proc := subprocess.run(cmd)                    # BLOCKS the launcher thread until Streamlit exits
test   : cmd += ["--server.headless=true", "--browser.gatherUsageStats=false"]
         proc := Popen(cmd, stdout=PIPE, stderr=PIPE, new process group)     # non-blocking
```
No `--server.address`, `--server.baseUrlPath`, authentication or TLS option is passed: Streamlit's defaults apply (default bind address is a Streamlit decision — `ASSUMPTION`), which also means `server.htmlRoot` has no effect (F-052) and a reverse proxy must handle the root path (`reverse-proxy-https/*.conf` and docs). It also prints `Run on port <n>`.
`stop()`: `killpg(getpgid(proc.pid), SIGTERM)` — valid only in test mode; in normal mode `proc` is a completed-process object and the call fails (F-057).
`test(path="/")`: polls `http://localhost:<port><path>` once per second up to 30 times for HTTP 200, returns the page body; on failure terminates the process and raises `RuntimeError("Le serveur Streamlit n'a pas démarré")`.

## WEB-D-004 Application lifecycle (who starts what) — OBSERVED

```
main():  parse CLI → OpenHEMSApplication(...)   # builds config, logger, core (may fail softly), launcher (always)
         app.run():
           thread T1 = runManagementServer(event)   # IPC server start → event.set() → core.run() forever (or log error if core is None)
           event.wait()                              # IPC socket exists (also set when IPC start failed: error is only logged)
           thread T0 = runWebServer()                # launcher.run() → blocks in subprocess.run
```
Threads are non-daemon; the main thread returns after starting them. Termination: Ctrl-C / SIGTERM must stop the Streamlit subprocess and the core loop thread; there is no graceful shutdown code (core loop is `while True`). Restart (systemd/Docker/add-on) is the only way to apply configuration changes. The IPC thread is a daemon.

## WEB-D-005 Per-browser-session bootstrap — OBSERVED

`init_session()` (called lazily by `get_socket_client()`, `trad()`, or the config page): creates `st.session_state.unix_socket_client`, `.lang`, `.configurator` (ConfigurationManager over `paths`), `.configurator_path` (= main configuration file), `.conf_has_updated_running = False`. Page entry order: Streamlit executes the entry script (Dashboard) and the selected page script on every interaction (rerun); the sidebar title `OpenHEMS` and `set_page_config(page_title="OpenHEMS", layout="wide")` are set only in non-light mode; light mode (`?n=1`) injects CSS hiding sidebar, header and footer.
Languages: `en`, `fr` (others fall back to `en`). Most page strings are hard-coded French (WEB-F-001..006 notes); only the dashboard/config tooltips use translation keys.

## WEB-D-006 Configuration page behaviour — OBSERVED

State machine `ConfigEditionState`: `YAML_EDITOR(0)`, `ASSISTANT_WARNING(1)`, `ASSISTANT(2)`, stored in `st.session_state.config_ui_editor`; a state change triggers `st.rerun()`.
- Initial state: no node configured → ASSISTANT; else YAML_EDITOR (the assistant is then cancellable).
- "Running vs file" comparison (`get_current_configuration`): the *running* configuration is what the core loaded (reconstructed by `retrieveYamlConfig`, i.e. differences from defaults across all layers); if it differs from the main file on disk, the editor edits a temporary copy `.tmp.<name>` holding the running configuration and renames it over the main file on save; after the first save `conf_has_updated_running = True` and the page shows `⚠️ La configuration a été modifiée,\n pour la prendre en compte veuillez redémarrer`.
- YAML editor: Monaco editor with the JSON schema; text is validated live (`✅ Fichier YAML valide !` / `❌ Fichier YAML invalide selon le schéma JSON. : <error>`); buttons `💾 Sauvegarder` (validate then write, `✅ Fichier YAML sauvegardé !`) and `✏️ Assistant d'édition de configuration` (→ ASSISTANT_WARNING: warns of possible loss of formatting/information; `✅ Oui, ouvrir l’assistant` / `❌ Non, annuler`).
- Assistant: steps `0 warning → 1 solar panels → 2 battery → 3 supplier/contract (catalogue `data/ennergy_supplier.yaml`) → 4 devices (add/edit/cancel, HA entity search through `list_components`, cached 1 h) → 5 summary & save`; a progress bar shows `(current / total)`; `🚀 Commencer`, `⬅️ Précédent`, `Suivant ➡️`, `✅ Générer la configuration OpenHEMS`. Saving merges the generated nodes into the main file (device nodes `class: switch`, `id` = lower-cased name) after schema validation. (Contract/solar/battery generation details not analysed, F-047.)
- Save errors: schema failure raises `jsonschema.ValidationError` to the caller (editor shows the message).

## WEB-D-007 Deployment modes — OBSERVED

| Mode | Launch | Web specifics |
|---|---|---|
| Standalone (Linux) | `scripts/openhems.sh start|stop|update|install` sourcing `openhems.standalone.inc.sh`; or `python src/openhems/main.py`; systemd unit `systemd/openhems.service` executes `main.py` directly (path hard-coded to a developer machine, F-054) | VPN via local `wg-quick`; configuration default `<repo>/config/openhems.yaml` |
| Docker | image from `Dockerfile`; `ENTRYPOINT uv run --directory /app src/openhems/main.py -l /log/openhems.log --docker`; `EXPOSE 8000`; volumes `/log`, `/app/config`; `scripts/openhems.sh` (docker mode) pulls/stops/starts the container and installs a systemd service plus an `incron` rule on `/data/vpn/request` running `scripts/vpn_server.py` on the host | VPN through shared files `/opt/vpn/{request,response}` ↔ host `/data/vpn` |
| Home-Assistant add-on | same image; the supervisor injects `SUPERVISOR_TOKEN` (core uses `http://supervisor/core/api`); user opens the add-on "web interface" | Logging goes to stdout only in Docker (`-d`); the dashboard is embedded as an HA "web page" tile with `?n=1` (WEB-F-002) |

Reverse proxy (HTTPS): `reverse-proxy-https/nginx.conf` + `reverse-proxy-ssl.conf` (nginx in front of port 8000; not analysed in detail, F-047).
