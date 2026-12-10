# FleetKit Hardening Plan (`docs/FIXPLAN.md`)

- **Frozen `pre-hardening` commit:** `31dd22b5ab48092572090e1c99d17260e8901213` (pushed tag `pre-hardening`)
- **Working branch:** `hardening`
- **Backup artifacts:** `results/pre-hardening/` and `stores/pre-hardening/` (gitignored, preserved on disk)

## Findings Mapping (`F1..F11`, mapped in prompt Problem order; `critic-grade-fleetkit.md` absent)

| ID | Finding Summary | Phase | Primary Files | Verifying Test / Script |
| --- | --- | --- | --- | --- |
| **F1** | Missing GitHub `relate` / `relate-neo4j-hackathon` topics & visibility verification | Phase 1 | GitHub metadata, Final report | `gh` check or manual action instruction |
| **F2** | `block_id` (`211`) treated as operator vehicles (`-59`, `$17.7M`); need true block chaining | Phase 1 | `fleetkit/baseline.py`, `fleetkit/metrics.py`, `app/views/baseline.py`, `app/views/result.py` | `tests/test_baseline.py` |
| **F3** | False knapsack `0.632` / `63.2%` greedy guarantee claim | Phase 2 | `fleetkit/coverage.py`, `fleetkit/metrics.py`, `app/views/coverage.py`, `tests/test_coverage.py` | `grep` check in `verify.py` + `tests/test_coverage.py` |
| **F4** | Silent `except Exception: pass` fallbacks, missing `check.py --config` lock validation, unasserted `b0.legal` | Phase 2 | `fleetkit/{bound,coverage,ilp,metrics,pipeline,routes,check,optimize}.py` | `tests/test_hardening_t1.py` |
| **F5** | `capacity_utilisation_pct` measures drive only; geometry `5.739%` flag; Sat `84 vs 79` & Kingston `rule_price=0` | Phase 2 | `fleetkit/{metrics,ingest,report,scenario}.py`, `app/views/quality.py` | `tests/test_hardening_t1.py`, `results/exp1` |
| **F6** | Candidate network rebuilt in Python instead of Relate `CAN_FOLLOW` / `DEPOT_ACCESS`; pruned store (`69k` vs `480k`) | Phase 3 | `fleetkit/graphrepo.py`, `fleetkit/graph.py`, `fleetkit/flow.py`, `fleetkit/pipeline.py`, `cypher/*.cypher` | `tests/test_graph_engine.py` (parity + anti-bypass + transactions + invariants) |
| **F7** | Connected Context Explorer tab, query transparency, trace explanations, & scenario hero flow missing | Phase 4 | `app/main.py`, `app/views/{context,result,scenarios,baseline}.py` | `tests/test_app.py` |
| **F8** | Greedy corridor selection inaccurate under cell overlap; add exact CP-SAT binary corridor solver | Phase 5 | `fleetkit/coverage.py` | `tests/test_coverage.py` (brute-force 8-corridor exact check) |
| **F9** | No natural-language deterministic Cypher Q&A / optional read-only MCP agent layer | Phase 6 | `fleetkit/agent.py`, `fleetkit/cli.py`, `app/views/context.py`, `AGENT_DEMO.md` | `tests/test_agent.py` |
| **F10** | Docs bloated/unsynced; root cluttered (`MODEL-SPEC.md` etc.); missing CI, `.python-version`, `sync_docs.py` | Phase 7 | `README.md`, `docs/*`, `.github/workflows/ci.yml`, `scripts/{verify,explore,verify_store,sync_docs}.py` | `scripts/sync_docs.py --check`, CI workflow |
| **F11** | Wall-clock exits hurt determinism; missing R10-R12; single hinted ILP slice; proxy vs real population demand | Phases 8-10 | `fleetkit/{optimize,check,repair,bound,ilp,coverage,metrics}.py`, `data/demand/` | `tests/test_determinism_rules.py`, multi-slice ILP table |
