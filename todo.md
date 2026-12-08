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


# Report

## Serious: features that don't work correctly

### IHM

* Done: A programmed duration can be reset (Dashboard.py:199-209). result.node keeps its value between page refreshes, so each refresh sends the old duration to the core again. This can overwrite the countdown, for example when you change another device.
* Done: Large replies from the core are cut off (unix_socket_client.py:39, outside web/). It reads at most 8192 bytes in one go. Confirmed: a list of 600 names comes back as None, and a long schedule list would too.
* The assistant loses most of what you enter (02_Configuration.py:116-143). Only devices are saved; solar panels, battery and electricity contract are dropped, as are minimum power and minimum duration.
* The assistant lists the wrong things (home_assistant_api.py:146). It calls /components, which returns integrations, not entities such as sensor.xxx. /states is the call that returns entities.
* The VPN page crashes (03_VPN.py:13). Confirmed: st.session_state.context is never set anywhere.
* The VPN interface name looks mistyped (driver_vpn.py:30). It is "wgo" (letter o), but your install script creates wg0 (zero).



## Medium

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


### IHM

* Done: web_pyramid.py appears to be the old interface, since nothing imports it. Its templates/ and js/params.js could probably go with it.
* trad() and load_translations() are never called, and the path they use is wrong (src/src/...).
* manage_schedules_page() and its helpers in Dashboard.py were replaced by manage_schedules_page2().

