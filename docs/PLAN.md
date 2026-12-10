# FleetKit Build Plan

Source of truth: [docs/MODEL-SPEC.md](MODEL-SPEC.md) v1.0 and [docs/PROMPT-build.md](PROMPT-build.md).
Target stack: Python 3.12 (`>=3.11`), Relate (`relate-db`) single-file `.rl` store, OR-Tools, NetworkX, SciPy, Pandas, NumPy, PyYAML, Pytest.

| Phase | Work | Files Touched | Exit Condition |
| --- | --- | --- | --- |
| P1 | GTFS zip ingest, `frequencies.txt` expansion, `calendar`/`calendar_dates` selection, integer seconds (`>=24:00`), Relate `.rl` store persistence & idempotency, `fleetkit ingest` | `fleetkit/__init__.py`, `fleetkit/config.py`, `fleetkit/ingest.py`, `fleetkit/graph.py`, `fleetkit/cli.py`, `tests/test_p1_ingest.py` | T01, T09, T10 pass |
| P2 | Trip km from `shapes.txt` (with unit detection + haversine fallback) vs stop coordinates (50-trip diff), deadhead model, 20-pair hand-checkable evidence table | `fleetkit/ingest.py`, `fleetkit/model.py`, `tests/test_p2_geometry.py` | Geometry <=5%, 20-pair table printed |
| P3 | `CAN_FOLLOW` arc construction & persistence in Relate, `fleetkit graph`, bipartite min-cost flow (`networkx` fast path + `scipy.optimize.linear_sum_assignment` cross-check), chain extraction, `fleetkit solve` | `fleetkit/model.py`, `fleetkit/graph.py`, `fleetkit/flow.py`, `fleetkit/cli.py`, `tests/test_p3_flow.py` | M1 produced, F06 & T05 pass |
| P4 | Standalone checker (`check.py`, zero solver imports), repair engine (`split_first_break`, `split_longest`, `lp_guided`) with rule-ID split explanations, `fleetkit check` (exit 2 on violation) | `fleetkit/check.py`, `fleetkit/repair.py`, `fleetkit/cli.py`, `tests/test_p4_rules.py` | T02, T03, T11, T12 pass |
| P5 | Independent interval-sweep lower bound (`bound.py`, 200-trip brute-force test), exact OR-Tools ILP/CP-SAT slice with hard side rules (`ilp.py`), `fleetkit bound` | `fleetkit/bound.py`, `fleetkit/ilp.py`, `fleetkit/cli.py`, `tests/test_p5_bound_ilp.py` | T04, T06 pass |
| P6 | Five scenarios (`fleet_min`, `rule_price`, `cut_k`, `depot_closed`, `electric`), rule pricing stored as `(:Rule)-[:BINDS]->(:Chain)`, `(:Scenario)` nodes, `fleetkit scenario` | `fleetkit/scenario.py`, `fleetkit/graph.py`, `fleetkit/cli.py`, `tests/test_p6_scenarios.py` | T14 pass, USD price table |
| P7 | Fixed-seed lognormal delay robustness simulation (`spares_p95`, `broken_chain_pct`), `fleetkit robust` | `fleetkit/robust.py`, `fleetkit/cli.py`, `tests/test_p7_robust.py` | M12 reported, T07 pass |
| P8 | Metrics schema (`metrics.py`), Markdown report + spreadsheet CSV export (`report.py`), 6 Cypher files (`cypher/*.cypher`), `experiments/run.py`, `experiments/score.py`, `fleetkit report`, `fleetkit experiment`, `README.md`, committed `.rl` stores, full `T01`..`T16` suite | `fleetkit/metrics.py`, `fleetkit/report.py`, `fleetkit/cli.py`, `cypher/*.cypher`, `experiments/run.py`, `experiments/score.py`, `tests/test_acceptance.py`, `README.md`, `stores/*.rl`, `results/` | T01..T16 pass in `results/tests/`, `exp1/metrics.json` & `report.md` valid |
