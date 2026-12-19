# Changelog

## Unreleased
### Improvement
* Core/planner/driver : Conso API (https://conso.boris.sh) for a Linky without instantaneous power (TIC). With the `driver` section (`{class: france_linky, version: 2.0, conso_token, conso_prm}`, driver in `modules/planner/driver`), the planner uses the consumption of the previous days (load curve, requested once a day at most) when it has no recorded history, and the grid node can have no `currentPower`.
* Web : The configuration assistant asks if the Linky gives the instantaneous power. If not, it explains how to create the Conso API token (with the link) and saves it. The token is hidden in the web interface like the other secrets.

## 0.4.4 - 2026-12-18
### Improvement
* Core : Planner strategy : live reaction to solar surplus (`surplus: true`). A scheduled device can run outside of its plan when there is enough surplus: `surplusPower` if set, else its max power, or enough to cost no more than in the cheapest hours.
* Web : New configuration assistant. Grid and contract (Base, off-peak, Tempo, Sobry, Frank), solar panels and surplus, battery, devices with constraints. It is pre-filled with the current configuration and shows the changes before saving.
* Core + Web : New ways to program a device, to choose on the dashboard : a number of kWh, a cycle (finished after a configured time without power, not interrupted before), or whenever electricity is the cheapest or there is solar surplus.
* Web : The dashboard says when the configuration has been modified and a restart is needed.
* Web : Download a diagnostic (configuration, programs, history, logs, without secrets) from the new Support page (ex VPN), to get help on a problem.
* Web : Remote help on the Support page with NetBird, enabled by the user for 2 hours. Only available with environment variable `OPENHEMS_VPN=1`.
* Web : Tokens and passwords of the configuration are hidden in the web interface. Changing the server URL asks to type the token again.

### FIX
* Core : An invalid configuration key logged the whole configuration, including the token.
* Core : A configuration with a battery crashed at the first loop.
* Web : Home-Assistant entities were not listed in the configuration assistant.
* Web : The configuration schema refused valid configurations (solarpanel, marginPower, constraints...).

## 0.4.2 - 2026-12-16
### FIX
* FIX notifications pb
* FIX pylint: remove  disable=import problems : change to a more idomatic system, this changed call. > Check Home-Assistant add-on !!!
* FIX pylint: remove  disable=condition-evals-to-constant, disable=redefined-builtin, eval-used, bad-indentation (indent with tab), too-few-public-methods, protected-access

## 0.4.1 - 2026-12-15
### Improvement
* ADD core: Optimize with a planning (use a cache for forecast).
* ADD web/timeline : Timeline page
* ADD contract: Flexible contract (based on ) : "Frank Energy"/"Contrat dynamique" & Sobry SoFlex contrat management.
* ADD network/driver: Jeedom & Domoticz API compatibily (not tested).

### FIX
* FIX pylint: invalid-name, change .pylintrc to snake_case as conventions

## 0.4.0 - 2026-12-10
### Improvement
* Update dependancies
* Core : Planner strategy (`class: planner`). Plans when to run each scheduled device to pay the least : cheapest time slots before the deadline, solar surplus forecast from the history counted at the sell price, grid power limit, `minDurationOn` respected. Works with any contract, no EMHASS or Internet needed. The base strategy now evaluates with the cycle time (simulated or not) instead of the wall clock.
* Core : Arbiter. Strategies only send requests ; the arbiter is the only one which gives orders to devices. At the end of each cycle it resolves conflicts between strategies (the first of `server.strategies` wins), switches on by device priority within the power margin whatever the strategy, and retries persistent requests (like the end of off-peak period) until constraints allow them. Safety (over-load, constraints, feedback regulation) stays immediate, through the arbiter.
* Core : History. Power of each node, electricity prices and switching decisions (who, when, why) are recorded in a SQLite database (see `server.db` in the configuration). The history is rolling: older than `retentionDays` or over `maxSizeMB` is deleted.

### FIX
* Core : Devices can stay disabled after an overload (re-activation test was reversed).
* Core : The optimization of strategies (EMHASS, annealing) reran every cycle while a device was scheduled.
* Core : Off-peak hours of 'generic' and 'rteheurescreuses' contracts were ignored (configuration key mismatch).
* Core : EMHASS strategy switched off devices of other strategies when it had no plan.
* Core : Failure of a Home-Assistant switch command (HTTP error) aborted the loop cycle.
* Core : Home-Assistant token was written in logs.
* Core : EMHASS strategy compatible with EMHASS 0.20 (async API, deferrable loads as runtime parameters).

## 0.3.6 - 2026-12-08
### FIX
* IHM bugs : uncheck device don't crash
* IHM : A programmed duration can be reset. result.node keeps its value between page refreshes, so each refresh sends the old duration to the core again. This can overwrite the countdown, for example when you change another device.
* IHM : Buffer-overflow on unix socket : 8192 bytes in one go
* Core : The minPower constraint crashes (node.py:90). The error message is built from a tuple, which raises TypeError. Your voiture has minPower: 1, so once it's on and draws less than that for 60 s (battery full, for example), each cycle stops before the strategies run. No device gets switched on or off by them, including at the end of off-peak hours.
* Core : The power margin can be exceeded. StrategyNode FIX receives the logger as its isOn value, so the margin isn't always reduced after switching a device on. With 3000 W available, my test switched on two 2000 W devices. The overload check should only catch this on the next cycle.

### Improvement
* Add OpenSpecificationFramework
* Add test with fake home-assistant

## 0.3.5 - 2026-07-01
### Improvement
- IHM/Dashbord : Get back from table to old programmable device component
    Better UI + Esier to add different device type (i.e. power command instead of duration).

## 0.3.4 - 2026-06-23
### FIX
- core FIX

### Improvement
- On web/dashboard : duration as time instead of int/seconds.
- IHM/config : concat all configuration files to edit a complete one and other improvments.

## 0.3.3 - 2026-06-16
### FIX
- crash on use OnNodeManager : HomeAssistantApi.switchOn() : 'OnNodeManager' object has no attribute 'nameid'
- Install as standalone
- Webpages and update
- Use ProjectConfiguration : use importlib.metadata() when installed and pyproject.toml overwise
### Improvement
- Update documentation (for Streamlit mainly)

## 0.3.2 - 2026-06-04
### Fix
- run from other path (Docker, Home-Assistant add-on... )
- start allways the Web server.
- should work on Home-Assistant

## 0.3.1 - 2026-05-29
### FIX
- Add missing package to dependancies
- Set path as configurables
- Fix using it as Python package
- Add a test to avoid this in futur

## 0.3.0 - 2026-05-24
### Improvement
- Change Web interface from Pyramid to Streamlit
- Add a Unix socket for communication between Web and Core application.
- Simplify Dockerfile
- Start migration to standard python naming and indenting convention.

## 0.2.16 - 2026-01-29
### Fix
- Install scripts
- As no update during a long time, some modules was up dated and generates bug with our code. We fix them.

## 0.2.15 - 2025-08-26
### Fix
- To allow update Python package to update HomeAsistant addon.

## 0.2.14 - 2025-08-26
### Fix
- Start Web Server even if nothing ok. In order to fix HomeAssistant add-on.

## 0.2.13 - 2025-08-22
### Fix
- Small fix for SolarNoSellStrategy

## 0.2.12 - 2025-06-12
### Improvement
- Separate feedbackSwitch

### Fix
- Catch all errors on server loop to avoid crash the thread.
- when started manually a switch, there was no call to decrementTime

## 0.2.11 - 2025-05-21
### Improvement
- ADD Notify loop errors on dashboard.

## 0.2.10 - 2025-04-26
### Improvement
- MOD readme : To catch attention, add screenshot + install insstructions
- ADD Switch witch are not switchable by home automation : It allow reduce margin because we can count heavy consumer that are not switchable to avoid black-out (on off-peak time-slots).
- ADD Sqlite3 DB to record/analyze behavior of switch : guess characteristics.
- ADD FeedbackSwitch with a modelization by polynomial regression

## 0.2.9 - 2025-04-18
## FIX
- MOD Avoid import sko.GA (witch need pip) when not used (not using annealing strategy)

### Improvement
- ADD web page to get basic informations : The most important is 'version'
- ADD automatic switch : switch on when you can until X occured.
- MOD readme : add white_check_mark.
- ADD web tooltips on dynamic popup (for nodes/strategies) and update translations

## 0.2.8 - 2025-04-15
### Fix
- FIX strategy/annealing : Use genetic algorythm for more reliable results.
- FIX node/solarpanel :  add tests on it and complete class attributes.

### Improvement
- ADD dev : manage time by event subsuscription : registerDecrementTime
- MOD strategy/solarnosell : Add some more complex parameters for finer configuration.
- MOD doc : ADD autogeneration of docstring
- MOD doc : Update configure/usage
- MOD test : Improve

## 0.2.7 - 2025-04-07
### Fix
- FIX Home-Assistant addon, create /etc/openhems/openhems.yaml (config file) if not exists.

## 0.2.6 - 2025-04-07
To fix Home-Assistant addon, must upgrade version for so few.

### Fix
- FIX Start even if CastException or over at init.

## 0.2.5 - 2025-04-06
To fix Home-Assistant addon, must upgrade version for so few.

### Fix
- FIX Start even if the classname is missing or miss configured.

## 0.2.4 - 2025-04-05
### Fix
- FIX web /params UI for editing configuration
- FIX : Start even if a critical parameter of a node fail to get values.
- FIX : Start even if logfile is unknown or Home-Assistant API unavailable.

## 0.2.3 - 2025-04-03
Want to extends possibilities. For the moment it do not run ok, but write down main ideas and try to determine main usable strategies.

### Improvement
- ADD SolarNoSellStrategy
- ADD SimulatedAnnealing Strategy (do not work)
- ADD first notions of variable device
- Factorize code for strategy using an algo running not at each cycle : emhass & annealing
- Update documentation

## 0.2.2 - 2025-04-01
### Fix
- FIX security against over-load problems + add devices deactivation to avoid ping-pong effect.

### Improvement
- ADD multi hours-ranges for contract. Before we have only 2 : peak-hours and off-peak.
- ADD priority notion for devices.
- Improve test_server.py with multi-cycle and test security against over-load.

## 0.2.1 - 2025-03-27
### Fix
- FIX docker stability
- FIX integration for Home-Assisant.

### Improvement
- Update Documentation

## 0.2.0 - 2025-03-24
### Fix
- Configuration UI : It was broken since the possibility to have multiple strategies. It was not very stable even before.
- Emhass : it was broken too since multi-strategies
- Improve autostart with systemd while running OpenHEMS on separate docker (Not in HAOS).
- Bug, not decreasing device duration, fixed.

### Improvement
- ADD call to a web API to get RTE Tempo color

### Todo
- Improve stability of
- Update documentations

## 0.1.14 - 2025-02-20
### Fix
- Fix pip package usage : Add necessary datas and correct paths. The goal is to create Home-Assistant integration.

## 0.1.13 - 2025-02-20

## 0.1.12 - 2025-02-20

## 0.1.11 - 2025-02-20

## 0.1.10 - 2025-02-20

## 0.1.9 - 2025-02-19
### Improvement
- Publish openhems as PIP package (Same version). The goal is put it in Home-Assistant's addon.
- Lots of work done on website and hardware study but not on openhems-sample.

### Fix
- Github action python-publish.yml

## 0.1.8 - 2025-01-29
### Improvement
- ADD strategy : Use timeout on scheduled devices to respect constraints
- MOD doc : Add usage documentation
- MOD contract : API to get current pricing and in futur

### Fix

### TODO
- Use internet to get Tempo color instead of HA plugin

## 0.1.7 - 2025-01-03
### Improvement
- MOD : Multi-strategy
- MOD : Add SwitchOffStrategy with extra conditions.

### Fix
- Improve logs with Docker

### TODO
- Update UI YAML edition

## 0.1.6 - 2025-01-03
### Improvement
- MOD log for docker on stdout
- MOD : some more log.

### Fix
- FIX cast_utility.toTypeInt("0.0") crash

## 0.1.5 - 2024-12-10
### Improvement
- ADD IHM for editing YAML configuration
- ADD resilience on error: Start anyway Web server and display errors and configuration screen to fix them.
- UPDATE documentation
- ADD some translation system.
- MOD configuration : Create localization "header" for place/hours/language.

## 0.1.4 - 2024-11-18
### Improvement
- ADD Auto-génération of Emhass yaml configuration => Avoid problems
- ADD notion of Contract to manage peak-hours "dynamically".
- MOD ConfigurationManager : get sub-dict of sub-configurations
- UPDATE Emhass

### Fix
- FIX Install OpenHEMS as docker (And command VPN)
- FIX Pipelines

## 0.1.3 - 2024-11-18
### Improvement
- Aplication as a Docker

### Fix
- FIX and stabilize Emhass

## 0.1.2 - 2024-10-11
### Improvement
- EmhassStrategy
- Fatorize code
- Changelog

## 0.1.1 - 2024-10-04
### Improvement
- Ehmass POC
- Tests (FakeNetworkUpdater)
- Pipelines => Pylint, Codecov, pip
- Documentation on readthedoc
### Fix
- HomeAssistantStrategy
- Pipelines : Pylint + Codecov => Improve code reliability and lisibility

## 0.1.0 - 2024-08-25
### Improvement
- HomeAssistantStrategy
- Loging system with logrotate
- Install scripts
- Auto-Upgrade system
