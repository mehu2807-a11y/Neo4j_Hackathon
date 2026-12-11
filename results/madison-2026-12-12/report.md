# FleetKit Report — madison-2026-12-12

Feed `madison`, service date `2026-12-12` (saturday). Config `sha256:e02f6762cf1e…`, plan `sha256:72e666e9097d…`.

**Result: 108 vehicles. Lower bound 77. Within 40.26% of the lower bound under the stated rules (internal diagnostic band Fail).**

## Honest Baseline Comparison

| Method | Vehicles | Notes |
| --- | ---: | --- |
| Proven lower bound (M4) | 77 | Mathematical floor (concurrency + R5/R6/R3/transfer MCF + cover) |
| FleetKit optimized fleet (M1) | **108** | Legal R1-R12 schedule across all trips |
| Operator chained blocks (`operator_vehicles`) | 119 | Chaining 79 published run groups (`block_id`) under same rules |
| Simple greedy R4 pack | 130 | Chronological first-fit greedy baseline |

Note on published `block_id` count (`79`) vs FleetKit fleet (`108`): the raw GTFS `block_id` run groups omit mid-shift breaks, 9h daily driving caps, and depot deadheads; chaining those published groups legally under R1–R12 requires **`119` vehicles**, versus **`108`** for FleetKit.

## Primary Metrics (spec §12.2)

| ID | Metric | Value |
| --- | --- | ---: |
| M1 | Vehicles (chains) | 108 |
| M2 | Published run groups (distinct block_id) | 79 |
| M2b | Operator vehicles (published blocks chained) | 119 |
| M3 | Vehicles saved vs chained operator baseline | 11 |
| M4 | Lower bound | 77 |
| M5 | Gap % vs lower bound | 40.26% |
| M6 | Deadhead km | 1722.7 |
| M7 | Deadhead ratio | 0.101 |
| M8 | Empty minutes | 5455.2 |
| M9 | Legality (rule violations) | 0 |
| M10 | Coverage (uncovered trips) | 0 |
| M11 | Drive balance (stdev/mean) | 0.194 |
| M12 | Spares p95 (under delay) | 1 |
| M13 | Solve time (s) | 27.52 |
| M14 | Graph build time (s) | 1.49 |
| M15 | Peak memory (MB) | 1234.2 |
| M16 | Determinism (hash stable) | true |
| M17 | Exact-slice ILP gap % | 0% |
| M18 | Rule price stability | verified by T14 (3 identical runs) |
| J | Internal tuning objective (score_v1) | 17.185 |
|  | Trips active / expanded / covered | 943 / 943 / 943 |
|  | In-service km | 17112.2 |
|  | Broken chains % under delay | 0.134% |
|  | Max chain drive (s) | 32358 |

## Lower Bound Breakdown (§9.7)

- Concurrency sweep: `46` (concurrency-only gap `134.78%`)
- R5 driving-hours floor: `77`
- Uncapped path-cover floor: `65`
- Combined lower bound: `77`

## Rule Price Table (§8.3, F12)

| Rule | Vehicles without rule | Cost (vehicles) | USD/year (illustrative, using configurable assumptions) |
| --- | ---: | ---: | ---: |
| R2 | 103 | 5 | 1,500,000 |
| R3 | 105 | 3 | 900,000 |
| R5 | 107 | 1 | 300,000 |
| R7 | 107 | 1 | 300,000 |
| R8 | 107 | 1 | 300,000 |
| R10 | 86 | 22 | 6,600,000 |
| R11 | 107 | 1 | 300,000 |

- **R2** costs **5 vehicles**, about **1.50M USD/year** (illustrative, using configurable assumptions).
- **R3** costs **3 vehicles**, about **0.90M USD/year** (illustrative, using configurable assumptions).
- **R5** costs **1 vehicles**, about **0.30M USD/year** (illustrative, using configurable assumptions).
- **R7** costs **1 vehicles**, about **0.30M USD/year** (illustrative, using configurable assumptions).
- **R8** costs **1 vehicles**, about **0.30M USD/year** (illustrative, using configurable assumptions).
- **R10** costs **22 vehicles**, about **6.60M USD/year** (illustrative, using configurable assumptions).
- **R11** costs **1 vehicles**, about **0.30M USD/year** (illustrative, using configurable assumptions).

## Deadhead Model Evidence: 20 Hand-Checkable Pairs (§9.2, P2)

| From trip | To trip | From stop | To stop | km | deadhead_s | gap_s | needed_s | possible |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| 1364070 | 3109070 | 3003 | 1272 | 2.285 | 412 | 1560 | 1012 | yes |
| 3486070 | 5525070 | 2579 | 2511 | 8.45 | 1521 | -600 | 2121 | no |
| 5280070 | 3882070 | 3003 | 862 | 7.784 | 1402 | 2100 | 2002 | yes |
| 46070 | 3882070 | 2911 | 862 | 15.89 | 2861 | -480 | 3461 | no |
| 60070 | 4277070 | 2473 | 628 | 2.225 | 401 | 1200 | 1001 | yes |
| 4277070 | 2144070 | 2595 | 2834 | 8.611 | 1550 | -480 | 2150 | no |
| 5615070 | 5662070 | 3003 | 1272 | 2.285 | 412 | 1860 | 1012 | yes |
| 2671070 | 3106070 | 2833 | 2511 | 17.233 | 3102 | -540 | 3702 | no |
| 6418070 | 6159070 | 2893 | 2892 | 0.001 | 1 | 1260 | 601 | yes |
| 4510070 | 3057070 | 2911 | 2067 | 0.024 | 5 | -600 | 605 | no |
| 841070 | 5578070 | 18 | 862 | 3.75 | 675 | 1380 | 1275 | yes |
| 5229070 | 1064070 | 2579 | 3003 | 13.064 | 2352 | -600 | 2952 | no |
| 69070 | 6235070 | 2511 | 2511 | 0 | 0 | 1500 | 600 | yes |
| 6645070 | 113070 | 2511 | 2911 | 19.763 | 3558 | -600 | 4158 | no |
| 2226070 | 11070 | 2521 | 2099 | 1.561 | 281 | 1080 | 881 | yes |
| 3326070 | 2251070 | 2911 | 2834 | 3.986 | 718 | -600 | 1318 | no |
| 888070 | 6625070 | 2473 | 2301 | 0.411 | 75 | 1020 | 675 | yes |
| 635070 | 4487070 | 2521 | 1272 | 0.085 | 120 | -420 | 720 | no |
| 5416070 | 5809070 | 2595 | 2819 | 1.647 | 297 | 960 | 897 | yes |
| 1885070 | 99070 | 1 | 2892 | 10.605 | 1909 | -540 | 2509 | no |

## Graph, Solvers, Geometry & Exact ILP Slice

- **Compatibility arcs**: 943 trips, 32490 pairs examined, 32490 arcs kept in 0.7959s.
- **Flow cross-check (T05)**: `network_simplex`=66 (0.081s), `assignment`=66 (0.022s), agree=True.
- **Repair (`split_first_break`)**: 129 splits created, 87 merges/eliminations, 20 splits remaining; by rule: `{'R10': 4, 'R4': 17}`.
- **Geometry check (50 trips)**: shape vs stop haversine mean `6.052%` (max `14.066%`); shape_dist vs shape haversine mean `2.149%` (max `5.879%`, within 10% tolerance=`True`).
- **Frequencies**: 0 templates -> 0 expanded trips (expected 0).
- **Exact OR-Tools CP-SAT slice (F11 / T06)**: 191 trips (routes `['A', 'G']`), status `FEASIBLE`, repaired=31, ilp_vehicles=31, ilp_bound=21, gap=0.0% (75.905s).

### Exact CP-SAT slice checks (gap = heuristic vs CP-SAT proven bound on that slice)

| Slice | Trips | Share of day | Hinted with plan | Status | Heuristic | CP-SAT | CP-SAT bound | Gap to bound | Seconds |
| --- | ---: | ---: | :---: | --- | ---: | ---: | ---: | ---: | ---: |
| `dense_largest_routes` | 191 | 20.3% | yes | FEASIBLE | 31 | 31 | 21 | 47.62% | 75.905 |
| `random_10pct_seed42` | 94 | 10.0% | no | FEASIBLE | 18 | 20 | 11 | 63.64% | 35.37 |
| `worst_deadhead_routes` | 143 | 15.2% | no | FEASIBLE | 25 | 28 | 18 | 38.89% | 51.44 |

- Exact CP-SAT checks cover 3 slices (428 trip-slots, up to 20.3% of the day each); the whole-day statement rests on the lower bound: the plan uses 108 vehicles, at most 40.26% above LB 77 under R1-R12. No slice result proves the whole plan.

## Utilisation & Robustness (F13, F17)

- **Time breakdown**: driving `58.13%`, breaks `27.1%`, other idle/layover `14.77%` (sums to 100%).
- **Delay simulation**: lognormal mu=4.5, sigma=0.6, n_sim=200, seed=42 -> spares_p95=`1`, broken_chain_pct=`0.134%`.

## What-If Scenarios (§9.9)

- **depot_closed (`D2`)**: 112 vehicles (+4), deadhead 2725.4 km (+1002.7 km), extra cost 1315060 USD/yr, legal=True, uses_closed_depot=False.
- **electric (range 220.0 km, charge 60 min)**: 109 vehicles (+1), 91 base chains fit as-is, 17 require charging/re-split, 35 charges inserted, energy_never_negative=True, legal=True.
- **cut_k (k=5)**: 103 vehicles (-5), 18 trips dropped after rescuing 15, rider weight lost 0.94%, legal=True.

## Coverage & New Corridor Screening

- **Served share before**: `58.8%` within `400 m` (source: `population`).
- **Suggested corridors**: `1` chosen from `29` candidates (+5 vehicles), reaching `59.4%` total coverage (`gain_per_vehicle=591.0`, selection `exact_cpsat` status=`OPTIMAL`, optimal_within_candidate_set=`True`).

## Internal Tuning Diagnostics & Operational Matrix

- **Internal tuning diagnostic `score_v1` J = 17.185** (used only to rank solver configs internally, not external validation): fleet_gap=`16.104`, deadhead=`1.007`, robustness=`0.074`, time=`0.0`, gate_penalty=`0.0`.
- **Capacity & Balance**: mean `6.86 h/chain` (IQR `1.91 h`), driving cap use `76.3%`.
- **Cost & CO2 (illustrative, using configurable assumptions)**: operating `44,965,070 USD/yr` (vehicle diff vs chained operator baseline `3,300,000 USD/yr`), CO2 proxy `21660.1 kg/day`.

## Limit Statement

This plan uses **108 vehicles** and is **within 40.26% of the lower bound (77) under the stated rules**. It is not claimed to be optimal. Dollar estimates are illustrative, using configurable assumptions (300,000 USD/vehicle-year, 35 USD/driver-hour, 0.45 USD/km fuel unless customized) and lognormal delay parameters (mu=4.5, sigma=0.6).
