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
