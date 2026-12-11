# DECISIONS

Design decisions and documented adjustments against [docs/MODEL-SPEC.md](MODEL-SPEC.md) and [docs/PROMPT-build.md](PROMPT-build.md).
Date: 2026-12-10.

**D-01 Python 3.12 and `relate-db` dependency**
- Spec requests Python 3.11 and lists `pandas`, `numpy`, `networkx`, `ortools`, `pyyaml`, `pytest`, `scipy`.
- Local environment runs Python 3.12.10 (`>=3.11`), and `relate-db` (`1.6.0`) is added in `requirements.txt` / `pyproject.toml` as the Relate embedded Cypher graph engine (`relate.connect("<city>.rl")`) required by §7 and §13.3.
- Rejected: building a custom SQLite/Postgres mock (fails the single `.rl` file requirement).

**D-02 GTFS `shape_dist_traveled` unit detection**
- Real GTFS feeds often encode `shape_dist_traveled` in meters (both `madison.zip` and `kingston.zip` do this: e.g. `3575.98` for a `3.74 km` trip) or miles rather than kilometers.
- `fleetkit/ingest.py` computes the haversine polyline length along ordered `shapes.txt` points (`shape_haversine_km`) and compares it to `shape_dist_traveled` across shapes in the feed: if the median ratio is in `[500, 1500]`, values are converted from meters to km (`/ 1000`); if in `[0.5, 0.75]`, from miles to km (`* 1.60934`); otherwise used directly as km (or falling back to `shape_haversine_km` when `shape_dist_traveled` is empty).
- Rejected: assuming `shape_dist_traveled` is always km (would treat a 3.7 km trip as 3,576 km and break rule R7).

**D-03 Proxy depot coordinates (§6.3 Trap #10)**
- Neither `madison.zip` nor `kingston.zip` includes depot coordinates in GTFS.
- Following §6.3 #10, unless `depots` are explicitly provided in `config.yaml`, `fleetkit` derives two deterministic proxy depots from the feed's service day: `D1` at the start stop of the earliest trip and `D2` at the end stop of the latest trip (falling back to the geographically farthest stop if both coincide within 0.5 km). Having two depots enables the `depot_closed` scenario (§9.9).
- Rejected: hardcoding city-specific coordinates inside solver code (non-generalizable to unseen feeds).

**D-04 Candidate arc pruning and `pair_bucket_min` (§9.3, §16.2)**
- All pairs `(A, B)` must satisfy `start_s(B) - end_s(A) >= deadhead_s(A->B) + min_layover_s` (R6) and `deadhead_s <= max_deadhead_s` (S3).
- When `model.pair_bucket_min` (default `15`) is used, candidate trips are indexed into `pair_bucket_min`-minute time buckets, and `CAN_FOLLOW` edges are built up to a maximum idle wait of `12 * pair_bucket_min * 60` seconds (`10800 s` = 3 hours when `pair_bucket_min = 15`) for solver speed and compact `.rl` persistence (with optional full-day `all_arcs` mode used by the path-cover lower bound). Verified on both `madison.zip` and `kingston.zip` that 2h, 3h, and uncapped wait windows produce identical minimum path-cover fleet counts.
- Rejected: cutting waits at literally `pair_bucket_min` minutes (15 min), which would prevent any chain from taking a 45-minute R4 break (`2700 s`) between trips.

**D-05 Arc soft-rule bonuses (§8.2, §9.3)**
- Spec §8.2 defines `S1` as `0.10 of deadhead cost` and `S2` as `0.05`. Spec §9.3 subtracts `same_route_bonus * is_same_route + same_stop_bonus * is_same_stop` from `base_cost = alpha * deadhead_s + (1 - alpha) * deadhead_km * km_to_s`.
- To preserve exact fractional preference (`S1`/`S2`) even when integer solvers are used, arc costs apply proportional scaling `base_cost * (1 - same_route_bonus * is_same_route - same_stop_bonus * is_same_stop)` minus a small `1.0` centisecond-equivalent bonus (computed in integer centi-units, clamped `>= 0`).
- Rejected: integer rounding `0.10` directly in seconds (drops bonus to 0).

**D-06 Lower bound terms (§9.7, §12.2)**
- `bound.py` computes the independent `O(n log n)` interval concurrency sweep plus depot-entry check (`lb_concurrency + lb_entry`) as specified in §9.7, and also computes the valid R5 driving-hours floor `ceil(sum(trip_dur_s) / max_drive_day_s)` (`lb_hours`) and uncapped bipartite cover (`lb_cover`), taking `LB = max(lb_concurrency + lb_entry, lb_hours, lb_cover)` while reporting every component in `metrics.json`. Every component is a mathematically valid lower bound under R1..R9.
- Rejected: reporting concurrency alone when R5 forces more vehicles than peak concurrency (would misstate the achievable optimality gap).

**D-07 Rider weight proxy (`cut_k`, §6.1, §9.9)**
- No GHSL population raster is included offline. `trips` compute a deterministic spatial-temporal `rider_weight` proxy from stop density around the feed centroid and peak/off-peak time-of-day factors, matching §6.1's "Optional rider weight".
- Rejected: dropping trips uniformly or by ID order without passenger weighting.

**D-08 Rule R4 / R9 diagnostics and electric charging (§8.1, §9.9)**
- R3 and R4 share the break-accumulation scan: exceeding `max_drive_before_break_s` after a positive pause shorter than `break_len_s` reports `R4`, while exceeding it with no pause reports `R3`.
- R8 and R9 are checked on chain depot consistency and relaxed together when pricing R8.
- In the `electric` scenario (`F16`), when a vehicle has consumed at least `electric.charge_start_fraction` of its `electric.range_km` battery and the layover gap accommodates `stop -> depot + charge_min + depot -> next_stop + min_layover_s`, a depot recharge leg is inserted and resets remaining battery range so energy is never negative.

**D-09 Legacy Next.js / PostgreSQL build removed**
- A prior sandbox build created TypeScript/Next.js/PostgreSQL scaffolding (`src/`, `package.json`, etc.) when Python, OR-Tools, and Relate were unavailable. That non-spec stack was replaced with the canonical Python + Relate `.rl` + OR-Tools CLI architecture specified in §15 and `PROMPT-build.md`.

**D-10 Flow fast-path solver and large-timetable compaction**
- `flow.py` implements `solve_min_cost_flow` via OR-Tools `SimpleMinCostFlow` (network min-cost flow), `solve_networkx_flow` (`networkx.min_cost_flow`), and `solve_assignment` (`scipy.optimize.linear_sum_assignment`). Using C++-backed `SimpleMinCostFlow` as the default fast path matches `networkx.min_cost_flow` and `linear_sum_assignment` exactly while meeting the `<300s` budget on 5,000+ trips (`T13`, 8.34s).
- For graphs persisted in `.rl`, `persist_graph` retains the top 35 cheapest compatible `CAN_FOLLOW` edges per trip plus all same-route and same-stop arcs (65k+ weekday edges on Madison) so the committed `.rl` files remain compact (<20 MB each). For >2,500 trips (`T13`), `prepare_flow` caps candidate wait at 1h and compacts to top 60 arcs/trip.


**D-11 Streamlit UI, Plotly/PyDeck visualization, and screening coverage dependencies**
- Added `streamlit`, `plotly`, `pydeck`, and `scikit-learn` (for KMeans/DBSCAN demand cell clustering in `fleetkit/coverage.py`) to `requirements.txt` and `pyproject.toml`.
- Added optional `"coverage"` and `"routes"` keys to `metrics.json` while keeping all existing §17 metrics, `config.yaml` keys, hard rules (`R1`–`R9`), and `score_v1` weights unchanged.
- In coverage screening, when neither a demand CSV nor a local `data/ghsl*.csv` file is provided, a Gaussian stop-density grid proxy is generated and explicitly flagged in outputs and the UI (`"demand_source": "proxy"` / red warning banner).

**D-12 Duty optimizer, tight R5+R6+R2 bound, §16.2 tuning, and expanded evaluation matrix**
- Added `fleetkit/optimize.py` (`optimize_chains`) integrating shortest-path DP chain splitting (`dp_split_chain`), R4 break-aware and depot-saving flow (`solve_break_aware_flow`), greedy packing (`greedy_r4_pack`), deterministic pack-budgeted Ruin-K-Into-(K-1) compression (`_ruin_and_repack`), 1-relocate + pruned 2-opt* deadhead polishing (`_polish_deadhead`), and deterministic single-worker OR-Tools CP-SAT Set Partitioning (`_solve_set_partitioning`), while keeping >2,500-trip feeds (`T13`) and electric charging windows on the fast `repair_all` path.
- Fixed best-deadhead host selection in `fleetkit/repair.py` Pass 2 and `fleetkit/scenario.py` (`scenario_cut_k`) rescue insertion instead of stopping at the first fitting host.
- Tightened `fleetkit/bound.py` (`_min_drive_hours_bound`) using standalone OR-Tools `SimpleMinCostFlow` over exact all-pairs `R6` & pairwise-`R5` edges plus minimum depot pull-out/pull-in driving times (using floor deadhead seconds to guarantee validity), raising the proven lower bounds to `142` (`madison-2026-12-10`), `76` (`2026-12-12`), `65` (`2026-12-13`), and `85` (`kingston-2026-12-10`).
- Updated `fleetkit/ilp.py` (`select_slice_indices` & `exact_ilp_slice`) to test mixed multi-route slices (up to `ilp_slice_routes: 4`) with warm-start hints, achieving `ilp_gap_pct = 0.0%` deterministically (`num_search_workers = 1`).
- Added `loss_breakdown` and `evaluation_matrix` to `fleetkit/metrics.py` (`metrics.json` & `report.md`), added `experiments/tune.py` for Train (`madison`) + Validation (`kingston`) §16.2 hyperparameter sweeps, and updated `config.yaml` / `fleetkit/config.py` (`alpha=0.8`, `km_to_s=80`, `same_route_bonus=0.08`, `break_bonus_s=500`, `depot_saving_weight=0.45`, `slack_reg_weight=0.10`, `optimize_time_budget_s=16.0`) with all `rules.*`, `sim.seed=42`, and `score_v1` weights locked.
- Observed full CLI experiment results (`results/exp1/metrics.json`, `results/exp_val/metrics.json`): `madison-2026-12-10` `V=157, LB=142, gap=10.56%, dh=11.09%, solve_s=29.59s, J=5.436, band=C, legal=True`; `madison-2026-12-12` `V=85, LB=76, gap=11.84%, dh=8.48%, solve_s=12.94s, J=5.773, band=C, legal=True`; `madison-2026-12-13` `V=71, LB=65, gap=9.23%, dh=8.16%, solve_s=13.59s, J=4.734, band=C, legal=True`; `kingston-2026-12-10` `V=92, LB=85, gap=8.24%, dh=4.87%, solve_s=17.73s, J=3.955, band=C, legal=True`.

## D-13: Strict-Critic Audit Fixes — Squeeze LNS, Asymmetric Deadhead Polish, Warm-Started SP & Sound R3/Transfer Bound (P1-P8)

- Upgraded `fleetkit/optimize.py` (`optimize_chains`) deterministically without altering locked `rules.*`, `sim.seed=42`, or `score_v1` weights: added cached deterministic Regret-2 insertion (`_regret2_pack`), variance-unbalancing 2-opt* chain eviction (`_squeeze_evict`), localized neighborhood cluster LNS (`_cluster_lns`), expanded multi-weight flow & greedy R4 seeds, deep deterministic deadhead polishing (`_polish_deadhead`: relaxed 1-relocate `rem_gain >= -1.0`, 2-trip consecutive loop relocate, `2-opt*`, and 1-for-1 trip swap), and warm-started single-worker CP-SAT Set Partitioning (`model.AddHint` + `sum(x) <= len(warm_tups)`).
- Upgraded `fleetkit/bound.py` (`_min_drive_hours_bound`): added exact conservative pairwise R3 continuous-drive pruning (`idle_ub < break_len_s => du + dhs + dv <= max_drive_before_break_s`), transfer-stop minimum (`0.05 < km <= 0.5` same-name stops requiring `transfer_stop_s - 1` matching `check.py` / `model.py`), and `bisect_left` start-time indexing, tightening bounds to `LB=143` (`madison-2026-12-10`), `77` (`2026-12-12`), `65` (`2026-12-13`), and `85` (`kingston-2026-12-10`).
- Upgraded `fleetkit/scenario.py` (`price_rules`, `scenario_electric`) to evaluate DP-split + net-merge and best-of-(flow, base) electric chains against the tighter base solution.
- Observed post-upgrade CLI experiment metrics (`results/exp1/metrics.json`, `results/exp_val/metrics.json`):
  - `madison-2026-12-10`: `V=153, LB=143, gap=6.99%, dh=10.20%, spares_p95=2, solve_s=23.43s, J=3.922, band=B, ilp_gap_pct=0.0, legal=True, deterministic=True`
  - `madison-2026-12-12`: `V=84, LB=77, gap=9.09%, dh=7.77%, spares_p95=2, solve_s=12.48s, J=4.603, band=C, ilp_gap_pct=0.0, legal=True, deterministic=True`
  - `madison-2026-12-13`: `V=70, LB=65, gap=7.69%, dh=7.62%, spares_p95=2, solve_s=13.21s, J=4.067, band=B, ilp_gap_pct=0.0, legal=True, deterministic=True`
  - `kingston-2026-12-10`: `V=91, LB=85, gap=7.06%, dh=4.81%, spares_p95=2, solve_s=24.68s, J=3.480, band=B, ilp_gap_pct=0.0, legal=True, deterministic=True`

## D-14: Feature Additions, Vectorized Latency, Hyperparameter Re-Tuning & UX Enhancements (P1-P8 + App)

- Added new tunable `model.*` scheduling features in `config.yaml`, `fleetkit/config.py`, and `fleetkit/optimize.py`: cross-peak AM/PM break bonus (`cross_peak_bonus_s`), physical same-stop turnaround bonus (`same_stop_flow_bonus_s`), delay-resilience turnaround floor (`slack_target_s` + `slack_reg_weight`), configurable cluster LNS rounds (`cluster_lns_rounds`), and deadhead polish budget (`polish_work_budget`) with `optimize_time_budget_s` scaling.
- Vectorized `fleetkit/robust.py` (`simulate` via flat NumPy arrays + encoded `-1`/`+1` event sweep, achieving `~0.15s` runtime with bit-identical RNG sequence) and vectorized `_min_drive_hours_bound` edge filtering in `fleetkit/bound.py` (with pure stdlib fallback).
- Enhanced `experiments/tune.py` (`results/tuning/tuning_summary.json`, `results/tuning/evaluation_matrix.md`) with full loss-term decomposition, operational/cost evaluation matrix, and Pareto frontier detection; `low_deadhead_tight` won on both Train (`train_J = 4.053`, `sum_V = 306`) and Validation (`val_J = 3.442`, `weighted_J = 3.839`) and was promoted to `config.yaml` / `DEFAULT_CONFIG`.
- Polished Streamlit UI/UX (`app/main.py`, `app/run_io.py`, `app/views/{result,plan,duty,quality}.py`): added metric card styling and persona badge bar, Result tab saved-run comparison table (zero charts), Plan tab KPI strip and fast vehicle-slice viewer, Duty tab Prev/Next step buttons and per-shift R3/R5/R7 compliance metrics, Quality tab Band A readiness scorecard and full cost/CO2 evaluation matrix, and DP-split/merge upgrades inside `relax_rule_and_resolve`.
- Observed final tuned CLI experiment results (`results/exp1/metrics.json`, `results/exp_val/metrics.json`):
  - `madison-2026-12-10`: `V=152, LB=143, gap=6.29%, dh=9.01% (2542.8 km), spares_p95=2, solve_s=20.97s, J=3.524, band=B, ilp_gap_pct=0.0, legal=True, deterministic=True`
  - `madison-2026-12-12`: `V=84, LB=77, gap=9.09%, dh=7.96% (1362.9 km), spares_p95=2, solve_s=10.15s, J=4.623, band=C, ilp_gap_pct=0.0, legal=True, deterministic=True`
  - `madison-2026-12-13`: `V=70, LB=65, gap=7.69%, dh=7.07% (1033.5 km), spares_p95=2, solve_s=9.82s, J=4.013, band=B, ilp_gap_pct=0.0, legal=True, deterministic=True`
  - `kingston-2026-12-10`: `V=91, LB=85, gap=7.06%, dh=4.43% (781.1 km), spares_p95=2, solve_s=19.37s, J=3.442, band=B, ilp_gap_pct=0.0, legal=True, deterministic=True`


## D-15: Hardening pass, model_version 2 (R10-R12), determinism by work counters, honest exactness (2026-12-11)

- **Rules added (locked):** R10 duty spread 46,800 s, R11 recovery 300 s at the terminus on top of R6, R12 optional meal window (off). Enforced in `fast_eval`, `scan_items`, arc build (R6+R11 "turn margin"), ILP slice (R10, R11), lower bound (R11 in arc feasibility, new R10 spread-window cover), and independently in `check.py`. `MODEL_VERSION = 2`; `locked_rules_hash` in metrics.
- **Consequence, published as is:** the fleet rises sharply because the model has no driver relief, so R10 binds every long bus day. We did not relax any rule, drop trips or retune weights to recover old numbers. A spread-aware best-fit seed (`greedy_bestfit_pack`) was added to the existing search; it is a legitimate search improvement under the same rules.
- **Determinism:** all `time.perf_counter()` exits were removed from `optimize.py`; `optimize_time_budget_s` became `optimize_work_budget` (nominal units mapped to integer pack/pass counts); CP-SAT runs with `max_deterministic_time` only. Tested by `test_determinism_slow_machine` and `test_determinism_under_two_hash_seeds`.
- **Stores:** `CAN_FOLLOW` gains `slack_s` and `candidate_version: 3`; `ServiceDay` records `turn_margin_s` and `model_version`; retrieval refuses edges built under a different margin.
- **Exactness:** three CP-SAT slices (dense hinted, random 10% unhinted, worst-deadhead routes unhinted), each reporting the gap to CP-SAT's proven bound; the whole-day statement rests on the lower bound.
- **Demand:** Madison coverage uses 2020 Census block population (public domain); the proxy is reported only as `stop_access_share`.
- **Verify isolation:** `fleetkit experiment --store-dir/--results-root`; `make verify` uses a temp dir, so committed stores are never rewritten by tests.
