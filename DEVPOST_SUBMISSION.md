# Devpost Submission Package — FleetKit (Relate by Neo4j Hackathon)

> **GitHub Repository:** `https://github.com/mehu2807-a11y/Neo4j_Hackathon`  
> **Required GitHub Topic Tag:** Remember to add **`relate`** under **About -> Topics** on GitHub!

---

## Project Name
**FleetKit**

## Tagline (Short Pitch)
Connecting GTFS bus timetables, driver safety rules, cost pricing, and transit equity inside an embedded Relate graph to cut fleet waste and spot missing routes.

---

## Inspiration
Transit agencies plan schedules, manage union/safety constraints (`4.5h` driving before a `45 min` break, `9h` daily caps, depot returns), price policy trade-offs, stress-test delays, and respond to councillors asking where buses are missing — usually across disconnected spreadsheets and opaque solver scripts. We asked: what if the entire transit context — stops, trips, compatibility arcs, depot reachability, operating rules, duty sheets, what-if scenarios, and unserved-demand corridors — lived in one connected **Relate** graph that anyone (planner, finance officer, councillor) can run in a clean web app?

## What It Does
- **Zero-code Streamlit Web App (`streamlit run app/main.py`):** Upload any GTFS `.zip` (or pick a bundled city feed), pick a service day, edit depot locations on an interactive map/table, tune operating rules with policy sliders, and inspect 9 synchronized tabs (`Result`, `Baseline audit`, `Plan` Gantt, `Duty sheet` CSV export, `Rules` pricing + interactive relaxation, `Scenarios` + depot-closure map, `Coverage and new routes` PyDeck screening map, `Quality` + internal `score_v1` loss breakdown + Band A diagnostic scorecard, and `Report`).
- **Deterministic Schedule Optimization:** Schedules Madison Metro Transit's weekday timetable (`1,704` trips, `211` published `block_id` run groups = `191` chained operator vehicles under `R1–R8`) with **`152` legal vehicles** (**`39` fewer vehicles** vs chained operator blocks; illustrative assumptions shown beside every USD value), within **`6.29%`** of our proven lower bound (`143`) and **`9.01%`** deadhead ratio, and reduces Kingston Transit (`1,485` trips, `178` chained operator vehicles) to **`91` vehicles**.
- **Rule Pricing & Resilience Scenarios:** Prices every hard rule (`R2`, `R3`, `R5`, `R7`, `R8`) in vehicles and USD/yr (illustrative, using configurable assumptions), simulates closing a depot, removing `k` vehicles with rider-weight trip rescue, and transitioning to battery-electric buses (`range_km` + mid-day charge windows).
- **Route & Coverage Screening:** Cuts the city into 250 m demand cells, clusters uncovered zones with KMeans, builds corridor & feeder candidates, and selects screening corridors within vehicle/route budgets (no optimality guarantee claimed for greedy screening), plus a guarded "Add to plan" re-solve check.

## How We Built It
- **Embedded Graph Store (`relate-db`):** Stores `Feed`, `ServiceDay`, `Stop`, `Route`, `Trip`, `Depot`, `Chain`, `Rule`, `VehicleType`, and `Scenario` nodes alongside `CAN_FOLLOW`, `CAN_SERVE`, `CONTAINS`, `PRODUCES`, and `BINDS` relationships, queried via 6 parameterized Cypher scripts in `cypher/`.
- **Operations Research & Optimization:** NumPy-vectorized geodesic distance & lower-bound arc construction, OR-Tools `SimpleMinCostFlow` & `linear_assignment`, DP shift-splitting, cached Regret-2 insertion, variance-unbalancing `2-opt*` squeeze eviction, Cluster LNS, 1-relocate / loop / swap deadhead polishing, warm-started single-worker OR-Tools CP-SAT Set Partitioning, and a strictly isolated rule verifier (`check.py`).
- **Hyperparameter Tuning & Evaluation Matrix:** Multi-feature flow knobs (`cross_peak_bonus_s`, `same_stop_flow_bonus_s`, `slack_target_s`, `cluster_lns_rounds`, `polish_work_budget`) tuned systematically across Madison (Train) and Kingston (Validation) in `experiments/tune.py`.
- **Frontend:** Streamlit with Plotly Gantt/loss charts, PyDeck token-free spatial maps, cached disk readers keyed by `run_id`, and `st.testing.v1.AppTest` integration tests.

## Challenges We Ran Into
- Real GTFS feeds contain traps: midnight-crossing timestamps (`25:10:00`+), `frequencies.txt` template expansion, duplicate stop names across bays with separate stop IDs (`transfer_stop_s = 120s`), and `block_id` run groups that do not represent single-vehicle physical duties.
- Parallel SciPy/HiGHS MIP timeouts broke strict run-to-run `plan_hash` determinism on Kingston, pushing us back to work-bounded local search + single-worker warm-started CP-SAT.

## Accomplishments That We're Proud Of

<!-- BEGIN_SYNC:DEVPOST_METRICS -->
- **Madison Metro Weekday (`2026-12-10`):** `1,704` trips -> **`152` legal vehicles** vs **`191` chained operator vehicles** (`211` raw `block_id` run groups; **`39` fewer**), within **`6.29%`** of lower bound `143` (`9.55%` deadhead, `480,696` stored Relate `CAN_FOLLOW` edges, pruning=`none`).
- **Kingston Transit (`2026-12-10`):** `1,485` trips -> **`91` legal vehicles** vs **`178` chained operator vehicles** (`103` raw run groups; **`87` fewer**), lower bound `85` (`7.06%` gap).
- **Exact Corridor Screening (`madison-2026-12-10`, `proxy` source):** `77.51%` -> `78.17%` (`+4` vehicles across `1` chosen corridor(s), method=`exact_cpsat`).
<!-- END_SYNC:DEVPOST_METRICS -->

- Acceptance gates (`T01`–`T16`), baseline audit, Relate graph parity & anti-bypass tests, exact corridor CP-SAT checks, and Streamlit UI tests pass.

## Built With
`python`, `relate-db`, `cypher`, `ortools`, `scipy`, `numpy`, `pandas`, `scikit-learn`, `streamlit`, `plotly`, `pydeck`
