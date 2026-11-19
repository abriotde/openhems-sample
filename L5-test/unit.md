---
id: OHEMS-TST-002
name: Unit tests, coverage map and results
level: L5
status: DRAFT
origin: reverse-engineered
---

# OHEMS-TST-002 — Unit tests, coverage map and results

Functional tests are in [functional.feature](functional.feature). This document covers the util-level tests, the mapping spec → test, what is **not** covered, and the last run.

## Util unit tests (`tests/test_util_module.py`) — pseudo-code

```python
# T-CONFIG-1  verifies CFG-F-001, CFG-F-004, CFG-F-005  (passes)
def test_configurations_manager():
    c = ConfigurationManager()
    assert c.get("api.url") == "http://192.168.1.202:8123/api"
    assert c.get("server.logfile") == ""
    c.addYamlConfig("tests/data/openhems_testutil.yaml")
    c.save("tests/data/openhems_test_save.tmp.yaml")
    assert lines(tmp) == lines("tests/data/openhems_test_save.yaml")   # saved diff vs defaults
    assert c.get("toto") is None
    assert ConfigurationManager.toTree({"key0.toto":"alpha","key0.key1":123,"al":[1,2,3]}) \
           == {'al':[1,2,3],'key0':{'key1':123,'toto':'alpha'}}

# T-CAST-1  verifies HA-D-001 cast rules (partial)  (passes)
def test_cast_utility():
    assert toType('int','2') == 2 ; raises(CastException, toType('int','unavailable'))
    assert toType('bool','1') is True and toType('bool','0') is False
    assert toType('bool',3) is True and toType('bool',0) is False

# T-UTIL-RANGE  verifies TIM-D (HoursRanges)  (passes)
def test_check_range():
    r = HoursRanges([["22:00:00","06:00:00"]])
    assert r.checkRange(2024-07-11 23:00)[0] is True
    inOff, end, _ = r.checkRange(2024-07-11 06:30);  assert not inOff and end.time == 22:00:00
    r = HoursRanges([["10:00:00","11:30:00"],["14:00:00","16:00:00"]])
    # 15:00 → off-peak, end 16:00 ; 23:00 → peak, end 10:00 ; 12:34:56 → peak, end 14:00
    r = HoursRanges(["22h-06h",["06h-10h",0.12],[Time("10:00:00"),Time("12:00:00"),0.2],["12h","16h",0.13],["16h00","20h00"]])
    assert r.ranges == [[6h,10h,.12],[10h,12h,.2],[12h,16h,.13],[16h,20h,0.0],[20h,22h,.15],[22h,6h,0.0]]

# T-NOTIFY-1  verifies SAF-F-007, COR-D (notification grouping)  (passes)
def test_notify_manager():
    n = NotificationManager(FakeNetwork())           # stdout captured
    for _ in range(8*8): n.notify("A test message.")
    n.notify("A test message."); n.loop()
    assert len(output_lines) == 3   # first, "occured 7 more times", "occured 56 more times"
```

## Coverage map (spec element → tests)

| Element | Tests | Coverage |
|---|---|---|
| SCH-F-001/003/005, SAF-F-001/002, STR-F-002 | T-OFFPEAK-1 | good (one long scenario, numbers asserted) |
| SCH-F-002 (timeout/peak plan) | T-OFFPEAK-1 (timeouts present, peak-run effects only indirectly) | weak |
| SAF-F-008, CFG-F-006 | T-MISSING-1, T-FAKEHA-1 | good |
| CFG-F-001/004/005 | T-CONFIG-1 | partial (no secret overlay, no completion by class, no error paths) |
| HoursRanges, Tempo | T-UTIL-RANGE, T-TEMPO-1/2 | good for ranges; Tempo needs Internet |
| SAF-F-007 | T-NOTIFY-1 | good |
| STR-F-004, STR-F-005 | T-NOSELL-1, T-ANNEAL-1 | initial state only |
| STR-F-006, STR-F-007 | T-EMHASS-1, T-FEEDBACK-1 | both fail in the current tree |
| WEB-F-001 | T-DASH-1, T-STREAMLIT-1 | smoke only |

**Not covered by any test**: SCH-F-004 (condition), SCH-F-006/007/008, SAF-F-003 (re-activation), SAF-F-004, SAF-F-005 (constraints — F-012 would be caught), STR-F-003 (switchoff), STR-D-001 common helpers, nosell decisions (F-008), CFG-F-002/003/007/008, INT-F-002 (notifications to HA), INT-F-003 grammar (only partly via fixtures), INT-F-004 (generic, heures creuses, tarif bleu — F-029), IPC protocol and its error paths (F-014), WEB-F-002..006, VPN drivers, CLI, logging, persistence, FeedbackSwitch modeliser.

## Last run (2026-11-19, `.venv/bin/python -m pytest tests -q`, Python 3.13)

`2 failed, 16 passed in ~41 s`.

| Failed test | Cause (finding) |
|---|---|
| `test_emhass_adapter.py::test_apply_emhass_strategy` | Configuration points to an unreachable Home-Assistant ⇒ server is `None` ⇒ `'NoneType' object has no attribute 'loop'` (F-034) |
| `test_feedbackswitch.py::test_feedbackswitch_cycle` | `sqlite3.OperationalError: no such table: record` (F-001) |

Environment notes: tests print a real-looking HA token in their logs (F-017); several tests need Internet or a free port 8000 (F-034). Test helper sets `app.server.allowSleep` while the server reads `_allowSleep` (no effect).
