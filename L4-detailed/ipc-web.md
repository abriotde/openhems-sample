---
id: OHEMS-IPC-D-001
name: Core/web IPC and web pages
level: L4
document: SDD
status: DRAFT
origin: reverse-engineered
refines: [WEB-F-001, WEB-F-002, WEB-F-004, WEB-F-007, ARC-C-011, ARC-C-012]
---

# OHEMS-IPC-D-001 — IPC and web

## Unix-socket protocol — OBSERVED

Stream Unix socket at `server.socketpath` (default `/tmp/openhems.sock`; an existing file is deleted at start; backlog 16). One request per connection. Connections are read in parallel, requests are handled sequentially. Request: one JSON object with `action`, terminated by `\n`, ≤ 1 MiB, to be received within 5 s (else the connection is closed). The client times out after 15 s.

| `action` | Extra fields | Response (client reads until the server closes the connection) |
|---|---|---|
| `get_schedule` | – | JSON object `{ <nodeId>: {"name","duration","timeout","timeout_dt"} }` (see `network.md` schedule export) |
| `update_schedule` | `id` (node id, required), `duration` (int s), `timeout` (`null` or `"YYYY-MM-DD HH:MM"`/`"…THH:MM…"`, only the first 16 characters used) | `{"status":"ok"}` after `set_schedule(duration, timeout)` |
| `list_components` | – | JSON list of HA components (fake network: a fixed demo list) |
| unknown | – | connection closed, no answer |

Errors: `JSONDecodeError`, `ConnectionResetError`, `BrokenPipeError`, `AttributeError` → `{"error": "<str(e)>"}` and message on stderr. An unknown `id` raises `KeyError` which is not handled and ends the accept thread (F-014). Client wrapper errors are shown with `st.error` and yield `None`: `Erreur de communication avec le core : <e>`, `UnixSocketClient.connect : Missing socket '<path>'  : <e>`, `Socket connection refused to <path> : <e>`. `update_schedule(id, duration, timeout)`: `timeout == ""` → None; returns True if status ok, the error text if any, or `Fail update schedule: no response from server`.

## Web start-up, session, configuration page

Moved to [web-launch.md](web-launch.md) (WEB-D-001..007; single source of truth, C-003). Translation keys (`data/keys_en.yaml`, `keys_fr.yaml`): `htmlTitleDescriptions.*`, `web.defaultTooltip` (`{tooltip} (default is '{defaultValue}')`), `text_for`, `text_before`, `tooltip_duration`, `tooltip_timeout`; unknown key → key title-cased with `_`→space.

## Dashboard — OBSERVED

Page title (non-light mode) `Gestion des programmations`; warning `Erreur lors de la récupération des appareils programmables.` when the core returns nothing. Per device a custom component receives `{node, id, translate{tooltip_duration:"Durée", tooltip_timeout:"Timeout", for:"Pendant", before:"Fin avant"}, img{hourglass, alarm}}`. In the component: checkbox on ⇔ duration > 0; duration shown `HH:MM` (seconds dropped); unchecked → duration 0; blur on duration → seconds = (h·60+m)·60 (`""`/`00:00` → 0); timeout `HH:MM` (`""`/`00:00` → empty). On each change the page converts `timeout`: `"0"` → None else next occurrence of `HH:MM` → `"YYYY-MM-DD HH:MM"` and calls `update_schedule`. A legacy table version (`manage_schedules_page`, `data_editor` + button `💾 Appliquer les modifications`, messages `Programmations mises à jour !` / `Aucune modification détectée.`) is kept but unused. Light mode CSS hides `[data-testid="stSidebar"]`, `header`, `footer`.

## Other pages — OBSERVED

| Page | Content |
|---|---|
| Configuration | See WEB-D-006 in [web-launch.md](web-launch.md). |
| VPN | `st.session_state.context.vpn_driver` — `context` is never set ⇒ `AttributeError` (F-037). Intended: `Contrôle VPN`, `VPN actif`/`VPN inactif`, buttons `🔌 Déconnecter`/`🔒 Connecter`. |
| About | `À propos d'OpenHEMS`: name, version, licence, URLs, contact from package metadata (or `pyproject.toml` when not installed). |
| Timeline | `streamlit_timeline` widget fed by `timeline_data.json` opened from the working directory; the file is not there (F-005). |

VPN drivers: WireGuard (`ip a | grep '<iface>:'` up test, `wg-quick up|down <iface>`, default interface `wgo`, F-037); in Docker the page talks to a host helper through files `/opt/vpn/request` (`start`|`stop`|`test`) and `/opt/vpn/response` (`up`|`down`), served by `server_vpn.py` polling every 10 s on the host (`/data/vpn`).
