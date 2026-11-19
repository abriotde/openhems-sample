---
id: OHEMS-WEB-001
name: Web user interface
level: L2
document: FRD
status: DRAFT
origin: reverse-engineered
refines: OHEMS-GEN-C-003
---

# OHEMS-WEB-001 — Web user interface

The UI is a multi-page web application; pages are in French (hard-coded), with English/French translation keys for some labels.

| ID | Requirement | Origin | Verified by |
|---|---|---|---|
| WEB-F-001 | **Dashboard** (main page): one row per schedulable device with an enable checkbox, a duration (HH:MM) and a timeout (HH:MM, shown with the resulting date). Changes are sent to the core immediately. If the core cannot be reached, a warning is shown. | DOCUMENTED | T-DASH-1 (smoke) |
| WEB-F-002 | **Light mode**: with query `?n=1` the sidebar, header and footer are hidden, so the page fits a Home-Assistant "web page" tile. | DOCUMENTED | none |
| WEB-F-003 | **Configuration** page: see CFG-F-007. | DOCUMENTED | none |
| WEB-F-004 | **VPN** page: shows whether the WireGuard VPN is up and lets the user connect/disconnect. Currently non-functional (F-037). | OBSERVED | none |
| WEB-F-005 | **About** page: name, version, licence, links and contact from project metadata. | OBSERVED | none |
| WEB-F-006 | **Timeline** page: zoomable timeline of past/future actions. Unfinished; shows a static JSON file that is not shipped (F-005). | OBSERVED | none |
| WEB-F-008 | **Launch**: the web UI is started automatically by the application, after the core's IPC server is up, on port `server.port` (default 8000, override `-p`). It is started even when the core failed to initialise, so the user can read the warnings and fix the configuration. | DOCUMENTED (changelog 0.2.14, 0.3.2) | T-STREAMLIT-1 (test mode only) |
| WEB-F-009 | **Lifecycle**: the UI is served until the application stops; configuration changes saved from the UI take effect only after a restart (the UI says so). If the web process dies it is not restarted. | OBSERVED | none |
| WEB-F-010 | **Access**: the UI is reached from a browser, from the Home-Assistant add-on "web interface", or as an HA "web page" tile (URL + `/?n=1`). No built-in login; protection is a deployment concern. | DOCUMENTED / OBSERVED | none |
| WEB-F-007 | The web application learns of the core only through the IPC (L4 `ipc`); it can list the HA components to help configuration. | OBSERVED | none |
