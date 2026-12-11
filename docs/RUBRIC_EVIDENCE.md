# Rubric and submission checklist: where the evidence is

Each line points at a file or a command a judge can run. Status is as of the last `make verify`;
see [QA_TRANSCRIPT.md](QA_TRANSCRIPT.md) for the recorded run.

## Submission items

| Item | Evidence | Status |
| --- | --- | --- |
| Public repository | `https://github.com/mehu2807-a11y/Neo4j_Hackathon` (GitHub API `visibility: public`) | done |
| GitHub topic `relate` (+ `relate-neo4j-hackathon`) | GitHub API `topics` | **owner must add** (repo page → gear next to About → Topics) |
| README answers "how are you using Relate and why" (template order) | [README.md](../README.md): pitch, Use case, How it uses Relate (Mode, Why, What the graph models), quickstart, Where the data lives | done |
| Persistent Relate store judges can inspect | `stores/madison.rl`, `stores/kingston.rl`; `python scripts/verify_store.py`; `python scripts/explore.py` | done |
| Working code with a running Relate integration | `make verify`; `tests/test_graph_repo.py` (anti-bypass: pipeline runs with the in-memory arc builder disabled) | done |
| 1-2 minute demo video | [DEMO_SCRIPT.md](../DEMO_SCRIPT.md), `scripts/demo_beats.py` | **team must record and upload** |

## Rubric

| Criterion (points) | What a judge can check | Evidence |
| --- | --- | --- |
| Creativity (10) | Fleet size explained through graph relationships: rule → chain `BINDS`, trip → trip `CAN_FOLLOW` traces, scenarios as subgraphs | Connected Context tab; `cypher/chain_rules.cypher`, `cypher/depot_closure_impact.cypher` |
| Relate and connected context (30) | The solver's candidate links come only from Relate; the store says which rule margin built them; invariants re-derived in Cypher alone; scenarios are atomic transactions; every UI query shows its Cypher | `fleetkit/graphrepo.py`; `tests/test_graph_repo.py` (anti-bypass, parity, stale-edge, transaction isolation); `cypher/verify_*.cypher`; `scripts/verify_store.py` |
| Functionality and completeness (25) | GTFS → graph → legal plan → independent check → duty sheets → rule prices → scenarios → coverage, for 4 service days on 2 cities | `results/*/report.md`, `results/*/check.json`; `tests/test_acceptance.py` (T01-T16) |
| Usefulness (20) | A planner sees which rule costs how many vehicles, what a depot closure does, how many residents are far from service | README Findings; Rules, Scenarios, Coverage tabs; [DEMO_SCRIPT.md](../DEMO_SCRIPT.md) |
| Documentation and reproducibility (15) | One-command demo; pinned dependencies; CI; numbers synced from metrics; deterministic plans | `requirements.txt`, `.python-version`, `.github/workflows/ci.yml`, `scripts/sync_docs.py --check`, `tests/test_determinism_rules.py` |

## Skeptical judge questions

| Question | Answer and proof |
| --- | --- |
| Same result if Relate were removed? | No. With `allow_in_memory=False` the pipeline needs the store; `test_parity_and_anti_bypass_pipeline_uses_relate` makes `build_arcs` raise and the run still succeeds from Relate edges. Retrieval refuses edges built under other rules (`test_stale_can_follow_edges_are_refused`). |
| Are relationships part of core decisions? | Yes: `CAN_FOLLOW` is the solver's candidate network and `DEPOT_ACCESS` its pull-out/pull-in costs. Relate does not run the optimization itself (OR-Tools does); it is the source of truth the optimizer reads and the record it writes back. |
| Inspect the graph without reading source? | `python scripts/verify_store.py`, `python scripts/explore.py`, the Connected Context tab, or any Relate client on a copy of the `.rl` file. |
| See why a decision was made? | Decision trace per chain (Connected Context), `fleetkit ask`, `cypher/chain_trace.cypher`, `cypher/trip_successors.cypher`. |
| Relationship semantics correct? | `CAN_FOLLOW` exists only if next departure ≥ arrival + deadhead + R6 + R11 (stored `slack_s` ≥ 0); `DEPOT_ACCESS` carries `pullout_ok`/`pullin_ok`/`feasible_roundtrip` rather than implying feasibility. |
| Benchmarks reproducible? | `make rebuild` regenerates stores and results; plans are deterministic (work counters; tested); `metrics.json` records `code_git_sha`, `dirty`, `config_hash`, `locked_rules_hash`. |
| More than a normal scheduling optimizer? | Rule pricing, scenario subgraphs, graph-only verification, a population coverage screen, and explanations tied to graph entity ids. |
| Understandable in two minutes? | [DEMO_SCRIPT.md](../DEMO_SCRIPT.md). |
| Runs from a clean clone? | [QA_TRANSCRIPT.md](QA_TRANSCRIPT.md). |
| UI features not wired to the backend? | `tests/test_app.py` drives every tab in demo mode; the Connected Context tab queries the live store. |
