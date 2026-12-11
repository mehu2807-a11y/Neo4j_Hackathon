<div align="center">

# FleetKit

### Bus fleet planning on a connected graph: how many buses a timetable really needs, and *why*

[![FleetKit CI](https://github.com/mehu2807-a11y/Neo4j_Hackathon/actions/workflows/ci.yml/badge.svg)](https://github.com/mehu2807-a11y/Neo4j_Hackathon/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.12%20%7C%203.13-blue)
![Relate](https://img.shields.io/badge/graph-Relate%20(embedded%20.rl)-008cc1)
![OR-Tools](https://img.shields.io/badge/solver-OR--Tools-orange)
![License](https://img.shields.io/badge/license-MIT-green)

Built for the **Relate by Neo4j Hackathon: Context, Connected**

</div>

---

## Overview

Every transit agency has to answer the same questions: *how many buses does this timetable need, which driver rule is driving that number up, and what happens if a garage closes?* Today the answer usually comes from a spreadsheet or a black-box solver that produces a number and nothing else.

**FleetKit treats the timetable as a graph.** It loads a public GTFS timetable into an embedded **Relate** store and works out every legal "this bus can do that trip next" connection. It builds a small, rule-compliant fleet plan *from those graph relationships*, then writes the plan, the binding rules and every what-if scenario back into the graph. A planner can then ask the graph directly: *why does trip A follow trip B? Which rule costs us the most buses? What does closing depot D2 touch?*

It runs on two real cities: **Madison Metro (Wisconsin, USA)** for three service days and **Kingston Transit (Ontario, Canada)**.

### Highlights

- **Graph-native planning.** The optimizer gets its candidate connections only from Cypher queries over the Relate store. A test makes the in-memory alternative fail, and the pipeline still runs.
- **Twelve real-world operating rules.** Driving limits, breaks, a 13-hour duty spread, recovery time, depot returns, vehicle range and an optional meal window. An independent checker that shares no solver code verifies every plan.
- **Rule pricing.** Each rule is relaxed and the plan re-solved, so you see exactly how many buses each rule costs.
- **What-if scenarios as subgraphs.** Close a depot, cut the fleet, switch to electric buses or add a corridor. Each scenario is written atomically as its own `Scenario` subgraph, so plans compare side by side.
- **Explainable answers.** Decision traces, neighbourhood graphs and a `fleetkit ask` command answer questions with the exact read-only Cypher they ran.
- **Honest quality reporting.** Every plan is reported against a proven lower bound and checked with exact CP-SAT solves on slices of the day. FleetKit never calls a plan "optimal".
- **Population coverage.** 2020 US Census blocks measure how many residents live within walking distance of service, and new corridors are chosen exactly from a candidate set.
- **Deterministic and reproducible.** The same inputs give the same plan on any machine. Search is bounded by work counters, not the clock.

---

## How it uses Relate

| | |
| --- | --- |
| **Mode** | Single-file embedded store (`.rl`), opened in-process with `relate.connect("stores/madison.rl")`. No server, port, account or key. |
| **Why this mode** | The whole connected context ships inside the repository: anyone can clone it, open the graph and query it in seconds. A store file can be copied for safe what-if experiments, and explicit transactions keep each scenario atomic. |
| **What the graph is used for** | It is the **source of truth** for which trip can follow which (`CAN_FOLLOW`) and which depot can serve which trip (`DEPOT_ACCESS`). It is also the **record** of every plan, the rules that bind it, and every scenario. |
| **Persistent store to inspect** | [`stores/madison.rl`](stores/madison.rl) (3 service days) and [`stores/kingston.rl`](stores/kingston.rl) (1 service day), committed to the repo. |

### The graph model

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

| Relationship | Meaning | Key properties |
| --- | --- | --- |
| `(:Trip)-[:CAN_FOLLOW]->(:Trip)` | A bus that finishes trip A can deadhead to the start of trip B and still meet every rule | `deadhead_s`, `deadhead_km`, `slack_s`, `same_route`, `same_stop` |
| `(:Depot)-[:DEPOT_ACCESS]->(:Trip)` | A depot can pull a bus out to this trip or pull it in afterwards | `pullout_s`, `pullin_s`, `pullout_ok`, `pullin_ok`, `feasible_roundtrip` |
| `(:Chain)-[:CONTAINS]->(:Trip)` | One bus's day in a plan, in order | `seq` |
| `(:Rule)-[:BINDS]->(:Chain)` | The rule that stops this bus's day from absorbing more work | rule id, slack |
| `(:Scenario)-[:PRODUCES]->(:Chain)` | Which plan (base or what-if) a bus day belongs to | scenario name |
| `Trip → Route / Stop / ServiceDay` | Timetable context: route, start/end stop, operating day | times, coordinates |

Each `ServiceDay` also records the rule margin its `CAN_FOLLOW` links were built with. If the rules change, the solver refuses to use stale links instead of silently recomputing them.

### Architecture

```mermaid
flowchart LR
  GTFS["GTFS timetable<br/>(zip)"] --> Ingest["Ingest<br/>fleetkit.ingest"]
  Ingest --> Store[("Relate .rl store<br/>Trip · Stop · Route · Depot · ServiceDay")]
  Store -->|"build legal links<br/>CAN_FOLLOW · DEPOT_ACCESS"| Store
  Store -->|"Cypher: cypher/can_follow_arcs.cypher<br/>cypher/depot_access_arcs.cypher"| Opt["Optimizer<br/>min-cost flow · local search · CP-SAT<br/>(OR-Tools)"]
  Opt --> Check["Independent checker<br/>R1-R12, no solver imports"]
  Check -->|"one transaction per scenario"| Write[("Write back<br/>Chain · BINDS · Scenario · PRODUCES")]
  Write --> UI["Streamlit app · fleetkit ask · Cypher explorer"]
```

1. **Ingest.** The GTFS feed is parsed: trips, stops, routes, calendars, frequency-based service and depots. It is persisted as nodes and relationships.
2. **Connect.** For every pair of trips, FleetKit decides whether one bus can legally do both. It stores a `CAN_FOLLOW` link with the deadhead time and slack, and `DEPOT_ACCESS` links for pull-out and pull-in.
3. **Plan.** The optimizer streams those links out of Relate with Cypher (columnar `to_df()` into NumPy). It finds a minimum path cover by min-cost flow, then repairs and improves it under all twelve rules.
4. **Verify.** An independent checker re-validates the plan from scratch, and a lower bound plus exact CP-SAT slice checks measure how good it is.
5. **Write back and explain.** Chains, binding rules and scenarios are committed to the graph, where the app and `fleetkit ask` query them.

### Relate features used

| Feature | Used | Where |
| --- | :---: | --- |
| Embedded single-file store + Cypher | ✅ | All reads and writes; 26 named queries in [`cypher/`](cypher) |
| Query parameters (`$date`, `$scenario`, `$trip_id`, …) | ✅ | Every query in `cypher/` |
| Explicit transactions (`commit` / `rollback`) | ✅ | A scenario's chains, rule links and `Scenario` node commit together |
| Columnar results (`Cursor.to_df()`) | ✅ | Candidate links stream straight into NumPy ([`fleetkit/graphrepo.py`](fleetkit/graphrepo.py)) |
| Statement classifier (`Connection.classify`) | ✅ | Read-only guard for user-supplied Cypher ([`fleetkit/agent.py`](fleetkit/agent.py)) |
| Vector search, Bolt/HTTP server, WASM | – | Not needed: matching uses exact ids, times and distances, and the app is local Python |

---

## Results

All numbers below are generated from `results/*/metrics.json` by [`scripts/sync_docs.py`](scripts/sync_docs.py), and CI fails if they drift.

<!-- BEGIN_SYNC:BENCHMARKS -->
| City and service day | Trips | Buses needed (FleetKit) | Proven lower bound | Gap to bound | Operator's published runs, chained under the same rules | Buses saved | Deadhead share | `CAN_FOLLOW` links read from Relate | Passes independent checker |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| Madison, Weekday 2026-12-10 | 1,704 | **204** | 153 | 33.3% | 245 | 41 | 13.3% | 477,622 | yes |
| Madison, Saturday 2026-12-12 | 943 | **108** | 77 | 40.3% | 119 | 11 | 10.1% | 32,490 | yes |
| Madison, Sunday 2026-12-13 | 819 | **100** | 69 | 44.9% | 112 | 12 | 10.5% | 26,519 | yes |
| Kingston, Weekday 2026-12-10 | 1,485 | **134** | 88 | 52.3% | 192 | 58 | 8.7% | 405,550 | yes |
<!-- END_SYNC:BENCHMARKS -->

**Key findings**

<!-- BEGIN_SYNC:FINDINGS -->
- **Which rule binds hardest (Madison weekday):** `R10` costs **45 vehicles** ($13,500,000/yr (illustrative: 300,000 USD per vehicle-year, editable in the app)). The duty-spread rule R10 alone costs 45 and recovery R11 costs at least 8 (R11 is priced on the stored R6+R11 arcs, so its price is a floor). Duties use 88.1% of the 13 h spread and 75.1% of the 9 h driving cap on average.
- **Baseline audit:** the feed publishes 211 `block_id` run groups (at most 125 running at once). Those groups are not vehicles. Chaining them with the same rules and repair path FleetKit uses needs **245** vehicles; FleetKit needs **204** (41 fewer). Saturday: 119 vs 108.
- **Depot closure:** closing `D2` needs 220 vehicles (+16), +4348.0 km deadhead per day, legal=True.
- **Fleet cut:** removing 5 vehicles drops 14 trips after rider-weighted rescue of 11 (0.208% of proxy rider weight).
- **Coverage (population, not proxy):** 67.6% of service-area residents (2020 Census blocks) live within 400 m of a stop served that day; the stop-density proxy would say 77.5%. The best corridor set (1 corridor, +5 vehicles, exact CP-SAT over 27 candidates) lifts it to 68.8%, 1124.2 residents per added vehicle.
- **Graph is the candidate source:** the solver read 477,622 `CAN_FOLLOW` edges from Relate (store holds 477,622, pruning `none`), 3,408 `DEPOT_ACCESS` edges, query time 12.3109 s.
<!-- END_SYNC:FINDINGS -->

### What each rule costs

Each rule is relaxed one at a time and the day re-solved:

<!-- BEGIN_SYNC:RULES -->
| Rule relaxed (Madison weekday) | Buses without the rule | Buses the rule costs | Illustrative yearly cost |
| --- | ---: | ---: | --- |
| R10 | 159 | **45** | $13,500,000 |
| R11 | 196 | **8** | $2,400,000 |
| R2 | 196 | **8** | $2,400,000 |
| R3 | 201 | **3** | $900,000 |
| R5 | 204 | **0** | $0 |
| R7 | 204 | **0** | $0 |
| R8 | 204 | **0** | $0 |

Kingston weekday, same method: R2=2, R3=0, R5=0, R7=0, R8=0, R10=40, R11=12 buses. Costs assume $300,000 per bus-year (`config.yaml`, editable in the app).
<!-- END_SYNC:RULES -->

### How close to optimal?

FleetKit reports every plan against a **proven lower bound** rather than claiming optimality, and it cross-checks the heuristic with exact CP-SAT solves on slices of the day:

<!-- BEGIN_SYNC:EXACT -->
| Slice of the Madison weekday | Trips | Share of day | Warm-started with the plan | CP-SAT status | FleetKit buses | Proven bound | Gap | Seconds |
| --- | ---: | ---: | :---: | --- | ---: | ---: | ---: | ---: |
| `dense_largest_routes` | 199 | 11.7% | yes | FEASIBLE | 17 | 12 | 41.67% | 82.304 |
| `random_10pct_seed42` | 170 | 10.0% | no | UNKNOWN | 32 | 20 | 60.0% | 79.463 |
| `worst_deadhead_routes` | 150 | 8.8% | no | UNKNOWN | 42 | 35 | 20.0% | 75.233 |

Exact CP-SAT checks cover 3 slices (519 trip-slots, up to 11.7% of the day each); the whole-day statement rests on the lower bound: the plan uses 204 vehicles, at most 33.33% above LB 153 under R1-R12. No slice proves the whole plan, and FleetKit never calls the plan optimal.
<!-- END_SYNC:EXACT -->

---

## Getting started

### Requirements

- Python 3.12 (3.13 also tested), on Windows, macOS or Linux
- No database server, account or API key: the Relate store is a file in this repo

### Install

```bash
git clone https://github.com/mehu2807-a11y/Neo4j_Hackathon.git
cd Neo4j_Hackathon
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
pip install -e . --no-deps
```

### Run the app

```bash
streamlit run app/main.py -- --demo
```

The app opens at `http://localhost:8501` on the precomputed Madison weekday plan.

| Tab | What you see |
| --- | --- |
| **Result** | Fleet size, lower bound, gap, deadhead and a map of the plan |
| **Baseline audit** | The operator's published runs chained under the same rules, next to FleetKit's plan |
| **Connected Context** | Live node and relationship counts from the store, graph-only verification, an interactive neighbourhood graph for any chain, trip, depot, route, stop, rule or scenario, decision traces, and a Cypher Q&A box |
| **Plan / Duty sheet** | Every bus's day, trip by trip, with breaks and deadheads |
| **Rules** | What each rule costs in buses and (illustrative) dollars |
| **Scenarios** | Depot closure, fleet cut, electric buses, compared side by side |
| **Coverage and new routes** | Residents within walking distance, and the best new corridors |
| **Quality / Report** | Lower bound, exact slice checks, robustness to delays, and a printable report |

You can also upload any GTFS zip from the sidebar and plan a new service day.

### Inspect the graph

```bash
python scripts/verify_store.py             # open both stores, count nodes/relationships, re-check every link with Cypher alone
python scripts/explore.py                  # run the documented queries in cypher/ with readable output
```

Or query it directly from Python:

```python
import relate

db = relate.connect("stores/madison.rl")
print(db.execute(open("cypher/fleet_size.cypher").read(), {"scenario": "fleet_min"}).fetchall())
print(db.execute(
    "MATCH (:Trip {service_date: $d})-[r:CAN_FOLLOW]->() RETURN count(r) AS links",
    {"d": "2026-12-10"},
).fetchall())
db.close()
```

### Ask the graph

```bash
fleetkit ask "Which rule costs the most vehicles?" --store stores/madison.rl --date 2026-12-10
fleetkit ask "What happens if Depot D2 closes?" --store stores/madison.rl --date 2026-12-10
fleetkit ask "Why does the weekday plan need this many vehicles?" --store stores/madison.rl --date 2026-12-10
```

Each answer prints the Cypher it ran. Arbitrary queries go through a read-only guard. See [AGENT_DEMO.md](AGENT_DEMO.md) for the full question set and for using the store from an AI agent.

### Rebuild everything from the timetables

```bash
make rebuild        # re-ingest the GTFS feeds, rebuild both stores, re-solve all runs, refresh the docs
make verify         # acceptance gates, all tests, graph invariants and a fresh solve (in a temp dir)
```

On Windows without `make`, run the commands listed in the [`Makefile`](Makefile) directly. The individual pipeline steps are also available: `fleetkit ingest | graph | solve | check | bound | robust | scenario | report | experiment`.

---

## Operating rules

| Rule | Requirement |
| --- | --- |
| R1 | Every trip is served by exactly one bus |
| R2 | Each bus day starts and ends at a depot |
| R3 | At most 4.5 h of driving before a break |
| R4 | Breaks are at least 45 minutes |
| R5 | At most 9 h of driving per day |
| R6 | Next departure ≥ arrival + deadhead + 5 min |
| R7 | At most 400 km per bus per day |
| R8 | A bus returns to its own depot |
| R9 | No moving buses between depots |
| R10 | Duty spread (pull-out to pull-in) at most 13 h |
| R11 | 5 min recovery at the terminus after each trip |
| R12 | Optional meal-break window |

Full definitions, parameters and the reasoning behind them are in [`docs/MODEL-SPEC.md`](docs/MODEL-SPEC.md). All limits are configurable in [`config.yaml`](config.yaml).

---

## Project structure

```
fleetkit/               core library
  ingest.py               GTFS parsing (calendars, frequencies, depots)
  graph.py                writes nodes, CAN_FOLLOW and DEPOT_ACCESS to Relate
  graphrepo.py            reads candidate links from Relate with Cypher
  flow.py, optimize.py    min-cost flow + rule-aware local search
  repair.py               enforces R1-R12 while building bus days
  check.py                independent legality checker (no solver imports)
  bound.py, ilp.py        lower bounds and exact CP-SAT slice checks
  scenario.py             rule pricing and what-if scenarios
  coverage.py, routes.py  population coverage and corridor selection
  agent.py                `fleetkit ask`: question → read-only Cypher
  pipeline.py, cli.py     end-to-end runs and the command-line interface
cypher/                 26 named, parameterised Cypher queries
app/                    Streamlit application (one module per tab)
stores/                 persistent Relate stores (madison.rl, kingston.rl)
data/                   GTFS feeds, census population, sources and licences
results/                plan, checks, bounds, metrics and reports per run
runs/                   the run the app opens in demo mode
tests/                  unit, graph, acceptance, app and determinism tests
scripts/                store verification, explorer, doc sync, verify runner
experiments/            parameter tuning harness
docs/                   model specification, algorithms, design decisions
```

---

## Testing and reproducibility

- **CI** runs on every push: it verifies both committed stores, runs the documented Cypher, checks the docs against the results, and runs the unit, graph, agent, coverage, baseline, UI and determinism tests.
- **Graph-only verification.** `scripts/verify_store.py` re-derives each `CAN_FOLLOW` link from trip times using Cypher alone, with no solver code.
- **Anti-bypass and parity tests** prove the optimizer reads its candidates from Relate and gets the same result as a direct in-memory build.
- **Determinism tests** run with a simulated 3× slower clock and two different hash seeds, and both give identical plans.
- **Provenance.** Every `metrics.json` records the code commit, config hash and rules hash it was produced with.

---

## Limitations and roadmap

- **No mid-day driver relief yet.** Each bus day is a single driver's duty, so the 13-hour spread rule limits the whole vehicle day. Adding relief points (separating bus blocks from driver shifts) is the next step and would lower the fleet substantially.
- **Gap to the lower bound** is 33–52% depending on the day. Part of this is the bound itself; a column-generation bound would tighten it.
- **Deadheads** use straight-line distance × 1.2 at 24 km/h rather than a road network.
- **Kingston coverage** uses a stop-density proxy, clearly labelled in the app, until population data is added.
- **Electric-bus scenario** uses the repair heuristic rather than the full optimizer, so its fleet is conservative.
- **Dollar figures are illustrative** and editable in the app and in `config.yaml`.

---

## Data and licences

- **Code:** MIT, see [LICENSE](LICENSE).
- **Timetables:** City of Madison Metro Transit and City of Kingston open GTFS feeds.
- **Population:** US Census Bureau 2020 decennial census blocks (public domain).
- Sources, download dates and licence terms: [`data/SOURCES.md`](data/SOURCES.md).

## Further reading

- [`docs/MODEL-SPEC.md`](docs/MODEL-SPEC.md): the full model specification
- [`docs/ALGORITHMS.md`](docs/ALGORITHMS.md): how the optimizer, bounds and checks work
- [`docs/DECISIONS.md`](docs/DECISIONS.md): design decisions and trade-offs
- [`AGENT_DEMO.md`](AGENT_DEMO.md): asking the graph questions, from the CLI or an AI agent

Built with Python, Relate, OR-Tools, NumPy/SciPy, Streamlit, Plotly and PyDeck. AI coding assistants were used during development; all results come from the code in this repository and are verified by its tests.
