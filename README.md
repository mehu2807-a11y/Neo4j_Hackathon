# FleetKit: why does this timetable need N buses, and which rule is to blame?

**One-line pitch:** FleetKit loads a city's bus timetable into an embedded **Relate** graph, builds every legal "this trip can follow that trip" link, finds a small legal fleet from those links, and lets a planner ask the graph *why* each bus, rule and depot matters.

> Topics: `relate`, `relate-neo4j-hackathon` · Python 3.12 (3.13 also tested) · Relate mode: single-file embedded `.rl` (`relate-db==1.6.0`) · MIT licence

## Hackathon checklist: where each item is

| Requirement | Where it is in this repo |
| --- | --- |
| Project description: the use case, and what connects to what | [Use case](#use-case) and [How it uses Relate](#how-it-uses-relate) (graph model and architecture diagrams) |
| Public GitHub repo with a README on how to set up and use it | this README: [60-second quickstart](#60-second-quickstart) |
| GitHub topic `relate` (plus `relate-neo4j-hackathon`) | set on the repo's About panel |
| Persistent Relate store judges can inspect | single files [`stores/madison.rl`](stores/madison.rl) and [`stores/kingston.rl`](stores/kingston.rl); inspect with `python scripts/verify_store.py` or `python scripts/explore.py` |
| Working code with Relate actually running | `fleetkit/` (pipeline reads its candidate links from Relate via `cypher/`), `app/` (Streamlit), `tests/` (CI runs on every push) |
| Demo video, 1-2 minutes | linked on the Devpost submission |

## Use case

**Problem.** A transit scheduler must cover every trip in the timetable with as few buses as possible while drivers' safety and union rules hold (driving limits, breaks, duty spread, recovery time, depot returns). Spreadsheets and black-box optimizers give a number but not the reason, so nobody can say what a rule costs or what breaks when a depot closes.

**Who benefits.** Transit schedulers (a legal fleet plus duty sheets), finance staff (what each rule costs in vehicles), and councils (where residents are far from service).

**Relationships that matter.** Trip → Trip `CAN_FOLLOW` (a bus can deadhead and still make the next departure), Depot → Trip `DEPOT_ACCESS` (pull-out/pull-in time and feasibility), Chain → Trip `CONTAINS` (a vehicle's day), Rule → Chain `BINDS` (which rule holds a duty back), Scenario → Chain `PRODUCES` (what-if plans side by side).

## How it uses Relate

**Mode:** single file (`.rl`), embedded in the Python process (`relate.connect("stores/madison.rl")`). No server, account, port or key.

**Why this mode:** judges and planners get the whole connected context in one file that ships with the repo, opens from a fresh clone, and can be copied and changed safely; explicit transactions keep each what-if scenario atomic.

**What the graph models** (labels and types read from the committed store):

```mermaid
erDiagram
  Feed ||--o{ ServiceDay : HAS_DAY
  Trip }o--|| ServiceDay : RUNS_ON
  Trip }o--|| Route : ON_ROUTE
  Trip }o--|| Stop : STARTS_AT
  Trip }o--|| Stop : ENDS_AT
  Trip ||--o{ Trip : CAN_FOLLOW
  Depot ||--o{ Trip : DEPOT_ACCESS
  Chain ||--o{ Trip : CONTAINS
  Scenario ||--o{ Chain : PRODUCES
  Rule ||--o{ Chain : BINDS
```

**Architecture as implemented:**

```mermaid
flowchart LR
  GTFS["GTFS zip"] --> Ingest["fleetkit.ingest"]
  Ingest --> Store["Relate .rl store<br/>Trip, Stop, Route, Depot, ServiceDay"]
  Store -->|"fleetkit.graph writes CAN_FOLLOW, DEPOT_ACCESS"| Store
  Store -->|"cypher/can_follow_arcs.cypher<br/>cypher/depot_access_arcs.cypher"| Opt["flow.py + optimize.py<br/>(OR-Tools, NumPy)"]
  Opt --> Check["check.py<br/>independent R1-R12 checker"]
  Check -->|"one transaction per scenario"| Store2["Chain, Rule-BINDS, Scenario-PRODUCES"]
  Store2 --> UI["Streamlit app, fleetkit ask,<br/>scripts/explore.py"]
```

The optimizer gets its candidate links **only** from Relate: `tests/test_graph_repo.py` makes the in-memory arc builder raise and the pipeline still succeeds, and a parity test compares the graph path with the old in-memory path. If the stored edges were built under different rules, retrieval refuses to run (`Stale CAN_FOLLOW edges`) instead of silently rebuilding them in Python.

### Relate features used and not used

| Feature | Used? | Where / why |
| --- | --- | --- |
| Embedded single-file `.rl` + Cypher | Yes | all reads and writes; 25+ named queries in `cypher/` |
| Parameters (`$date`, `$scenario`, `$trip_id` …) | Yes | every query in `cypher/` |
| Explicit transactions (`autocommit=False`, `commit`, `rollback`) | Yes | `persist_solution`: a scenario's chains, rule edges and `Scenario` node commit together |
| Columnar results (`Cursor.to_df()`) | Yes | candidate arcs stream straight into NumPy (`fleetkit/graphrepo.py`) |
| Statement classifier (`Connection.classify`) | Yes | read-only guard for `fleetkit ask --cypher` (`fleetkit/agent.py`) |
| Agent skill / MCP | Optional, documented | [AGENT_DEMO.md](AGENT_DEMO.md); FleetKit itself needs no LLM |
| Vector search | No | stops and trips are matched by exact ids, times and distances; nothing here is a similarity question |
| Bolt / HTTP server | No | single-file mode needs no server; nothing to expose |
| WASM | No | the app is Python (Streamlit); no browser-side store needed |

## 60-second quickstart

Python 3.12 (`.python-version`; 3.13.2 also tested on Windows 11). Linux/macOS: `source .venv/bin/activate`; Windows: `.venv\Scripts\activate`.

```bash
git clone https://github.com/mehu2807-a11y/Neo4j_Hackathon.git && cd Neo4j_Hackathon
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt && pip install -e . --no-deps   # --no-deps: requirements.txt already pins every dependency

python scripts/verify_store.py            # open both .rl stores, count labels/types, run graph invariants (seconds)
python scripts/explore.py                 # run the documented cypher/ queries with readable output
fleetkit ask "Which rule costs the most vehicles?" --store stores/madison.rl --date 2026-12-10
streamlit run app/main.py -- --demo       # app opens on the precomputed Madison weekday run
```

One Cypher query you can paste (`$scenario` is the plan name; `fleet_min` is the main plan):

```python
import relate
db = relate.connect("stores/madison.rl")
print(db.execute(open("cypher/fleet_size.cypher").read(), {"scenario": "fleet_min"}).fetchall())
print(db.execute("MATCH (:Trip {service_date: $d})-[r:CAN_FOLLOW]->() RETURN count(r) AS arcs", {"d": "2026-12-10"}).fetchall())
db.close()
```

The second query returns the same arc count as the "read by solver" column below. Tests: `make test`; the full gate suite with a fresh solve: `make verify` (it writes only to a temp directory and fails if docs drift from `results/*/metrics.json`).

## Where the data lives

- `stores/madison.rl`, `stores/kingston.rl`: the persistent Relate stores (timetable, `CAN_FOLLOW`, `DEPOT_ACCESS`, chains, rules, scenarios). Built by `make rebuild` from the GTFS zips; each file stays under GitHub's 100 MB limit (Madison weekend dates keep the top 30 links per trip; the weekday and Kingston keep all of them, see the table).
- `data/feeds/`: GTFS zips (Madison Metro, Kingston Transit); `data/demand/`: 2020 Census block population for Madison. Provenance and licences: [data/SOURCES.md](data/SOURCES.md).
- `results/<feed>-<date>/`: plan, independent check, lower bound, metrics, report and duty-sheet CSV for each run. `runs/demo-madison-weekday/`: the copy the app opens in demo mode.

## Findings (regenerated by `make sync-docs` from `results/*/metrics.json`)

Rules R1-R12 (R10 13 h duty spread, R11 5 min recovery, R12 optional meal window) are defined in [docs/MODEL-SPEC.md](docs/MODEL-SPEC.md). A "vehicle" here is one bus with one driver duty: the model has no mid-day driver relief, so R10 limits the whole vehicle day.

<!-- BEGIN_SYNC:BENCHMARKS -->
| Run | Trips | FleetKit vehicles | Lower bound | Gap to bound | Band (internal) | Published `block_id` groups | Operator groups chained under R1-R12 | Saved vs chained groups | Deadhead share | `CAN_FOLLOW` read by solver from Relate / all legal links | Legal (independent checker) |
| --- | ---: | ---: | ---: | ---: | :---: | ---: | ---: | ---: | ---: | ---: | :---: |
| `madison-2026-12-10` | 1,704 | **204** | 153 | 33.33% | Fail | 211 | 245 | 41 | 13.30% | 477,622 / 477,622 (`none`) | yes |
| `madison-2026-12-12` | 943 | **108** | 77 | 40.26% | Fail | 79 | 119 | 11 | 10.07% | 32,490 / 142,596 (`top_30_per_trip_plus_route_stop`) | yes |
| `madison-2026-12-13` | 819 | **100** | 69 | 44.93% | Fail | 62 | 112 | 12 | 10.53% | 26,519 / 106,742 (`top_30_per_trip_plus_route_stop`) | yes |
| `kingston-2026-12-10` | 1,485 | **134** | 88 | 52.27% | Fail | 103 | 192 | 58 | 8.69% | 405,550 / 405,550 (`none`) | yes |
<!-- END_SYNC:BENCHMARKS -->

<!-- BEGIN_SYNC:FINDINGS -->
- **Which rule binds hardest (Madison weekday):** `R10` costs **45 vehicles** ($13,500,000/yr (illustrative: 300,000 USD per vehicle-year, editable in the app)). The duty-spread rule R10 alone costs 45 and recovery R11 costs at least 8 (R11 is priced on the stored R6+R11 arcs, so its price is a floor). Duties use 88.1% of the 13 h spread and 75.1% of the 9 h driving cap on average.
- **Baseline audit:** the feed publishes 211 `block_id` run groups (at most 125 running at once). Those groups are not vehicles. Chaining them with the same rules and repair path FleetKit uses needs **245** vehicles; FleetKit needs **204** (41 fewer). Saturday: 119 vs 108.
- **Depot closure:** closing `D2` needs 220 vehicles (+16), +4348.0 km deadhead per day, legal=True.
- **Fleet cut:** removing 5 vehicles drops 14 trips after rider-weighted rescue of 11 (0.208% of proxy rider weight).
- **Coverage (population, not proxy):** 67.6% of service-area residents (2020 Census blocks) live within 400 m of a stop served that day; the stop-density proxy would say 77.5%. The best corridor set (1 corridor, +5 vehicles, exact CP-SAT over 27 candidates) lifts it to 68.8%, 1124.2 residents per added vehicle.
- **Graph is the candidate source:** the solver read 477,622 `CAN_FOLLOW` edges from Relate (store holds 477,622, pruning `none`), 3,408 `DEPOT_ACCESS` edges, query time 12.3109 s.
<!-- END_SYNC:FINDINGS -->

**What each rule costs** (vehicles saved if that one rule alone were dropped; prices are illustrative):

<!-- BEGIN_SYNC:RULES -->
| Rule relaxed (one at a time, Madison weekday) | Vehicles without the rule | Vehicles the rule costs | Illustrative cost |
| --- | ---: | ---: | --- |
| R10 | 159 | **45** | $13,500,000/yr (illustrative: 300,000 USD per vehicle-year, editable in the app) |
| R11 | 196 | **8** | $2,400,000/yr (illustrative: 300,000 USD per vehicle-year, editable in the app) |
| R2 | 196 | **8** | $2,400,000/yr (illustrative: 300,000 USD per vehicle-year, editable in the app) |
| R3 | 201 | **3** | $900,000/yr (illustrative: 300,000 USD per vehicle-year, editable in the app) |
| R5 | 204 | **0** | $0/yr (illustrative: 300,000 USD per vehicle-year, editable in the app) |
| R7 | 204 | **0** | $0/yr (illustrative: 300,000 USD per vehicle-year, editable in the app) |
| R8 | 204 | **0** | $0/yr (illustrative: 300,000 USD per vehicle-year, editable in the app) |

Kingston weekday, same method: R2=2, R3=0, R5=0, R7=0, R8=0, R10=40, R11=12 vehicles.
<!-- END_SYNC:RULES -->

**How exact is it?** The plan is not claimed optimal. It is reported as "within X% of a valid lower bound under R1-R12". Exact CP-SAT checks run on three slices:

<!-- BEGIN_SYNC:EXACT -->
| Slice (Madison weekday) | Trips | Share of day | Hinted with plan | CP-SAT status | Heuristic | Proven bound (CP-SAT, or the valid cut if UNKNOWN) | Gap to bound | Seconds |
| --- | ---: | ---: | :---: | --- | ---: | ---: | ---: | ---: |
| `dense_largest_routes` | 199 | 11.7% | yes | FEASIBLE | 17 | 12 | 41.67% | 82.304 |
| `random_10pct_seed42` | 170 | 10.0% | no | UNKNOWN | 32 | 20 | 60.0% | 79.463 |
| `worst_deadhead_routes` | 150 | 8.8% | no | UNKNOWN | 42 | 35 | 20.0% | 75.233 |

Exact CP-SAT checks cover 3 slices (519 trip-slots, up to 11.7% of the day each); the whole-day statement rests on the lower bound: the plan uses 204 vehicles, at most 33.33% above LB 153 under R1-R12. No slice proves the whole plan, and FleetKit never calls the plan optimal.
<!-- END_SYNC:EXACT -->

## What changed after review

| Review finding | Now | Proof |
| --- | --- | --- |
| `block_id` groups were counted as vehicles ("-59") | groups are chained under the same rules (`operator_vehicles`); Baseline audit tab | `fleetkit/baseline.py`, `tests/test_baseline.py` |
| optimizer rebuilt arcs in Python | arcs come from Relate; stale edges refused; anti-bypass + parity tests | `fleetkit/graphrepo.py`, `tests/test_graph_repo.py` |
| only the 9 h cap modelled | R10 spread, R11 recovery, R12 meal window, also in the independent checker | `tests/test_determinism_rules.py` |
| wall-clock exits made plans machine-dependent | integer work counters + CP-SAT deterministic time; 3x-slow-clock and two-hash-seed tests | `tests/test_determinism_rules.py` |
| one hinted "0.0% ILP gap" | three slices, two unhinted, gap to CP-SAT's proven bound | table above |
| "coverage" was a stop-density proxy | 2020 Census block population for Madison; proxy kept only as `stop_access_share` | `data/SOURCES.md` |
| false 1-1/e greedy guarantee, silent `except: pass` | removed; fallbacks logged into `metrics.json["warnings"]` | `tests/test_hardening_t1.py` |
| `make verify` overwrote committed stores | experiment writes to temp dirs | `scripts/verify.py` |


## Known limits

- **Not optimal, and the gap is wide on weekdays.** R10 is the binding rule and the search is a heuristic; the lower bound ignores driving and spread together, so the true optimum is somewhere between the bound and the plan.
- **No driver relief.** Real operators swap drivers mid-route, so one bus can run longer than 13 h. FleetKit's vehicle count is therefore a *driver-duty* count and is not directly comparable with an operator's published bus count.
- **Operator baseline is our construction.** `operator_vehicles` chains the published `block_id` groups under FleetKit's rules; it is not the agency's real fleet.
- **R12 is not in the exact slice model** (it is off by default). **R11 rule price is a floor**: relaxing it reuses the stricter stored arcs.
- **Electric scenario** uses the repair path (`repair_all`), not the full optimizer, so its fleet is pessimistic.
- **Kingston coverage uses the stop-density proxy** (red banner; reported as `stop_access_share`). Demand for the fleet-cut "rider weight" is also a proxy, never measured ridership.
- **Deadheads use straight-line distance × 1.2 at 24 km/h**, not a road network. Madison weekend stores keep only the top 30 links per trip.
- **Only two feeds.** A third untouched test feed (MODEL-SPEC 12.1) was not added. Bands A/B/C and `score_v1` are internal diagnostics, not external validation.
- **Dollar figures are illustrative** (`config.yaml` → `cost`, editable in the app).

## Tools, AI assistance, provenance

Built with AI coding assistants (Antigravity for the first build; Claude Code for this hardening pass), checked by the tests and the independent checker above. Code: MIT ([LICENSE](LICENSE)). GTFS data belongs to City of Madison Metro Transit and City of Kingston (open licences); population data is US Census (public domain), see [data/SOURCES.md](data/SOURCES.md). Deeper docs: [docs/ALGORITHMS.md](docs/ALGORITHMS.md), [docs/MODEL-SPEC.md](docs/MODEL-SPEC.md), [docs/DECISIONS.md](docs/DECISIONS.md), [AGENT_DEMO.md](AGENT_DEMO.md).
