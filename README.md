# FleetKit — Transit Fleet Scheduling, Rule Pricing & Route Coverage on Relate

**Built for the Relate by Neo4j Hackathon ("Context, Connected")** — GitHub topic: `relate`

FleetKit connects open GTFS bus timetables, physical depot geometry, hard driver/vehicle safety constraints, Monte Carlo delay robustness, and unserved-demand geography inside an embedded **Relate (`relate-db`)** graph database. From a single GTFS `.zip`, FleetKit computes a provably legal, lower-bound-benchmarked bus fleet and turn-by-turn duty sheets, prices every operating rule in vehicles and USD/year (illustrative, using configurable assumptions), simulates what-if disruptions (fleet cuts, depot closure, battery-electric buses), screens missing bus corridors heuristically (without claiming global optimality), and exposes every result in an interactive **9-tab Streamlit web application**.

---

## 1. Key Capabilities

1. **Exact GTFS Ingest & Embedded Relate Graph Store ([ingest.py](fleetkit/ingest.py), [graph.py](fleetkit/graph.py)):**
   - Parses GTFS stops, routes, calendars, `calendar_dates.txt` exceptions, frequency templates (`frequencies.txt`), shapes, and `block_id` baselines with midnight-crossing time handling (`25:10:00`+).
   - Persists the full scheduling network idempotently inside embedded `.rl` stores ([stores/madison.rl](stores/madison.rl), [stores/kingston.rl](stores/kingston.rl)).
2. **Deterministic Multi-Stage Optimizer ([optimize.py](fleetkit/optimize.py), [flow.py](fleetkit/flow.py), [repair.py](fleetkit/repair.py), [ilp.py](fleetkit/ilp.py)):**
   - Combines minimum-cost bipartite flow (`network_simplex` & exact cross-checked `assignment`), break-aware/cross-peak/same-stop/delay-slack regularized flow seeds, dynamic-programming shift splitting, cached Regret-2 insertion, variance-unbalancing `2-opt*` squeeze eviction, localized Cluster LNS, 1-relocate / 2-trip loop / `2-opt*` / 1-for-1 swap deadhead polishing, and warm-started single-worker OR-Tools CP-SAT Set Partitioning.
   - Independently verified for 0 violations across rules `R1`–`R9` by the standalone checker [check.py](fleetkit/check.py) (which never imports any solver module).
3. **Mathematical Lower Bounds & Exact Sub-Slices ([bound.py](fleetkit/bound.py), [ilp.py](fleetkit/ilp.py)):**
   - Computes `LB = max(concurrency + depot_entry, ceil(min_R5_R6_R3_transfer_drive_s / max_day), uncapped_path_cover)` using vectorized all-pairs arc construction and OR-Tools `SimpleMinCostFlow`, plus exact OR-Tools CP-SAT multi-route slice checks (`0.0%` ILP slice gap).
4. **Delay Simulation & What-If Scenarios ([robust.py](fleetkit/robust.py), [scenario.py](fleetkit/scenario.py)):**
   - Vectorized Monte Carlo lognormal delay simulation (`seed=42`) estimating `spares_p95`.
   - Rule pricing (`R2`, `R3`, `R5`, `R7`, `R8`), `-k` vehicle fleet cuts with rider-weight trip rescue, single-depot closure with chain-growth mapping, and electric fleet battery range + opportunity charging analysis.
5. **Density-Greedy Coverage & Route Screening ([coverage.py](fleetkit/coverage.py), [routes.py](fleetkit/routes.py)):**
   - Cuts city bounding boxes into 250 m demand grid cells (CSV upload, GHSL, or stop-density proxy), clusters uncovered demand with KMeans, generates corridor & feeder alignments, and applies budgeted density-greedy selection + 1-swap local search (heuristic screening tool; exact CP-SAT follows in Phase 5), with guarded "Add to plan" verification.
6. **Planner-Friendly 9-Tab Streamlit UI ([app/main.py](app/main.py), [app/views/](app/views/)):**
   - **Result** (6 headline KPIs, plain-English summary, saved-run side-by-side comparison, JSON/CSV downloads), **Baseline audit** (published `block_id` run groups vs legal chained `operator_vehicles` vs FleetKit vs bound), **Plan** (cached Plotly Gantt timeline with slice filters), **Duty sheet** (per-vehicle shift compliance checks, Prev/Next navigation, CSV export), **Rules** (policy sliders + live rule-relaxation deltas), **Scenarios** (table + PyDeck depot-closure map), **Coverage and new routes** (PyDeck interactive map + walk circles + honesty notice + guarded Add to plan), **Quality** (legality checklist, Band A internal diagnostic scorecard, `score_v1` loss breakdown chart, evaluation matrix), and **Report** (Markdown + download).

---

## 2. How Relate (`relate-db`) Is Used

FleetKit models transit scheduling as connected context inside embedded **Relate** (`relate-db`) graph stores:

- **Nodes:** `(:Feed)`, `(:ServiceDay)`, `(:Stop)`, `(:Route)`, `(:Trip)`, `(:Depot)`, `(:Chain)`, `(:Rule)`, `(:VehicleType)`, and `(:Scenario)`.
- **Relationships:**
  - Timetable context: `(:Feed)-[:HAS_DAY]->(:ServiceDay)`, `(:Trip)-[:STARTS_AT]->(:Stop)`, `(:Trip)-[:ENDS_AT]->(:Stop)`, `(:Trip)-[:ON_ROUTE]->(:Route)`, `(:Trip)-[:RUNS_ON]->(:ServiceDay)`.
  - Spatial-temporal compatibility: `(:Trip)-[:CAN_FOLLOW {deadhead_s, deadhead_km, same_route, same_stop}]->(:Trip)` and `(:Depot)-[:CAN_SERVE {deadhead_s, deadhead_km}]->(:Trip)`.
  - Plans, pricing & scenarios: `(:Chain)-[:CONTAINS {seq, deadhead_s, deadhead_km}]->(:Trip)`, `(:Scenario)-[:PRODUCES]->(:Chain)`, and **explainable rule bottlenecks** `(:Rule)-[:BINDS {cost_vehicles, cost_usd}]->(:Chain)`.
- **Cypher Queries ([cypher/](cypher/)):**
  - [cypher/fleet_size.cypher](cypher/fleet_size.cypher), [cypher/duty_sheet.cypher](cypher/duty_sheet.cypher), [cypher/binding_rule.cypher](cypher/binding_rule.cypher), [cypher/worst_deadheads.cypher](cypher/worst_deadheads.cypher), [cypher/longest_chains.cypher](cypher/longest_chains.cypher), [cypher/coverage.cypher](cypher/coverage.cypher).

Open and query directly in Python on a fresh clone (including the parameterized `$scenario` query):

```python
import relate
from pathlib import Path

db = relate.connect("stores/madison.rl")
print([r.to_dict() for r in db.execute(Path("cypher/binding_rule.cypher").read_text())])
print(db.execute(Path("cypher/fleet_size.cypher").read_text(), {"scenario": "fleet_min"}).fetchall())
db.close()
```

---

## 3. Verified Benchmark Results (`config.yaml` tuned via `experiments/tune.py`)

Evaluated across Madison Train (`2026-12-10`, `2026-12-12`, `2026-12-13`) and Kingston Validation (`2026-12-10`):

Note: Raw GTFS `block_id` values denote published timetable run groups (some overlapping or violating breaks/9h/depot caps), NOT physical buses. `operator_vehicles` chains those published `block_id` groups legally under `R1–R8` via the same rules and repair path (`fleetkit/baseline.py`).

| Run | Trips | Vehicles (`V`) | Run groups (`block_id`) | Operator baseline (`operator_vehicles`) | Saved vs chained operator | Bound (`LB`) | Gap (`%`) | Deadhead (`km` / `%`) | Diagnostic `score_v1` (`J`) | Internal Band |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| `madison-2026-12-10` | 1,704 | **152** | 211 | **191** | **39** | **143** | **6.29%** | 2,542.8 km (**9.01%**) | **3.524** | **B** |
| `madison-2026-12-12` | 943 | **84** | 79 | **91** | **7** | **77** | **9.09%** | 1,362.9 km (**7.96%**) | **4.623** | C |
| `madison-2026-12-13` | 819 | **70** | 62 | **77** | **7** | **65** | **7.69%** | 1,033.5 km (**7.07%**) | **4.013** | **B** |
| `kingston-2026-12-10` | 1,485 | **91** | 103 | **178** | **87** | **85** | **7.06%** | 781.1 km (**4.43%**) | **3.442** | **B** |

- **All runs pass `100%` trip coverage, `0` hard-rule violations (`legal = true`), and exact double-run `plan_hash` determinism on the same machine (`deterministic = true`).**
- **Geometry self-check:** `shape_dist_traveled` vs spherical polyline haversine agrees within **10% tolerance** across sampled trips (Madison max `5.739%`, mean `2.279%`; variance reflects GTFS distance rounding and WGS84 ellipsoid vs spherical Earth).
- **Coverage Screening (`madison-2026-12-10`, proxy demand, 400 m walk):** `77.51%` covered before -> `78.06%` covered after adding `1` corridor (`3` vehicles, `14,691.3` gain/vehicle).

### Hyperparameter Tuning Summary ([results/tuning/evaluation_matrix.md](results/tuning/evaluation_matrix.md))

Tuning §16.2 `model.*` knobs via [experiments/tune.py](experiments/tune.py) selected `low_deadhead_tight` (`weighted_J = 3.839`, `train_J = 4.053`, `val_J = 3.442`; `score_v1` and Band A/B/C are internal solver diagnostics, never external agency validation).

---

## 4. Assumptions & Limitations

- GTFS feeds do not specify garage locations; proxy depots (`D1`, `D2`) are inferred from earliest/latest active endpoints unless customized in the UI.
- Financial figures (`$300,000/veh-yr`, `$35/driver-hr`, `$0.45/km` fuel), CO2 factor (`1.15 kg/km`), and lognormal delay delays (`mu = 4.5, sigma = 0.6`) are stated screening assumptions, not AVL-calibrated data.
- Route suggestions are high-level demand-screening corridors (using stop density as a proxy when no demand CSV is uploaded); real service deployment requires planner review of curbside stops, lay-bys, and turnarounds.

---

## 5. Quickstart (Reproduce Everything Locally)

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate  |  Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
pip install -e . --no-deps
```

### Launch the Streamlit Web App (Instant Demo Mode or Custom GTFS)

```bash
streamlit run app/main.py -- --demo
```

### Run Full CLI Experiments, Tuning & Acceptance Tests

```bash
# Train & validation experiments
fleetkit experiment --feeds madison --dates 2026-12-10,2026-12-12,2026-12-13 --config config.yaml --out results/exp1
fleetkit experiment --feeds kingston --dates 2026-12-10 --config config.yaml --out results/exp_val

# Coverage screening CLI
fleetkit coverage --store stores/madison.rl --date 2026-12-10 --demand none --config config.yaml --out runs/cov_demo

# Hyperparameter tuning & full evaluation matrix
python experiments/tune.py --config config.yaml --out results/tuning

# Full acceptance (T01-T16), coverage, and Streamlit AppTest suite
pytest -v
```
