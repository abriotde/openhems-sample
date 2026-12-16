# Administration
- Contact installer
- Open Home Fundation https://www.openhomefoundation.org/ ?
- funding/crowd : kickstarter

# Integration
- IA to formulate predictions.
- IA to command OpenHEMS devices ("Start the washing machine") & as "Personnal Assistant"
- A dashboard to see the house state. (https://github.com/flixlix/flixlix-cards)


# Development
- dev/db : A dashboard to see history/previsions : IHM + DB + integrations.
- dev/node : When get curentPower, check maxPower and update it if needed.
- dev/publicpowergrid : Add variable maximum power consumption for time-slots.
- dev/updater : Add HomeStateUpdater from OpenHAB, Jeedom, Domoticz.
- dev/strategy : Add solar panel without internet, use Python skyfield module or pvlib module
- dev/datas : Script to get EDF datas to update default values.
- dev/schedule : Set available schedule by power (Kwh) instead of time.
- dev/maintenance Add remote SSH maintenance (on 'dev')
- dev/admin : PyPi : https://pypi.org/project/emhass/
- dev/schedule : Gestion des Kw consommés dans le but de facturer au Kw
- dev/admin : configure HTML root for proxy.
- dev/schedule/automatic : For devices with a sensor witch give a value to maintain in a range goal (VMC, water heater, freezer, heater) => need to introduce an emergency notion && an average frequency
- dev/rust : re-implement it as Rust or Go? Warning for IA...
- dev/maintenance : Package Python app as runable without venv : Nuitka or UV, cf branch "packaging"
- dev/admin : Run openhems as user 'openhems' instead root
- Implement ISO-50001 : Certification for EMS.

# To Check
- Works with hybrid and standard inverters

# Comunity

* Community files:
CONTRIBUTING.md (move the dev section there), CODE_OF_CONDUCT.md and SECURITY.md, so GitHub shows its "Community standards" checklist.
Issue templates in .github/ISSUE_TEMPLATE/ for bugs and feature requests, which ask for the version, config and log lines. Today people send logs ad hoc, and the template would have saved us a round trip.
Good "first issue" and "help wanted" labels.
* Releases: your CHANGELOG is detailed. Publishing it as GitHub Releases per version, and keeping the PyPI version in sync, helps users and the add-on. As of earlier, PyPI had 0.4.1 while this tree already contains later work.
* Quality signals: pylint.yml and codecov.yml already exist. Now that pylint is at 10/10 with no disables, adding a pylint badge and making the check fail below 10 would be a good selling point. CI should run on uv sync plus pytest, as the README says.
* Easier adoption:
 - A short demo GIF or video in English (the existing video is in French).
 - Presence in the Home Assistant community forum, Reddit r/homeassistant and r/solar, and the HACS and "awesome-home-assistant" lists.
 - A docker run one-liner for people without HAOS.
* Beta-testers for Domoticz and Jeedom: a pinned GitHub Discussion thread titled "Beta test: Domoticz/Jeedom" with a checklist would help. These are the integrations most likely to bring new users.
* Docs: features.md, todo.md and L1–L6 hold specification material. Link to what is useful and move the rest under docs/. The repo root is crowded: listExeFiles.sh, main.build, venvemhass, openhems.db and coverage.xml are build or runtime files that shouldn't be tracked or visible.
* Security: the docs flag that the config editor in the web UI has no authentication (finding F-019). Before promoting the project widely, add at least a warning in the README and a recommendation to run behind a reverse proxy. You already have a reverse-proxy-https folder.

# Report

## Serious: features that don't work correctly

### Core

* Done: The minPower constraint crashes (node.py:90). The error message is built from a tuple, which raises TypeError. Your voiture has minPower: 1, so once it's on and draws less than that for 60 s (battery full, for example), each cycle stops before the strategies run. No device gets switched on or off by them, including at the end of off-peak hours.
* Done: The power margin can be exceeded (energy_strategy.py:85 and 263). StrategyNode receives the logger as its isOn value, so the margin isn't always reduced after switching a device on. With 3000 W available, my test switched on two 2000 W devices. The overload check should only catch this on the next cycle.
* Your off-peak hours can be ignored (rte_contract.py:239-241, generic_contract.py:43-46). The code reads offpeakHoursRanges or hoursRanges, while the defaults and schema use offpeakhoursranges. With rteheurescreuses, the prices are lost too. rtetempo isn't affected.

### IHM

* Done: A programmed duration can be reset (Dashboard.py:199-209). result.node keeps its value between page refreshes, so each refresh sends the old duration to the core again. This can overwrite the countdown, for example when you change another device.
* Done: Large replies from the core are cut off (unix_socket_client.py:39, outside web/). It reads at most 8192 bytes in one go. Confirmed: a list of 600 names comes back as None, and a long schedule list would too.
* The assistant loses most of what you enter (02_Configuration.py:116-143). Only devices are saved; solar panels, battery and electricity contract are dropped, as are minimum power and minimum duration.
* The assistant lists the wrong things (home_assistant_api.py:146). It calls /components, which returns integrations, not entities such as sensor.xxx. /states is the call that returns entities.
* The VPN page crashes (03_VPN.py:13). Confirmed: st.session_state.context is never set anywhere.
* The VPN interface name looks mistyped (driver_vpn.py:30). It is "wgo" (letter o), but your install script creates wg0 (zero).



## Medium

### Core

* rtetarifbleu can't be loaded: TypeError on creation (rte_contract.py:258).
* A switch without strategy fails at load: getDefaultStrategy() doesn't exist (homestate_updater.py:253).
* The off-peak cache cleanup is inverted (offpeak_strategy.py:67). It keeps past periods and drops future ones, which can skew the forced start times before a deadline.
* A sensor reporting unknown aborts the update (cast_utility.py:38). Negative decimals such as -150.5 are also rejected (line 10).
* Grouped notifications are never sent: nothing calls NotificationManager.loop(). It would also crash with KeyError if called (notification_manager.py:182-185).
* Configuration type conversions are thrown away (configuration_manager.py:86).
* Rotated logs land in the current directory, not next to the log file (util/logging.py:19).

### IHM

* Done: Device ID and name: they look swapped when saving (lines 133-134).
* Done: No timeout set: the dashboard probably shows "Before null" (streamlit_component.js:29).
* YAML typo: a syntax error in the editor crashes the page, because only schema errors are caught (02_Configuration.py:703).
* Off-peak strategy: it is never offered, because contract is a dictionary but is compared with names (line 231).
* Timeline page: it only finds timeline_data.json if the server is started from src/.


## Security

### IHM

* I saw no login in the web code. Unless something in front of it protects it, anyone on your network can edit the configuration, including the Home Assistant token.


## Cleanup

### Core

* rte_contract.py:60-61 has an API client ID and secret in comments. If they're real, revoke them, since removing the lines won't erase them from Git history.
* A specific phone's ID is hardcoded for notifications (home_assistant_api.py:196).

### IHM

* Done: web_pyramid.py appears to be the old interface, since nothing imports it. Its templates/ and js/params.js could probably go with it.
* trad() and load_translations() are never called, and the path they use is wrong (src/src/...).
* manage_schedules_page() and its helpers in Dashboard.py were replaced by manage_schedules_page2().


* Next I'd suggest adding a live solar-surplus reaction on top of the plan, or a page to show the plan.
* Use of pulp (LP modeler)
