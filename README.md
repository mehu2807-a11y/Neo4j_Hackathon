# FleetKit — Transit Fleet Scheduling, Rule Pricing & Route Coverage on Relate

**Pitch:** FleetKit connects GTFS transit timetables, depot geometry, driver/vehicle rules, delay simulation, and unserved-demand corridors inside an embedded **Relate** graph to explain fleet size, price rules, and test disruptions.

> **GitHub Topics:** `relate` `relate-neo4j-hackathon` | **Python:** `3.12` (`.python-version`) | **Mode:** Single-file embedded `.rl` (`relate-db==1.6.0`)

---

## 1. Use Case

Public transit schedulers, municipal finance officers, and council analysts struggle with separate spreadsheets and opaque optimizers that cannot explain **why a timetable needs `N` buses**, **what each union/safety rule costs**, **which trips fail when a depot closes**, or **where demand lacks stop access**.

Connecting GTFS entities, spatial-temporal `CAN_FOLLOW` links, depot pullout/pullin feasibility (`DEPOT_ACCESS`), solved vehicle duties (`CONTAINS`), rule bottlenecks (`BINDS`), and what-if `Scenario` subgraphs in one property graph lets every stakeholder trace any vehicle count back to physical stops, rules, and trips.

---

## 2. How FleetKit Uses Relate (`relate-db`)

- **Mode:** Single-file embedded `.rl` stores (`stores/madison.rl` ~84 MB, `stores/kingston.rl` ~72 MB) queried in-process via `relate.connect()`. Zero external server, cloud account, or API key required.
- **Why this mode:** Ships complete transit context inside the repo so judges and planners can open `.rl` stores cleanly from a fresh clone; supports atomic multi-scenario updates (`autocommit=False` / `commit` / `rollback`) and direct PyArrow retrieval (`to_df()`).
- **What the graph models & actual architecture:**

```mermaid
flowchart LR
  GTFS["GTFS zip"] -->|"fleetkit.ingest"| Ingest["Nodes: Trip, Stop, Route, Depot, ServiceDay"]
  Ingest -->|"fleetkit.graph"| Relate["Relate .rl store (CAN_FOLLOW, DEPOT_ACCESS)"]
  Relate -->|"graphrepo.py (chunked Cypher to ArcSet)"| Solver["flow.py and optimize.py"]
  Solver -->|"plan.json"| Checker["check.py (standalone checker)"]
  Checker -->|"Autocommit=False tx"| Scenarios["Relate Chain, BINDS, Scenario"]
  Relate -->|"graphrepo.py"| UI["10-tab Streamlit UI + Connected Context"]
```

```mermaid
erDiagram
  Feed ||--o{ ServiceDay : HAS_DAY
  Trip }o--|| ServiceDay : RUNS_ON
  Trip }o--|| Route : ON_ROUTE
  Trip }o--|| Stop : STARTS_AT
  Trip }o--|| Stop : ENDS_AT
  Depot ||--o{ Trip : DEPOT_ACCESS
  Trip ||--o{ Trip : CAN_FOLLOW
  Chain ||--o{ Trip : CONTAINS
  Scenario ||--o{ Chain : PRODUCES
  Rule ||--o{ Chain : BINDS
```

### Relate Features Used / Not Used

| Relate Feature | Used? | Why / How |
| --- | --- | --- |
| Embedded `.rl` + Cypher 25 | **Yes** | Core timetable, `CAN_FOLLOW`, `DEPOT_ACCESS`, chains, rules, scenarios (`cypher/*.cypher`) |
| PyArrow `Cursor.to_df()` / dict rows | **Yes** | Chunked graph-to-`ArcSet` solver retrieval without in-memory rebuild (`fleetkit/graphrepo.py`) |
| Explicit transactions (`commit`/`rollback`) | **Yes** | Atomic scenario persistence (`persist_solution`); rollback prevents partial state |
| Static classifier (`db.classify()`) | **Yes** | Read-only Cypher safety guard on `fleetkit ask` (`fleetkit/agent.py`) |
| Agent skill / MCP (`relate skill`) | **Optional** | CLI/MCP integration guide documented in [AGENT_DEMO.md](AGENT_DEMO.md) |
| Vector similarity search | **No** | Entities use exact stop IDs, Haversine distances, and integer seconds |
| Bolt / HTTP server / WASM | **No** | Pure local embedded execution + Python OR-Tools backend (zero network ports) |

---

## 3. 60-Second Quickstart (`Python 3.12`)

Works on Windows (`powershell` / `.venv\Scripts\...`) and Linux/macOS (`source .venv/bin/activate`).

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
pip install -e . --no-deps

# 1. Launch 10-tab Streamlit demo (instant precomputed run + live Relate Context Explorer)
streamlit run app/main.py -- --demo

# 2. Verify committed Relate stores and run copy-paste parameterized Cypher ($scenario)
python scripts/verify_store.py
python -c "import relate; db=relate.connect('stores/madison.rl'); print(db.execute(open('cypher/fleet_size.cypher').read(), {'scenario':'fleet_min'}).fetchall()); db.close()"

# 3. Ask the deterministic Cypher agent or run full verification gates
fleetkit ask "Which rule costs the most vehicles?" --store stores/madison.rl --date 2026-12-10
python scripts/verify.py
```

---

## 4. Where Data Lives

- `data/feeds/` — Public GTFS archives (`madison.zip`, `kingston.zip`); see [data/SOURCES.md](data/SOURCES.md).
- `stores/madison.rl` (Weekday `2026-12-10` 100% unpruned arcs; Sat/Sun top-30 archives to stay < 100 MB) and `stores/kingston.rl` (100% unpruned). Rebuild with `make rebuild`; `make verify` runs isolated store copies cleanly.
- `runs/demo-madison-weekday/` — Bundled fast-load UI run artifacts.

---

## 5. Findings (Auto-Synced from `results/*/metrics.json`)

<!-- BEGIN_SYNC:BENCHMARKS -->
| Run | Trips | Vehicles (`V`) | Run groups (`block_id`) | Operator chained (`operator_vehicles`) | Saved vs chained operator | Lower bound (`LB`) | Gap (`%`) | Deadhead (`km` / `%`) | Stored `CAN_FOLLOW` | Diagnostic Band |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| `madison-2026-12-10` | 1,704 | **152** | 211 | **191** | **39** | **143** | **6.29%** | 2,696.0 km (**9.55%**) | 480,696 (`none`) | B |
| `madison-2026-12-12` | 943 | **83** | 79 | **91** | **8** | **77** | **7.79%** | 1,279.0 km (**7.47%**) | 32,677 (`top_30_per_trip_plus_route_stop`) | B |
| `madison-2026-12-13` | 819 | **71** | 62 | **77** | **6** | **65** | **9.23%** | 1,135.3 km (**7.77%**) | 26,638 (`top_30_per_trip_plus_route_stop`) | C |
| `kingston-2026-12-10` | 1,485 | **91** | 103 | **178** | **87** | **85** | **7.06%** | 808.5 km (**4.58%**) | 408,294 (`none`) | B |
<!-- END_SYNC:BENCHMARKS -->

<!-- BEGIN_SYNC:FINDINGS -->
- **Hardest-binding rule (`madison-2026-12-10`):** **`R5`** costs **`10 vehicles`** (~**$3,000,000/yr**, illustrative using configurable assumptions); relaxing all single rules shows R2=5, R5=10. On `kingston-2026-12-10`, R5 costs 3, R3 costs 0, and R2 costs 1 vehicles.
- **Honest operator baseline audit:** Madison weekday lists 211 distinct GTFS `block_id` run groups (max 125 concurrent). Legally chaining those groups under R1–R8 requires **191** vehicles (`operator_vehicles`), versus **152** for FleetKit (**39 vehicles saved**). On Saturday, chaining the 79 raw run groups requires **91** vehicles vs FleetKit's **83**.
- **Depot closure & fleet-cut resilience (`madison-2026-12-10`):** Closing depot `D2` requires **173 vehicles** (+21, deadhead 6205.5 km, legal=True). Cutting 5 vehicles rescues 8 trips and leaves 43 trips dropped (1.014% rider weight).
- **Relate graph parity & exact corridor screening (`madison-2026-12-10`):** Relate retrieves `480,696` `CAN_FOLLOW` edges (`source=relate`, `pruning=none`). Screening (`proxy` demand, 400 m walk): `77.51%` before -> `78.17%` after choosing `1` corridor(s) via exact CP-SAT (`optimal_within_candidate_set=True`).
<!-- END_SYNC:FINDINGS -->

---

## 6. What Changed After Review

| Finding | Resolution Summary |
| --- | --- |
| Inflated block-as-vehicle capital savings | Added [fleetkit/baseline.py](fleetkit/baseline.py) chaining raw `block_id` run groups under `R1–R8` (`operator_vehicles`) + **Baseline audit** tab |
| Unverified knapsack coverage bound | Removed unverified heuristic approximation claim; replaced greedy selector with exact binary CP-SAT `(x_c, y_g)` over candidate corridors |
| Relate bypassed by in-memory `build_arcs` | Refactored `prepare_flow`/`optimize`/`ilp` to consume Relate `CAN_FOLLOW` + `DEPOT_ACCESS`; proven by anti-bypass & parity tests |
| Silent `except Exception: pass` fallbacks | Logged traceable warnings into `metrics.json["warnings"]` and UI Quality tab; enforced `b0.legal` + `check.py --config` lock |
| Unexplained geometry / Kingston `0` rule prices | Documented 10% spherical vs GTFS shape tolerance; re-solved relaxed rules cleanly; labeled `USD` assumptions & `score_v1` diagnostics |

---

## 7. Known Limits & Disclosures

- **Optimization scope:** Metaheuristic schedule optimizer + CP-SAT slice check; never claimed globally optimal across full-day schedules. Wall-clock tuning budgets (Phases 8+) remain future work until deterministic work counters replace remaining time budgets.
- **Data assumptions:** Demand coverage uses **stop-density proxy** (`Proxy` red banner shown) when no census/passenger CSV is supplied. Garage coordinates default to inferred earliest/latest endpoints unless edited in UI. Dollar & CO2 rates (`$300k/veh-yr`, `$35/hr`, `$0.45/km`) are illustrative assumptions.
- **Agent scope:** `fleetkit ask` deterministically routes 6 planner question patterns to read-only Cypher (unrelated questions return `supported: false` cleanly).
- **AI & Tooling disclosure:** Built with AI coding assistance (`Antigravity`) iterating from [docs/MODEL-SPEC.md](docs/MODEL-SPEC.md), validated by deterministic test gates (`pytest`, independent `check.py`, live Cypher verification). Licenses: code under `MIT` ([LICENSE](LICENSE)); GTFS feeds belong to their respective agencies ([data/SOURCES.md](data/SOURCES.md)). Deeper docs: [docs/ALGORITHMS.md](docs/ALGORITHMS.md), [docs/DECISIONS.md](docs/DECISIONS.md), [docs/FIXPLAN.md](docs/FIXPLAN.md).
