# FleetKit Report — madison-2026-12-12

Feed `madison`, service date `2026-12-12` (saturday). Config `sha256:d236577854bb…`, plan `sha256:e1788f9c316d…`.

**Result: 84 vehicles. Lower bound 77. Within 9.09% of the lower bound under the stated rules (internal diagnostic band C).**

## Honest Baseline Comparison

| Method | Vehicles | Notes |
| --- | ---: | --- |
| Proven lower bound (M4) | 77 | Mathematical floor (concurrency + R5/R6/R3/transfer MCF + cover) |
| FleetKit optimized fleet (M1) | **84** | Legal R1-R8 schedule across all trips |
| Operator chained blocks (`operator_vehicles`) | 91 | Chaining 79 published run groups (`block_id`) under same rules |
| Simple greedy R4 pack | 109 | Chronological first-fit greedy baseline |

Note on published `block_id` count (`79`) vs FleetKit fleet (`84`): the raw GTFS `block_id` run groups omit mid-shift breaks, 9h daily driving caps, and depot deadheads; chaining those published groups legally under R1–R8 requires **`91` vehicles**, versus **`84`** for FleetKit.

## Primary Metrics (spec §12.2)

| ID | Metric | Value |
| --- | --- | ---: |
| M1 | Vehicles (chains) | 84 |
| M2 | Published run groups (distinct block_id) | 79 |
| M2b | Operator vehicles (published blocks chained) | 91 |
| M3 | Vehicles saved vs chained operator baseline | 7 |
| M4 | Lower bound | 77 |
| M5 | Gap % vs lower bound | 9.09% |
| M6 | Deadhead km | 1362.9 |
| M7 | Deadhead ratio | 0.08 |
| M8 | Empty minutes | 4299.1 |
| M9 | Legality (rule violations) | 0 |
| M10 | Coverage (uncovered trips) | 0 |
| M11 | Drive balance (stdev/mean) | 0.046 |
| M12 | Spares p95 (under delay) | 2 |
| M13 | Solve time (s) | 8.48 |
| M14 | Graph build time (s) | 0.02 |
| M15 | Peak memory (MB) | 883.7 |
| M16 | Determinism (hash stable) | true |
| M17 | Exact-slice ILP gap % | 0% |
| M18 | Rule price stability | verified by T14 (3 identical runs) |
| J | Internal tuning objective (score_v1) | 4.623 |
|  | Trips active / expanded / covered | 943 / 943 / 943 |
|  | In-service km | 17112.2 |
|  | Broken chains % under delay | 1.798% |
|  | Max chain drive (s) | 32391 |

## Lower Bound Breakdown (§9.7)

- Concurrency sweep: `46` (concurrency-only gap `82.61%`)
- R5 driving-hours floor: `77`
- Uncapped path-cover floor: `57`
- Combined lower bound: `77`

## Rule Price Table (§8.3, F12)

| Rule | Vehicles without rule | Cost (vehicles) | USD/year (illustrative, using configurable assumptions) |
| --- | ---: | ---: | ---: |
| R2 | 80 | 4 | 1,200,000 |
| R3 | 83 | 1 | 300,000 |
| R5 | 74 | 10 | 3,000,000 |
| R7 | 83 | 1 | 300,000 |
| R8 | 83 | 1 | 300,000 |

- **R2** costs **4 vehicles**, about **1.20M USD/year** (illustrative, using configurable assumptions).
- **R3** costs **1 vehicles**, about **0.30M USD/year** (illustrative, using configurable assumptions).
- **R5** costs **10 vehicles**, about **3.00M USD/year** (illustrative, using configurable assumptions).
- **R7** costs **1 vehicles**, about **0.30M USD/year** (illustrative, using configurable assumptions).
- **R8** costs **1 vehicles**, about **0.30M USD/year** (illustrative, using configurable assumptions).

## Deadhead Model Evidence: 20 Hand-Checkable Pairs (§9.2, P2)

| From trip | To trip | From stop | To stop | km | deadhead_s | gap_s | needed_s | possible |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| 1364070 | 3109070 | 3003 | 1272 | 2.285 | 412 | 1560 | 712 | yes |
| 3486070 | 5525070 | 2579 | 2511 | 8.45 | 1521 | -600 | 1821 | no |
| 5280070 | 100070 | 3003 | 1272 | 2.285 | 412 | 960 | 712 | yes |
| 46070 | 3882070 | 2911 | 862 | 15.89 | 2861 | -480 | 3161 | no |
| 60070 | 3396070 | 2473 | 2989 | 3.661 | 659 | 1020 | 959 | yes |
| 4277070 | 2144070 | 2595 | 2834 | 8.611 | 1550 | -480 | 1850 | no |
| 5615070 | 1149070 | 3003 | 2834 | 6.089 | 1096 | 1440 | 1396 | yes |
| 2671070 | 3106070 | 2833 | 2511 | 17.233 | 3102 | -540 | 3402 | no |
| 6418070 | 446070 | 2893 | 2892 | 0.001 | 1 | 360 | 301 | yes |
| 4510070 | 3057070 | 2911 | 2067 | 0.024 | 5 | -600 | 305 | no |
| 841070 | 4615070 | 18 | 1 | 1.398 | 252 | 840 | 552 | yes |
| 5229070 | 1064070 | 2579 | 3003 | 13.064 | 2352 | -600 | 2652 | no |
| 69070 | 868070 | 2511 | 2511 | 0 | 0 | 540 | 300 | yes |
| 6645070 | 113070 | 2511 | 2911 | 19.763 | 3558 | -600 | 3858 | no |
| 2226070 | 11070 | 2521 | 2099 | 1.561 | 281 | 1080 | 581 | yes |
| 3326070 | 2251070 | 2911 | 2834 | 3.986 | 718 | -600 | 1018 | no |
| 888070 | 6625070 | 2473 | 2301 | 0.411 | 75 | 1020 | 375 | yes |
| 635070 | 4487070 | 2521 | 1272 | 0.085 | 120 | -420 | 420 | no |
| 5416070 | 5809070 | 2595 | 2819 | 1.647 | 297 | 960 | 597 | yes |
| 1885070 | 99070 | 1 | 2892 | 10.605 | 1909 | -540 | 2209 | no |

## Graph, Solvers, Geometry & Exact ILP Slice

- **Compatibility arcs**: 943 trips, 175093 pairs examined, 143786 arcs kept in 0.0185s.
- **Flow cross-check (T05)**: `network_simplex`=57 (0.1754s), `assignment`=57 (0.0104s), agree=True.
- **Repair (`split_first_break`)**: 148 splits created, 121 merges/eliminations, 10 splits remaining; by rule: `{'R2': 1, 'R4': 9, 'R5': 1}`.
- **Geometry check (50 trips)**: shape vs stop haversine mean `6.052%` (max `14.066%`); shape_dist vs shape haversine mean `2.149%` (max `5.879%`, within 10% tolerance=`True`).
- **Frequencies**: 0 templates -> 0 expanded trips (expected 0).
- **Exact OR-Tools CP-SAT slice (F11 / T06)**: 191 trips (routes `['A', 'G']`), status `FEASIBLE`, repaired=25, ilp_vehicles=25, ilp_bound=21, gap=0.0% (20.217s).

## Utilisation & Robustness (F13, F17)

- **Time breakdown**: driving `54.82%`, breaks `35.29%`, other idle/layover `9.89%` (sums to 100%).
- **Delay simulation**: lognormal mu=4.5, sigma=0.6, n_sim=200, seed=42 -> spares_p95=`2`, broken_chain_pct=`1.798%`.

## What-If Scenarios (§9.9)

- **depot_closed (`D2`)**: 89 vehicles (+5), deadhead 2261.3 km (+898.4 km), extra cost 1603094 USD/yr, legal=True, uses_closed_depot=False.
- **electric (range 220.0 km, charge 60 min)**: 90 vehicles (+6), 41 base chains fit as-is, 43 require charging/re-split, 60 charges inserted, energy_never_negative=True, legal=True.
- **cut_k (k=5)**: 79 vehicles (-5), 44 trips dropped after rescuing 6, rider weight lost 2.353%, legal=True.

## Coverage & New Corridor Screening

- **Served share before**: `66.8%` within `400 m` (source: `proxy`).
- **Suggested corridors**: `1` chosen from `33` candidates (+3 vehicles), reaching `67.6%` total coverage (`gain_per_vehicle=19664.57`, selection method `density_greedy` — no worst-case approximation guarantee claimed under knapsack vehicle budgets).

## Internal Tuning Diagnostics & Operational Matrix

- **Internal tuning diagnostic `score_v1` J = 4.623** (used only to rank solver configs internally, not external validation): fleet_gap=`3.636`, deadhead=`0.796`, robustness=`0.19`, time=`0.0`, gate_penalty=`0.0`.
- **Capacity & Balance**: mean `8.6 h/chain` (IQR `0.43 h`), driving cap use `95.5%`.
- **Cost & CO2 (illustrative, using configurable assumptions)**: operating `37,459,811 USD/yr` (vehicle diff vs chained operator baseline `2,100,000 USD/yr`), CO2 proxy `21246.3 kg/day`.

## Limit Statement

This plan uses **84 vehicles** and is **within 9.09% of the lower bound (77) under the stated rules**. It is not claimed to be optimal. Dollar estimates are illustrative, using configurable assumptions (300,000 USD/vehicle-year, 35 USD/driver-hour, 0.45 USD/km fuel unless customized) and lognormal delay parameters (mu=4.5, sigma=0.6).
