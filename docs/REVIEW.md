# Review findings F1-F11: what changed and how to check it

`critic-grade-fleetkit.md` is not in the repository, so the findings are numbered in the order the
hardening prompt states its problems (same mapping as [FIXPLAN.md](FIXPLAN.md)).

"Old" numbers are historical and cite the commit they come from (read them with
`git show <commit>:results/<run>/metrics.json`). "Now" numbers are filled from `results/*/metrics.json`
by `scripts/sync_docs.py` (the block below), so they cannot drift.

## Current numbers (synced)

<!-- BEGIN_SYNC:REVIEW_NOW -->
- Fleets now: madison-2026-12-10=204 (LB 153, gap 33.33%, band Fail), madison-2026-12-12=108 (LB 77, gap 40.26%, band Fail), madison-2026-12-13=100 (LB 69, gap 44.93%, band Fail), kingston-2026-12-10=134 (LB 88, gap 52.27%, band Fail).
- Baseline: 211 published groups -> 245 chained operator vehicles; saved 41.
- Graph: arcs_store=477622, arcs_solver=477622, pruning=none, source=relate.
- Coverage: demand_source=population, covered_share_population=0.6756, stop_access_share=0.7751.
- Exact slices: 3 (dense_largest_routes gap 41.67%, random_10pct_seed42 gap 60.0%, worst_deadhead_routes gap 20.0%).
- Determinism: deterministic=True, basis: work counters + CP-SAT deterministic time (no wall-clock exits); re-solve plan_hash match; model_version=2.
- Warnings recorded in metrics: 0.
<!-- END_SYNC:REVIEW_NOW -->

## Findings

| ID | Finding | Old (commit) | Now | Command that proves it | Files | Status |
| --- | --- | --- | --- | --- | --- | --- |
| F1 | Repo must carry GitHub topics `relate` and `relate-neo4j-hackathon` | topics `[]` (GitHub API, 2026-12-11) although the README claimed them | **still `[]` until the owner adds them**: `gh` is not installed here and installing it was not permitted | `curl -s https://api.github.com/repos/mehu2807-a11y/Neo4j_Hackathon` → `topics` | GitHub repo settings | **OPEN: blocking manual action** (repo page → gear next to About → Topics) |
| F2 | `block_id` groups counted as vehicles ("-59 vehicles", "$17.7M") | 211 groups shown as the operator fleet (`31dd22b`); chained figure 191 vs 152 (`14f2332`) | groups chained under the same R1-R12 rules; see block above | `pytest tests/test_baseline.py`; app tab "Baseline audit" | `fleetkit/baseline.py`, `app/views/baseline.py` | CLOSED |
| F3 | False 1-1/e (0.632) coverage guarantee | in metrics/report/UI (`31dd22b`) | removed everywhere; corridor choice is exact CP-SAT within candidates | `python scripts/verify.py` (stale-claim guard); `pytest tests/test_coverage.py` | `fleetkit/coverage.py` | CLOSED |
| F4 | Silent `except Exception: pass`; plans could widen their own limits | silent handlers in bound, coverage, ilp, metrics, pipeline, routes (`31dd22b`) | logged into `metrics.json["warnings"]` and the Quality tab; `check.py --config` refuses changed or missing rule params (now R1-R12) | `pytest tests/test_hardening_t1.py` | `fleetkit/check.py` and others | CLOSED |
| F5 | Mislabelled `capacity_utilisation_pct`; geometry tolerance; Saturday and Kingston explanations | `capacity_utilisation_pct` (`31dd22b`) | `driving_cap_use_pct` plus new `spread_utilisation_pct`; geometry check reported against a stated 10% tolerance in each report; Saturday and Kingston rule prices are recomputed under R1-R12 and printed per rule (0 is printed as 0 with a reason) | `grep -rn capacity_utilisation_pct fleetkit` (no hits); `results/*/report.md` | `fleetkit/metrics.py`, `fleetkit/report.py` | CLOSED |
| F6 | Optimizer rebuilt candidate links in Python; stored arcs pruned (about 69k stored vs 480k used) | 69k vs 480k (`31dd22b`); 480,696 = 480,696 (`14f2332`) | solver reads `CAN_FOLLOW`/`DEPOT_ACCESS` from Relate; store records the rule margin and stale edges are refused | `pytest tests/test_graph_repo.py` (anti-bypass, parity, stale-edge, transactions) | `fleetkit/graphrepo.py`, `cypher/` | CLOSED |
| F7 | No way to explore the graph or see why a decision was made | none (`31dd22b`) | Connected Context tab: live counts, neighborhoods, Cypher shown for every view, decision traces | `pytest tests/test_app.py`; `python scripts/explore.py` | `app/views/context.py` | CLOSED |
| F8 | Greedy corridor selection ignored overlap | greedy (`31dd22b`) | exact CP-SAT (`x_c`, `y_cell`), checked against brute force on 8 candidates | `pytest tests/test_coverage.py` | `fleetkit/coverage.py` | CLOSED |
| F9 | No agent / question layer | none (`31dd22b`) | `fleetkit ask`: deterministic router to read-only Cypher, `classify()` guard | `pytest tests/test_agent.py` | `fleetkit/agent.py`, `AGENT_DEMO.md` | CLOSED (6 question types only) |
| F10 | Docs out of sync, no CI, no doc sync | hand-typed numbers (`31dd22b`) | README/Devpost/REVIEW numbers filled by `sync_docs.py`; `make verify` fails on drift; CI workflow | `python scripts/sync_docs.py --check` | `scripts/sync_docs.py`, `.github/workflows/ci.yml` | CLOSED |
| F11a | Wall-clock exits made plans machine-dependent | `perf_counter` deadlines in 4 search loops and CP-SAT `max_time_in_seconds` (`14f2332`) | integer work counters; CP-SAT deterministic time only | `pytest tests/test_determinism_rules.py -k determinism` | `fleetkit/optimize.py`, `fleetkit/ilp.py` | CLOSED |
| F11b | Only the 9 h driving cap was modelled | R1-R9 (`14f2332`): fleet 152 / 83 / 71 / 91 | R10 spread, R11 recovery, R12 meal window, in solver and checker; fleets in block above | `pytest tests/test_determinism_rules.py -k rules` | `fleetkit/repair.py`, `fleetkit/optimize.py`, `fleetkit/check.py` | CLOSED (R12 not in the ILP slice model) |
| F11c | One dense, hinted ILP slice reported as "0.0% gap" | 199 trips, hinted, 0.0% (`14f2332`) | three slices, two unhinted, gap to proven bound; whole-day claim rests on the lower bound | `results/madison-2026-12-10/report.md` | `fleetkit/ilp.py` | PARTLY OPEN: no whole-day column-generation bound |
| F11d | "Coverage" was a stop-density proxy | proxy 77.51% (`14f2332`) | Madison: 2020 Census block population; proxy only as `stop_access_share` | `results/madison-2026-12-10/metrics.json` → `coverage` | `data/demand/`, `data/SOURCES.md` | PARTLY OPEN: Kingston still proxy; no third test feed |

## Not done (known limits, not claimed)

- Kingston population data, a third untouched test city, a whole-day column-generation or Lagrangian bound.
- Driver relief: the fleet count is a driver-duty count; see README "Known limits".
- Demo video and Devpost upload are manual steps for the team.
