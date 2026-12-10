# FleetKit Report — madison-2026-12-13

Feed `madison`, service date `2026-12-13` (sunday). Config `sha256:d236577854bb…`, plan `sha256:96678bb31c13…`.

**Result: 70 vehicles. Lower bound 65. Within 7.69% of the lower bound under the stated rules (internal diagnostic band B).**

## Honest Baseline Comparison

| Method | Vehicles | Notes |
| --- | ---: | --- |
| Proven lower bound (M4) | 65 | Mathematical floor (concurrency + R5/R6/R3/transfer MCF + cover) |
| FleetKit optimized fleet (M1) | **70** | Legal R1-R8 schedule across all trips |
| Operator chained blocks (`operator_vehicles`) | 77 | Chaining 62 published run groups (`block_id`) under same rules |
| Simple greedy R4 pack | 97 | Chronological first-fit greedy baseline |

Note on published `block_id` count (`62`) vs FleetKit fleet (`70`): the raw GTFS `block_id` run groups omit mid-shift breaks, 9h daily driving caps, and depot deadheads; chaining those published groups legally under R1–R8 requires **`77` vehicles**, versus **`70`** for FleetKit.

## Primary Metrics (spec §12.2)

| ID | Metric | Value |
| --- | --- | ---: |
| M1 | Vehicles (chains) | 70 |
| M2 | Published run groups (distinct block_id) | 62 |
| M2b | Operator vehicles (published blocks chained) | 77 |
| M3 | Vehicles saved vs chained operator baseline | 7 |
| M4 | Lower bound | 65 |
| M5 | Gap % vs lower bound | 7.69% |
| M6 | Deadhead km | 1033.5 |
| M7 | Deadhead ratio | 0.071 |
| M8 | Empty minutes | 3287.4 |
| M9 | Legality (rule violations) | 0 |
| M10 | Coverage (uncovered trips) | 0 |
| M11 | Drive balance (stdev/mean) | 0.032 |
| M12 | Spares p95 (under delay) | 2 |
| M13 | Solve time (s) | 14.4 |
| M14 | Graph build time (s) | 0.02 |
| M15 | Peak memory (MB) | 883.7 |
| M16 | Determinism (hash stable) | true |
| M17 | Exact-slice ILP gap % | 0% |
| M18 | Rule price stability | verified by T14 (3 identical runs) |
| J | Internal tuning objective (score_v1) | 4.013 |
|  | Trips active / expanded / covered | 819 / 819 / 819 |
|  | In-service km | 14608.7 |
|  | Broken chains % under delay | 2.007% |
|  | Max chain drive (s) | 32367 |

## Lower Bound Breakdown (§9.7)

- Concurrency sweep: `38` (concurrency-only gap `84.21%`)
- R5 driving-hours floor: `65`
- Uncapped path-cover floor: `50`
- Combined lower bound: `65`

## Rule Price Table (§8.3, F12)

| Rule | Vehicles without rule | Cost (vehicles) | USD/year (illustrative, using configurable assumptions) |
| --- | ---: | ---: | ---: |
| R2 | 67 | 3 | 900,000 |
| R3 | 70 | 0 | 0 |
| R5 | 61 | 9 | 2,700,000 |
| R7 | 70 | 0 | 0 |
| R8 | 70 | 0 | 0 |

- **R2** costs **3 vehicles**, about **0.90M USD/year** (illustrative, using configurable assumptions).
- **R3** costs **0 vehicles**, about **0.00M USD/year** (illustrative, using configurable assumptions).
- **R5** costs **9 vehicles**, about **2.70M USD/year** (illustrative, using configurable assumptions).
- **R7** costs **0 vehicles**, about **0.00M USD/year** (illustrative, using configurable assumptions).
- **R8** costs **0 vehicles**, about **0.00M USD/year** (illustrative, using configurable assumptions).

## Deadhead Model Evidence: 20 Hand-Checkable Pairs (§9.2, P2)

| From trip | To trip | From stop | To stop | km | deadhead_s | gap_s | needed_s | possible |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| 5171010 | 5874010 | 3003 | 1272 | 2.285 | 412 | 1560 | 712 | yes |
| 6398010 | 4839010 | 2579 | 2216 | 17.798 | 3204 | -600 | 3504 | no |
| 4557010 | 5689010 | 2989 | 2991 | 0.019 | 120 | 660 | 420 | yes |
| 897010 | 4756010 | 2099 | 2989 | 11.513 | 2073 | -540 | 2373 | no |
| 4786010 | 5339010 | 2991 | 2989 | 0.019 | 120 | 660 | 420 | yes |
| 1519010 | 241010 | 2893 | 2819 | 20.436 | 3679 | -360 | 3979 | no |
| 647010 | 6150010 | 2216 | 2653 | 0.027 | 120 | 1140 | 420 | yes |
| 1820010 | 1499010 | 2892 | 862 | 8.325 | 1499 | -540 | 1799 | no |
| 5027010 | 4502010 | 730 | 650 | 0.028 | 120 | 1020 | 420 | yes |
| 4606010 | 970010 | 2579 | 2893 | 1.702 | 307 | -600 | 607 | no |
| 6411010 | 3395010 | 2623 | 2642 | 0.072 | 120 | 720 | 420 | yes |
| 1203010 | 287010 | 2473 | 2892 | 10.365 | 1866 | -540 | 2166 | no |
| 5960010 | 616010 | 2511 | 2511 | 0 | 0 | 600 | 300 | yes |
| 3959010 | 1207010 | 2893 | 2892 | 0.001 | 1 | -420 | 301 | no |
| 4551010 | 1475010 | 2989 | 2991 | 0.019 | 120 | 660 | 420 | yes |
| 5505010 | 6314010 | 2989 | 2653 | 12.07 | 2173 | -480 | 2473 | no |
| 5532010 | 3176010 | 2653 | 2653 | 0 | 0 | 540 | 300 | yes |
| 474010 | 1515010 | 2892 | 2893 | 0.001 | 1 | -600 | 301 | no |
| 3868010 | 4677010 | 1 | 2301 | 0.021 | 120 | 1140 | 420 | yes |
| 3132010 | 3941010 | 18 | 1 | 1.398 | 252 | -540 | 552 | no |

## Graph, Solvers, Geometry & Exact ILP Slice

- **Compatibility arcs**: 819 trips, 130088 pairs examined, 107273 arcs kept in 0.0172s.
- **Flow cross-check (T05)**: `network_simplex`=50 (0.1854s), `assignment`=50 (0.0158s), agree=True.
- **Repair (`split_first_break`)**: 118 splits created, 98 merges/eliminations, 4 splits remaining; by rule: `{'R4': 4}`.
- **Geometry check (50 trips)**: shape vs stop haversine mean `6.234%` (max `14.066%`); shape_dist vs shape haversine mean `2.525%` (max `5.879%`, within 10% tolerance=`True`).
- **Frequencies**: 0 templates -> 0 expanded trips (expected 0).
- **Exact OR-Tools CP-SAT slice (F11 / T06)**: 180 trips (routes `['A', 'B']`), status `FEASIBLE`, repaired=18, ilp_vehicles=18, ilp_bound=16, gap=0.0% (20.326s).

## Utilisation & Robustness (F13, F17)

- **Time breakdown**: driving `53.65%`, breaks `35.77%`, other idle/layover `10.58%` (sums to 100%).
- **Delay simulation**: lognormal mu=4.5, sigma=0.6, n_sim=200, seed=42 -> spares_p95=`2`, broken_chain_pct=`2.007%`.

## What-If Scenarios (§9.9)

- **depot_closed (`D2`)**: 75 vehicles (+5), deadhead 1745.5 km (+712.0 km), extra cost 1581707 USD/yr, legal=True, uses_closed_depot=False.
- **electric (range 220.0 km, charge 60 min)**: 75 vehicles (+5), 31 base chains fit as-is, 39 require charging/re-split, 44 charges inserted, energy_never_negative=True, legal=True.
- **cut_k (k=5)**: 65 vehicles (-5), 54 trips dropped after rescuing 5, rider weight lost 2.664%, legal=True.

## Coverage & New Corridor Screening

- **Served share before**: `66.8%` within `400 m` (source: `proxy`).
- **Suggested corridors**: `1` chosen from `33` candidates (+3 vehicles), reaching `67.6%` total coverage (`gain_per_vehicle=19664.57`, selection method `density_greedy` — no worst-case approximation guarantee claimed under knapsack vehicle budgets).

## Internal Tuning Diagnostics & Operational Matrix

- **Internal tuning diagnostic `score_v1` J = 4.013** (used only to rank solver configs internally, not external validation): fleet_gap=`3.077`, deadhead=`0.707`, robustness=`0.229`, time=`0.0`, gate_penalty=`0.0`.
- **Capacity & Balance**: mean `8.68 h/chain` (IQR `0.36 h`), driving cap use `96.5%`.
- **Cost & CO2 (illustrative, using configurable assumptions)**: operating `31,332,684 USD/yr` (vehicle diff vs chained operator baseline `2,100,000 USD/yr`), CO2 proxy `17988.5 kg/day`.

## Limit Statement

This plan uses **70 vehicles** and is **within 7.69% of the lower bound (65) under the stated rules**. It is not claimed to be optimal. Dollar estimates are illustrative, using configurable assumptions (300,000 USD/vehicle-year, 35 USD/driver-hour, 0.45 USD/km fuel unless customized) and lognormal delay parameters (mu=4.5, sigma=0.6).
