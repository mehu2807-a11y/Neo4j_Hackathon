# Builder prompt — FleetKit

Give this prompt to the coding agent. Attach or give it the path to `MODEL-SPEC.md`. The
agent must read that file first, in full, before it writes any code.

---

## Your job

Build FleetKit: a tool that reads one open bus timetable (GTFS), builds a graph in Relate,
and finds the smallest legal fleet of vehicles that can run every trip. Then it writes one
duty sheet per vehicle, proves how close the answer is to the best possible, prices each
operating rule, and answers five what-if scenarios.

The full specification is in `MODEL-SPEC.md`. It is the source of truth. Read all of it.
Follow its sections 6 to 9 (data, graph, rules, algorithms) and its command contract in
section 15. Do not invent a different schema and do not rename commands.

## Ground rules

1. Read `MODEL-SPEC.md` fully, then write `PLAN.md`: the phases you will do, in order, with
   the file each phase touches. Wait for no one. Start after you write the plan.
2. Build phases P1 to P8 in order, as listed in section 18. Do not skip ahead. Do not start
   UI work before P4 passes.
3. Every feature in section 10 gets code and a test. A feature with no test is not done.
4. Every acceptance test in section 14 must exist as a runnable test and must pass before you
   claim the phase is done. Store test output in `results/tests/`.
5. Do not change a `locked: true` parameter in `config.yaml`. Those values are policy.
6. Do not tune parameters. Another agent does that later. Use the defaults in section 16 and
   make every one of them read from `config.yaml`.
7. Write in Python 3.11. Dependencies: `pandas`, `numpy`, `networkx`, `ortools`, `pyyaml`,
   `pytest`, `scipy`. Add nothing else without a note in `DECISIONS.md`.
8. Keep all times as integer seconds. Never use minute rounding anywhere.
9. Determinism: the plan hash must be identical on two runs with the same config and seed.
   Sort every collection before you iterate on it.
10. No network calls at run time. Download the feed once, store it in `data/feeds/`, and log
    the URL, the version date and the licence in `data/SOURCES.md`.
11. Commit the `.rl` store file. Do not build a loader that needs a live server download.
12. If you must depart from the spec, write why in `DECISIONS.md` with the date and the
    alternative you rejected.

## Phase detail

### P1 — Ingest and store

- Read the GTFS zip with pandas.
- Expand `frequencies.txt` into single trips. Assert the expanded count and print it.
- Select the service date from `calendar.txt` and `calendar_dates.txt`, both.
- Convert every time to integer seconds. Handle times over 24:00, as in section 6.3.
- Write the nodes and relationships of section 7 into the store. Make it idempotent: a
  second run must not duplicate data.
- Write `fleetkit ingest` as specified in section 15.
- Tests: T01, T09, T10.

### P2 — Geometry and deadheads

- Compute trip km from `shapes.txt`, or from stop coordinates with haversine if shapes are
  missing. Compare the two on 50 trips and print the difference.
- Implement the deadhead model of section 9.2. Speed and time factor come from config.
- Print a table of 20 hand-checkable pairs: two stops, distance, time, and whether the
  connection is possible. This table goes in the report as evidence.

### P3 — Compatibility arcs and flow

- Build `CAN_FOLLOW` edges with the test in section 9.3. Print:
  number of trips, number of pairs examined, number of arcs kept, build seconds.
- Implement min-cost flow as a bipartite assignment, section 9.4.
- Implement a second solver for the cross-check (T05).
- Build chains from the flow, in time order.
- Write `fleetkit solve` and `fleetkit graph`.
- Output `plan.json`: chains, trip order, deadhead legs, km, times.

### P4 — Rules and repair

- Implement `check.py` as a standalone checker. It must not import the solver code. It reads
  `plan.json` and `plan` only, and it reports every violation with the rule ID.
- Implement the repair pass of section 9.5, with the three policies.
- Record every split with the rule ID that caused it. This is the explanation data.
- Write `fleetkit check`. Exit code 2 on any violation.
- Tests: T02, T03, T11, T12.

### P5 — Bound and exact check

- Implement the lower bound of section 9.7 as an independent interval sweep. Test it against
  a brute-force count on a 200-trip subset.
- Implement the ILP slice of section 9.6 in OR-Tools, with a trip cap and a time limit.
- Report `gap_pct` and `ilp_gap_pct` in the metrics.
- Tests: T04, T06.

### P6 — Scenarios and rule pricing

- Implement the five scenarios of section 9.9.
- Implement rule pricing: relax one locked rule at a time and record the fleet difference.
  Store `(:Rule)-[:BINDS {cost_vehicles}]`. Convert to USD with `cost.vehicle_year_usd`.
- Write `fleetkit scenario`. Each scenario writes a `(:Scenario)` node.

### P7 — Robustness

- Implement the delay simulation of section 9.8 with a fixed seed.
- Report `spares_p95` and `broken_chain_pct`.
- Test that two runs give identical numbers.

### P8 — Report, export and docs

- `fleetkit report` writes `report.md` with every metric of section 12.2, the rule price
  table, the 20-pair deadhead table, and the limit statement.
- CSV export of duty sheets. It must open in a spreadsheet without fixes.
- Write `README.md` in the order given in section 21. Answer both event questions: how you
  use Relate, and why. State the store mode.
- Write `experiments/run.py` and `experiments/score.py` as in section 15 and 12.6.
- Write `metrics.json` in exactly the schema of section 17. Do not rename keys.

## The definition of done

The build is done when all of these are true:

1. `fleetkit experiment --feeds <one> --dates <three> --config config.yaml --out exp1`
   finishes and writes `exp1/metrics.json`.
2. `legal: true` in every metrics file, and `uncovered_trips: 0`.
3. `fleetkit check` returns exit 0 on every plan.
4. All tests T01 to T16 pass, and their output is in `results/tests/`.
5. A clean clone of the repo, with the committed `.rl` store, reproduces the same
   `plan_hash` and the same `gap_pct`.
6. `report.md` contains no empty field.
7. `README.md` answers the two event questions and states the store mode.

## What you must not do

- Do not add pages, sign-in, a database, a backend, an admin panel or analytics.
- Do not touch the objective weights in section 12.6.
- Do not tune `model.*` or `sim.*` values. Defaults only.
- Do not claim "optimal". Say "within X of the lower bound under the stated rules".
- Do not add a feature that is not in section 10 without writing it in `DECISIONS.md` first.
- Do not benchmark on the test feed. Train and validation feeds only, until the final report.

## Report back

Give a short report with these lines only:

1. Phases done, with the test IDs that passed.
2. The real numbers from the feed: trips, expanded trips, chains, `block_id` blocks, LB, gap.
3. Which features are incomplete, and why.
4. Which acceptance tests fail, and why.
5. The one thing that most threatens the demo.

Keep the report short. Numbers, not prose.
