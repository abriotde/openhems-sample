---
id: OHEMS-TIM-D-001
name: Time, hours ranges and contracts
level: L4
document: SDD
status: DRAFT
origin: reverse-engineered
refines: [INT-F-004, STR-F-002]
---

# OHEMS-TIM-D-001 — Time, hours ranges, contracts

## Time of day — OBSERVED

Time-of-day is an integer `HHMMSS` (midnight = 240000). Accepted strings (after trim): `HH:MM:SS`, `HH:MM`, `<H>h` or `<H>` (digits then optional h), `<H>h<M>` / `<H><M>`; otherwise `CastException("Fail convert '<s>' to Time.")`. Display: `HHhMM`. `toDatetime(now)` = next occurrence ≥ now (same instant allowed).

## HoursRanges — OBSERVED

A cyclic partition of the 24 h into ranges `[begin, end, cost]`.
- Input list items: `"b-e"` (cost = defaultCost), `[ "b-e", cost ]`, `[b, e]`, `[b, e, cost]` (b/e as strings or Time); a non-list argument is parsed by `toTypeList`. Other shapes → `ConfigurationException("Invalid range format <x>")`.
- Sorted by begin; holes (and the wrap-around) filled with `outRangeCost` ("peak"); overlap → `ConfigurationException("HoursRanges : ranges are crossing : <begin> < <end>")`; empty list → one range 00h–24h at `outRangeCost`.
- `minCost` = lowest cost = the *off-peak price*; a moment is *off-peak* iff its range cost == minCost.
- `checkRange(now)` → `(inOffpeak, rangeEnd, cost)` of the range whose end is the next at/after `now` (a moment exactly at an end still belongs to the ending range). Optional validity window `[timeStart, timeout]`: outside it, the check is delegated to `timeoutCallBack.getHoursRanges(now, attime)`.
- `isEmpty()` = ≤ 1 range. `getTime2NextRange(now)` = seconds from `now` to the last computed `rangeEnd`.
- Worked example (verbatim from the unit test): `["22h-06h", ["06h-10h",0.12], [Time("10:00:00"),Time("12:00:00"),0.2], ["12h","16h",0.13], ["16h00","20h00"]]` with defaultCost 0.0 and outRangeCost 0.15 yields `[06h–10h 0.12], [10h–12h 0.2], [12h–16h 0.13], [16h–20h 0.0], [20h–22h 0.15], [22h–06h 0.0]`.

## Contracts — OBSERVED

`getContract(dict, conf, updater)`: class lowercased, trailing `contract` removed; `rtetempo`, `rteheurescreuses`, `rtetarifbleu`, `generic`. Missing class → `ConfigurationException("Missing mandatory 'class' atribute for contract.")`. Any other class returns `None` (F-029).
Parameter lookup `get(key, dict, type)`: contract dict, else `default.node.publicpowergrid.contract.<class>.<key>`, `<class>.<key>`, `<key>`; none found → warning `No default value for <keys>. Availables are <…>`.

| Class | Parameters | Behaviour |
|---|---|---|
| generic | `offpeakhoursranges` (alias `hoursRanges`; node keys are case-insensitive), `defaultPrice`, `outRangePrice`, `sellPrice` | off-peak ranges at `defaultPrice`, rest at `outRangePrice`; `getPrice(now, attime)`; constant `sellPrice` |
| rteheurescreuses | `peakprice`, `offpeakprice`, `offpeakhoursranges` | as generic |
| rtetarifbleu | `price` | intended: flat price; **crashes** (F-029) |
| rtetempo | `color`, `nextcolor` (HA entities), `peakprice.<c>`, `offpeakprice.<c>` for c ∈ bleu/blanc/rouge, `offpeakhoursranges` (default 22h–6h) | one HoursRanges per colour; tempo day runs 06:00→06:00: limits set each call; colour for *now*: entity value lowercased (cached per hour), API if entity missing/not a string; colour for tomorrow: `nextcolor` entity else API; past day: API. Unknown colour → `ConfigurationException("getHoursRanges() : RTETempoContract : Color '<c>' is not defined in configuration.The configuration must specified it or the API not get this.")` |

Tempo public API (external, not controlled by the project; required properties only, C-014): `GET https://www.api-couleur-tempo.fr/api/jourTempo/<YYYY-MM-DD|today|tomorrow>`, header `User-Agent: Mozilla/5.0` (mandatory), no redirects, timeout 10 s, up to 3 tries and a 2 s pause only on HTTP 502; JSON field `codeJour` 1/2/3 → bleu/blanc/rouge, anything else → error log and `None`.

Verification: T-UTIL-RANGE (hours ranges), T-TEMPO-1/2 (colours, ranges; need Internet).
