# id: OHEMS-TST-001
# name: Functional tests (as they exist today)
# level: L5
# status: DRAFT
# origin: reverse-engineered   (describes tests/ as found; not approved, C-010)
# Notation: Gherkin. Each scenario names the L2/L4 elements it verifies and the Python test implementing it.
# Time: a fake clock; every `loop` call advances the clock; "margin" = Network.marginPowerOn (NET-D-005).

Feature: Offpeak strategy on a fake network
  Fixture tests/data/openhems_fake4tests.yaml: grid "linky" (maxPower 3100, marginPower 1000, contract rteTempo),
  switches pump (280 W, prio 60), car (1800 W, prio 50), machine (800 W, prio 40), strategy offpeak.

  # verifies: SCH-F-001, SCH-F-003, SCH-F-005, SAF-F-001, SAF-F-002, STR-F-002, STR-D-002
  # test: tests/test_offpeak_strategy.py::test_run_server   (T-OFFPEAK-1)  — passes
  @T-OFFPEAK-1
  Scenario: Devices run by priority within the margin and durations decrement only while on
    Given the clock is 2025-04-10 05:30:00 (off-peak) and pump, car, machine are scheduled for 3600 s
    And pump has timeout 08:00, car has timeout 23:00, machine has none
    When the core loops
    Then the node powers are pump 280, car 1800, machine 0 and the margin is 2100
    When the core loops again
    Then the powers are unchanged and the margin is 20
    When the core loops once more, then machine is switched on by the user and the core loops again
    Then the powers are 280 / 1800 / 0   # no margin assertion at this step in the test
    When the core loops once more
    Then the remaining durations are pump 3570, car 3570, machine 3600 and the margin is 20
    When the clock is 05:58:10, then 06:00:10, then 06:00:30 (peak starts at 06:00)
    Then the powers are pump 280, car 0, machine 0, the margin is 2100 and the durations are 1791, 1791, 3600
    When the clock is 06:30:22
    Then all devices are off, the margin is 1820 and the durations are 0, 1791, 3600
    When the clock is 06:30:10 (clock goes back)
    Then all devices are off, the margin is 2100 and the durations are unchanged
    When the clock is 22:01:00 then 22:02:00 (off-peak again)
    Then the powers are pump 0, car 1800, machine 0, the margin is -500 and the durations are 0, 1731, 3600
    When the clock is 22:40:00
    Then all devices are off, the margin is 300 and the durations are 0, 0, 3600
    When the clock is 23:00:00
    Then machine is on (800 W), the margin is 2100
    When the clock is 23:59:59
    Then machine's remaining duration is 1 s and the margin is 1300

  # verifies: SAF-F-008, CFG-F-006, STR-F-001, STR-F-002 (rejection without grid)
  # test: tests/test_offpeak_strategy.py::test_missing_key_parameters  (T-MISSING-1 = T-OFFPEAK-2)  — passes
  @T-MISSING-1 @T-OFFPEAK-2
  Scenario: A node with a missing mandatory key is skipped and the strategy depending on it is rejected
    Given tests/data/openhems_fake4tests_missingKeyParams.yaml (public grid without currentPower)
    When the application is created
    Then the server still exists
    And the warnings contain "Impossible to load publicpowergrid"
    And the warnings contain "OffPeak-strategy is useless without offpeak hours."

  # verifies: CFG-F-006, INT-F-001 (failure path), HA-D-001 error table
  # test: tests/test_offpeak_strategy.py::test_fake_call_homeassistant  (T-FAKEHA-1)  — passes
  @T-FAKEHA-1
  Scenario: Home-Assistant unreachable
    Given tests/data/openhems.yaml pointing to an unreachable HA URL
    When the application is created
    Then the warnings contain "Max retries exceeded with url: /api/states" and " timed out"
    And the web server object is still created

Feature: OpenHEMS against a fake Home-Assistant
  Infrastructure: tests/utils/fake_ha.py (see unit.md "Test infrastructure"). Fixture: grid sensor.grid_power (base load 300 W),
  switch.car + sensor.car_power (1800 W when on), strategy offpeak, generic contract off-peak 22h-6h, no Internet needed.
  Tests: tests/test_fake_ha.py.

  # verifies: INT-F-001, STR-F-002, SCH-F-001, SCH-F-003 — test_offpeak_switches_on_through_ha — passes
  @T-FAKEHA-2
  Scenario: Off-peak start is a Home-Assistant service call
    Given the clock is 2025-04-10 23:00:00 and the car is scheduled for 3600 s
    When the core loops
    Then HA received POST /api/services/switch/turn_on {"entity_id": "switch.car"} and switch.car is "on"
    When the core loops again
    Then the car draws 1800 W and its remaining duration is below 3600 s

  # verifies: STR-F-002 — test_peak_does_not_switch_on — passes
  @T-FAKEHA-3
  Scenario: Peak hours send nothing
    Given the clock is 2025-04-10 12:00:00 and the car is scheduled for 3600 s without timeout
    When the core loops
    Then HA received no turn_on call and switch.car is "off"

  # verifies: SAF-F-002 — test_overload_switches_off_through_ha — passes
  @T-FAKEHA-4
  Scenario: Overload switches the running device off through HA
    Given switch.car is on and the house base load rises to 5000 W (grid 6800 W, max 6000 W, margin 1000 W)
    When the core loops
    Then HA received switch/turn_off for switch.car and the node is deactivated

  # verifies: SAF-F-006, HA-D-001 (unavailable) — test_unavailable_sensor_raises_updater_exception — passes
  @T-FAKEHA-5
  Scenario: A sensor reporting "unavailable"
    Given sensor.grid_power reports "unavailable"
    When the core loops
    Then HomeStateUpdaterException is raised (run() logs it and notifies the user)

  # verifies: INT-F-002 — test_start_notification_reaches_ha — passes
  @T-FAKEHA-6
  Scenario: Start notification
    When the application is created
    Then HA received notify/persistent_notification with message "Start OpenHEMS." and one notify/send_message per notification

  # verifies: CFG-F-006, HA-D-001 (401) — test_wrong_token_is_a_warning — passes
  @T-FAKEHA-7
  Scenario: Wrong token
    Given HA rejects the token
    When the application is created
    Then the warnings contain "Fail get states of Home-Assistant"

  # verifies: QUA-F-004 — test_token_not_in_logs — EXPECTED FAILURE (F-016)
  @T-FAKEHA-8
  Scenario: Secrets are not logged
    Given HA rejects the token
    When the application is created
    Then no ERROR log or notification contains the token

  # verifies: SAF-F-006, HA-D-001 (service error) — test_failed_service_call_does_not_raise — EXPECTED FAILURE (F-058)
  @T-FAKEHA-9
  Scenario: A failing switch command leaves the device off without exception
    Given HA answers HTTP 500 to switch.turn_on and the car is scheduled during off-peak
    When the core loops
    Then no exception is raised and switch.car is "off"

  # verifies: WEB-F-007 — test_list_components — passes
  @T-FAKEHA-10
  Scenario: Component list
    Then network.listComponents() equals HA GET /api/components

  # verifies: SAF-F-005 (minPower) — test_min_power_pauses_remaining_time — passes
  @T-FAKEHA-11
  Scenario: A device under minPower stays on with its remaining time paused
    Given the car has minPower 1 and minPowerDelay 60, is scheduled during off-peak and draws 0 W
    When the core loops for longer than minPowerDelay
    Then switch.car stays "on", its remaining duration no longer decreases
    And one "Offending minPower" notification reaches HA
    And the duration decreases again once the car consumes power
    And the strategy still switches the car off after the end of off-peak

  # verifies: SAF-F-001 — test_margin_is_reduced_by_each_switch_on — passes
  @T-FAKEHA-12
  Scenario: Each switch-on reduces the available power margin
    Given 3000 W are available and two 2000 W devices are scheduled during off-peak
    When the core loops twice
    Then only the device with the highest priority is switched on

Feature: Dry-run mode  (PLANNED — spec change PENDING human approval; no test or code exists yet)
  Uses the fake HA fixture of T-FAKEHA-2.

  # verifies: INT-F-006, HA-D-DRY
  @T-DRY-1
  Scenario: Decisions are taken but not executed
    Given dry-run is active, the clock is 2025-04-10 23:00:00 and the car is scheduled for 3600 s
    When the core loops twice
    Then HA received no POST on /api/services/switch/*
    And switch.car is still "off" in HA
    And the log contains exactly one line "DRY-RUN: would switch on 'car' (switch.car)"
    And the car's remaining duration decreases on the second loop (virtual state, ASSUMPTION)

  # verifies: INT-F-006, SAF-F-002
  @T-DRY-2
  Scenario: Overload handling is only logged
    Given dry-run is active, the car is virtually on and the base load rises to 5000 W
    When the core loops
    Then no switch/turn_off is sent and the log contains "DRY-RUN: would switch off 'car' (switch.car)"

  # verifies: CFG-F-009
  @T-DRY-3
  Scenario Outline: Activation
    Given server.dryRun is <key> and the command line flag is <flag>
    Then dry-run is <active>
    Examples:
      | key   | flag    | active |
      | false | absent  | no     |
      | true  | absent  | yes    |
      | false | present | yes    |
    # and the start notification reads "Start OpenHEMS in dry-run mode: no device will be switched."

  # verifies: INT-F-006 (reads and notifications unchanged)
  @T-DRY-4
  Scenario: Reads and notifications still work in dry-run
    Given dry-run is active
    Then HA still receives GET /api/states every loop and notifications are still sent

Feature: Core/web IPC (tests/test_ipc.py)

  # verifies IPC-D — T-IPC-1 test_get_schedule, T-IPC-2 test_update_schedule, T-IPC-3 test_unknown_action_closes_without_answer — pass
  @T-IPC-1 @T-IPC-2 @T-IPC-3
  Scenario Outline: IPC requests
    When a client sends <request>
    Then the answer is <answer>
    Examples:
      | request                                                             | answer                                                              |
      | {"action":"get_schedule"}                                           | {"a": {"name":"A","duration":0,"timeout":"0","timeout_dt":null}}   |
      | {"action":"update_schedule","id":"a","duration":600,"timeout":"2030-01-02T03:04:59"} | {"status":"ok"}, duration 600, timeout 2030-01-02 03:04 |
      | {"action":"nope"}                                                   | connection closed, no data                                          |

  # verifies: SAF-F-006 / WEB-F-009 — test_unknown_id_does_not_kill_server — EXPECTED FAILURE (F-014)
  @T-IPC-4
  Scenario: An unknown schedule id does not stop the server
    When a client sends {"action":"update_schedule","id":"zzz"}
    Then a following get_schedule request is still answered

Feature: Other strategies (initial state only)

  # verifies: STR-F-004 (init only)  — test_solarnosell_strategy.py::test_run_server and ::test_without_publicpowergrid
  @T-NOSELL-1
  Scenario: nosell strategy starts with every device off
    Given tests/data/openhems_fake4tests_solarnosell.yaml
    Then pump, car, machine have power 0 and the margin is 2100
    And after one loop they are still 0
    # Variant without public grid: margin is -300.
    # NOT covered: any switching decision (F-008 would raise IndexError).

  # verifies: STR-F-005 (init only) — test_annealing_strategy.py::test_run_server (T-ANNEAL-1) — passes
  @T-ANNEAL-1
  Scenario: annealing strategy accepts three scheduled devices
    Given tests/data/openhems_fake4tests_annealing.yaml and pump, car, machine scheduled for 3600 s
    Then the three devices are at power 0 and the margin is 3100
    # result values are not asserted (random optimiser)

  # verifies: STR-F-006 — test_emhass_adapter.py::test_apply_emhass_strategy (T-EMHASS-1) — FAILS here (F-034)
  @T-EMHASS-1
  Scenario: emhass strategy applies a plan
    Given a configuration using a real Home-Assistant
    Then the server is created, device "voiture" is at 0 and scheduling it for 3600 s then looping does not fail
    # Observed failure: 'NoneType' object has no attribute 'loop' (server is None because HA is unreachable)

  # verifies: STR-F-007, SCH-F-009 — test_feedbackswitch.py::test_feedbackswitch_cycle (T-FEEDBACK-1) — FAILS (F-001)
  @T-FEEDBACK-1
  Scenario: Feedback pump keeps its sensor within [min,max]
    Given pump with sensor 12..23 starting at 05:30, random loop delays in [0.8, 1.2] s
    When the sensor rises 1 per loop to its max, falls to its min, and so on for two cycles
    Then the pump is on (280 W) while rising, off (0 W) while falling, on again after the last min
    # Observed failure: sqlite3.OperationalError: no such table: record (raised by Recorder.getDatas, F-001)

Feature: Contracts (need Internet: api-couleur-tempo.fr)

  # verifies: INT-F-004, TIM-D (tempo) — tests/test_contract_module.py::test_rtetempo_colors (T-TEMPO-1) — passes
  @T-TEMPO-1
  Scenario: Tempo colour lookups and caches
    Given an rtetempo contract and three past days of colours bleu, blanc, rouge found through the API
    Then callApiRteTempo(day) returns the matching colour
    And getColorDate(<day> 05:59:54) is the day before
    And two successive getNextColor() (resp. getCurColor()) calls return the same value

  # verifies: INT-F-004 — tests/test_contract_module.py::test_rtetempo_hoursranges (T-TEMPO-2) — passes
  @T-TEMPO-2
  Scenario Outline: Tempo day runs from 06:00 to 06:00
    Given a red day D
    When asking the hours ranges for <instant>
    Then the validity window is D 06:00:00 → D+1 06:00:00
    And off-peak is <offpeak>, cost 0.3 if off-peak else 0.6
    Examples:
      | instant        | offpeak |
      | D 06:00:00     | true    |
      | D 06:00:01     | false   |
      | D 23:59:59     | true    |
      | D+1 00:00:00   | true    |
      | D+1 00:00:01   | true    |
      | D+1 05:59:59   | true    |

Feature: Web dashboard

  # verifies: WEB-F-001 (smoke only) — tests/test_streamlit_dashboard.py::test_update_schedule_on_button_click (T-DASH-1) — passes
  @T-DASH-1
  Scenario: Dashboard renders with two schedules without exception
    Given a mocked socket client returning Heater (3600 s, 2025-12-31 23:59) and Pump (120 s)
    When the Dashboard page runs
    Then no exception is raised
    # The assertions on the editor, the save button and the error warning are disabled (tests prefixed `xtest_`).

  # verifies: ARC-R-001, IPC-D (startup) — tests/test_streamlit.py::test_streamlit (T-STREAMLIT-1) — passes
  @T-STREAMLIT-1
  Scenario: Web server answers HTTP 200 on port 8000 in test mode
    Given a fake network, a dummy IPC server and the Streamlit subprocess launched headless
    Then GET http://localhost:8000/ returns 200 within 30 s and the subprocess is terminated
