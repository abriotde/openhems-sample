---
id: OHEMS-CFG-001
name: Configuration
level: L2
document: FRD
status: DRAFT
origin: reverse-engineered
refines: OHEMS-GEN-C-003
---

# OHEMS-CFG-001 — Configuration

| ID | Requirement | Origin | Verified by |
|---|---|---|---|
| CFG-F-001 | Configuration is layered: built-in defaults < user YAML file < `<name>.secret.<ext>` next to it (if present). Later layers override earlier ones. | OBSERVED | T-CONFIG-1 |
| CFG-F-002 | A key not known to the defaults is rejected (`ConfigurationException`) when a user file is loaded. | OBSERVED | none |
| CFG-F-003 | Node and strategy entries are completed with the defaults of their `class` (case-insensitive); missing `class` or unknown class is an error. | OBSERVED | T-MISSING-1 (indirect) |
| CFG-F-004 | Values are converted to the type of their default (int, float, bool, str, list). | OBSERVED | T-CONFIG-1 |
| CFG-F-005 | The configuration can be saved: only values differing from defaults are written; any existing file is first renamed with a timestamp suffix. | OBSERVED | T-CONFIG-1 |
| CFG-F-006 | Initialisation errors do not stop the application: they become warnings shown in the web UI, and the web server still starts. | DOCUMENTED | T-MISSING-1, T-FAKEHA-1 |
| CFG-F-007 | The user can edit the configuration in the web UI: an advanced YAML editor validated against a JSON schema, and a step-by-step assistant (solar panels, battery, supplier contract, devices) that generates the YAML. | DOCUMENTED / OBSERVED (assistant not analysed in depth — ASSUMPTION for details) | none |
| CFG-F-009 | *(proposed, `status: PENDING`)* Dry-run (INT-F-006) is activated by the configuration key `server.dryRun` (default false) or by a command-line flag, which wins over the key. When active, the start notification says so, and a warning is shown on the dashboard. | change request | T-DRY-3 (planned) |
| CFG-F-008 | Configuration keys have tooltips and translations in English and French. | OBSERVED | none |
