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
- **Zero-code Streamlit Web App (`streamlit run app/main.py`):** Upload any GTFS `.zip` (or pick a bundled city feed), pick a service day, edit depot locations on an interactive map/table, tune operating rules with policy sliders, and inspect 8 synchronized tabs (`Result`, `Plan` Gantt, `Duty sheet` CSV export, `Rules` pricing + interactive relaxation, `Scenarios` + depot-closure map, `Coverage and new routes` PyDeck screening map, `Quality` + `score_v1` loss breakdown + Band A scorecard, and `Report`).
- **Deterministic Schedule Optimization:** Reduces Madison Metro Transit's weekday schedule (`1,704` trips) from **`211`** `block_id` vehicles down to **`152` legal vehicles** (**`-59` vehicles saved**, estimated **`$17.7M/yr`** in fleet capital savings under stated assumptions), within **`6.29%`** of our proven lower bound (`143`) and **`9.01%`** deadhead ratio, and reduces Kingston Transit (`1,485` trips) from **`103`** to **`91` vehicles**.
- **Rule Pricing & Resilience Scenarios:** Prices every hard rule (`R2`, `R3`, `R5`, `R7`, `R8`) in vehicles and USD/yr, simulates closing a depot, removing `k` vehicles with rider-weight trip rescue, and transitioning to battery-electric buses (`range_km` + mid-day charge windows).
- **Submodular Route & Coverage Screening:** Cuts the city into 250 m demand cells, clusters uncovered zones with KMeans, builds corridor & feeder candidates, and greedily selects new routes with at least **`63.2%`** of optimal submodular coverage, plus a guarded "Add to plan" re-solve check.

## How We Built It
- **Embedded Graph Store (`relate-db`):** Stores `Feed`, `ServiceDay`, `Stop`, `Route`, `Trip`, `Depot`, `Chain`, `Rule`, `VehicleType`, and `Scenario` nodes alongside `CAN_FOLLOW`, `CAN_SERVE`, `CONTAINS`, `PRODUCES`, and `BINDS` relationships, queried via 6 parameterized Cypher scripts in `cypher/`.
- **Operations Research & Optimization:** NumPy-vectorized geodesic distance & lower-bound arc construction, OR-Tools `SimpleMinCostFlow` & `linear_assignment`, DP shift-splitting, cached Regret-2 insertion, variance-unbalancing `2-opt*` squeeze eviction, Cluster LNS, 1-relocate / loop / swap deadhead polishing, warm-started single-worker OR-Tools CP-SAT Set Partitioning, and a strictly isolated rule verifier (`check.py`).
- **Hyperparameter Tuning & Evaluation Matrix:** Multi-feature flow knobs (`cross_peak_bonus_s`, `same_stop_flow_bonus_s`, `slack_target_s`, `cluster_lns_rounds`, `polish_work_budget`) tuned systematically across Madison (Train) and Kingston (Validation) in `experiments/tune.py`.
- **Frontend:** Streamlit with Plotly Gantt/loss charts, PyDeck token-free spatial maps, cached disk readers keyed by `run_id`, and `st.testing.v1.AppTest` integration tests.

## Challenges We Ran Into
- Real GTFS feeds contain traps: midnight-crossing timestamps (`25:10:00`+), `frequencies.txt` template expansion, and duplicate stop names across bays with separate stop IDs (`transfer_stop_s = 120s`), which initially relaxed our lower bound too aggressively until matched identically to `check.py`.
- Parallel SciPy/HiGHS MIP timeouts broke strict run-to-run `plan_hash` determinism on Kingston, pushing us back to deterministic work-counted local search + single-worker warm-started CP-SAT (`deterministic = true` on all runs).

## Accomplishments That We're Proud Of
- Dropped Madison weekday fleet size across tuning rounds from `163 -> 157 -> 153 -> 152` vehicles (`-59` vs operator baseline, `6.29%` gap vs lower bound `143`, deadhead cut from `15.11% -> 9.01%`) while cutting `spares` simulation latency via NumPy vectorization to `~0.15s`.
- All `16/16` acceptance gates (`T01`–`T16`, including 5,112-trip scaling in `7.4s`), coverage mathematical property tests, and Streamlit UI tests pass deterministically.

## Built With
`python`, `relate-db`, `cypher`, `ortools`, `scipy`, `numpy`, `pandas`, `scikit-learn`, `streamlit`, `plotly`, `pydeck`
