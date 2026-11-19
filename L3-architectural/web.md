---
id: OHEMS-ARC-WEB-001
name: Web application architecture
level: L3
document: SDD
status: DRAFT
origin: reverse-engineered
refines: [ARC-C-012, ARC-C-011, ARC-C-014]
---

# OHEMS-ARC-WEB-001 — Web application architecture

Details of component ARC-C-012 (see [architecture](architecture.md)). Launch, lifecycle and deployment behaviour: L4 `web-launch.md`.

## Components

| ID | Component | Responsibility | Origin |
|---|---|---|---|
| WEB-C-001 | Launcher (`OpenhemsHTTPServer`) | Lives in the core process. Writes the session file, builds the Streamlit command, starts/stops the web process, picks the VPN driver (Docker → file-based client, else WireGuard). | OBSERVED |
| WEB-C-002 | Session file | YAML hand-over core → web: socket path, language, log path, configuration file paths. | OBSERVED |
| WEB-C-003 | Streamlit app (separate OS process) | Entry script = Dashboard (main page); Streamlit multipage discovery adds the sibling `pages/` scripts to the sidebar in file-name order: `01_Timeline`, `02_Configuration`, `03_VPN`, `04_About`. | OBSERVED |
| WEB-C-004 | Session bootstrap (`init_session`, `get_socket_client`, `trad`, `get_logger`) | Per browser session: socket client, language, ConfigurationManager over the session-file paths, "config edited" flags. Cached helpers (`st.cache_data`) for session file, logger, translations. | OBSERVED |
| WEB-C-005 | Device-programming component | Custom Streamlit v2 component: Python wrapper + JavaScript + CSS + SVG icons; sends `{node}` state back to Python. | OBSERVED |
| WEB-C-006 | IPC client | The only channel to the running core (schedules, HA component list). | OBSERVED |
| WEB-C-007 | VPN drivers | WireGuard (local commands) or request/response files for Docker; optional host helper `server_vpn.py`. | OBSERVED |
| WEB-C-008 | Config files access | The configuration page reads and writes the YAML files directly (no core involvement). | OBSERVED |
| WEB-C-009 | Legacy web (`web_pyramid.py`) | Previous Pyramid/HTTP implementation (≤ 0.2.x); no longer imported by the package (F-053). | OBSERVED |

## Process and trust model

```plantuml
@startuml
node "OpenHEMS main process" {
  component "Core loop thread" as Core
  component "IPC server thread" as IPCS
  component "Launcher thread (WEB-C-001)" as L
}
node "Streamlit process (one per OpenHEMS)" {
  component "Dashboard + pages" as P
  component "Session bootstrap" as S
}
file "streamlit_session.yaml" as SF
file "openhems.yaml (+ .secret)" as CF
actor Browser
cloud "Home-Assistant tile / ingress / reverse proxy" as Px
L --> SF : writes
L ..> P : spawns (python -m streamlit run)
S --> SF : reads
P --> IPCS : Unix socket (JSON)
IPCS --> Core : schedules, network
P --> CF : read/write (config page)
Browser --> Px
Px --> P : HTTP + WebSocket, port server.port
@enduml
```

Constraints (all `OBSERVED` unless noted):

| ID | Statement |
|---|---|
| WEB-R-001 | The web process is stateless regarding energy decisions; every device action goes through the IPC. Browser sessions are independent; there is no shared server-side user state besides the files and the core. |
| WEB-R-002 | The UI and the core share the host filesystem (session file, socket, configuration files); the web process therefore must run on the same host/container as the core. |
| WEB-R-003 | There is no authentication or authorisation layer; access control is delegated to the deployment (Home-Assistant add-on ingress, reverse proxy, VPN). `ASSUMPTION` on intent (F-019). |
| WEB-R-004 | A change saved from the configuration page is **not applied to the running core**; the page warns the user to restart (L4 WEB-D-006). |
| WEB-R-005 | The web process is started after the IPC socket exists, and is not supervised: if it exits, the core keeps running and the UI stays down (F-055). |
