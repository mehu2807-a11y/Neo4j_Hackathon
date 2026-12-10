# FleetKit Report — madison-2026-12-13

Feed `madison`, service date `2026-12-13` (sunday). Config `sha256:d236577854bb…`, plan `sha256:2fc05dad3dbf…`.

**Result: 71 vehicles. Lower bound 65. Within 9.23% of the lower bound under the stated rules (internal diagnostic band C).**

## Honest Baseline Comparison

| Method | Vehicles | Notes |
| --- | ---: | --- |
| Proven lower bound (M4) | 65 | Mathematical floor (concurrency + R5/R6/R3/transfer MCF + cover) |
| FleetKit optimized fleet (M1) | **71** | Legal R1-R8 schedule across all trips |
| Operator chained blocks (`operator_vehicles`) | 77 | Chaining 62 published run groups (`block_id`) under same rules |
| Simple greedy R4 pack | 97 | Chronological first-fit greedy baseline |

Note on published `block_id` count (`62`) vs FleetKit fleet (`71`): the raw GTFS `block_id` run groups omit mid-shift breaks, 9h daily driving caps, and depot deadheads; chaining those published groups legally under R1–R8 requires **`77` vehicles**, versus **`71`** for FleetKit.

## Primary Metrics (spec §12.2)

| ID | Metric | Value |
| --- | --- | ---: |
| M1 | Vehicles (chains) | 71 |
| M2 | Published run groups (distinct block_id) | 62 |
| M2b | Operator vehicles (published blocks chained) | 77 |
| M3 | Vehicles saved vs chained operator baseline | 6 |
| M4 | Lower bound | 65 |
| M5 | Gap % vs lower bound | 9.23% |
| M6 | Deadhead km | 1135.3 |
| M7 | Deadhead ratio | 0.078 |
| M8 | Empty minutes | 3569.4 |
| M9 | Legality (rule violations) | 0 |
| M10 | Coverage (uncovered trips) | 0 |
| M11 | Drive balance (stdev/mean) | 0.044 |
| M12 | Spares p95 (under delay) | 2 |
| M13 | Solve time (s) | 11.31 |
| M14 | Graph build time (s) | 1.41 |
| M15 | Peak memory (MB) | 974.4 |
| M16 | Determinism (hash stable) | true |
| M17 | Exact-slice ILP gap % | 0% |
| M18 | Rule price stability | verified by T14 (3 identical runs) |
| J | Internal tuning objective (score_v1) | 4.695 |
|  | Trips active / expanded / covered | 819 / 819 / 819 |
|  | In-service km | 14608.7 |
|  | Broken chains % under delay | 1.761% |
|  | Max chain drive (s) | 32388 |

## Lower Bound Breakdown (§9.7)

- Concurrency sweep: `38` (concurrency-only gap `86.84%`)
- R5 driving-hours floor: `65`
- Uncapped path-cover floor: `50`
- Combined lower bound: `65`

## Rule Price Table (§8.3, F12)

| Rule | Vehicles without rule | Cost (vehicles) | USD/year (illustrative, using configurable assumptions) |
| --- | ---: | ---: | ---: |
| R2 | 67 | 4 | 1,200,000 |
| R3 | 71 | 0 | 0 |
| R5 | 63 | 8 | 2,400,000 |
| R7 | 71 | 0 | 0 |
| R8 | 70 | 1 | 300,000 |

- **R2** costs **4 vehicles**, about **1.20M USD/year** (illustrative, using configurable assumptions).
- **R3** costs **0 vehicles**, about **0.00M USD/year** (illustrative, using configurable assumptions).
- **R5** costs **8 vehicles**, about **2.40M USD/year** (illustrative, using configurable assumptions).
- **R7** costs **0 vehicles**, about **0.00M USD/year** (illustrative, using configurable assumptions).
- **R8** costs **1 vehicles**, about **0.30M USD/year** (illustrative, using configurable assumptions).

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

- **Compatibility arcs**: 819 trips, 26638 pairs examined, 26638 arcs kept in 0.9206s.
- **Flow cross-check (T05)**: `network_simplex`=50 (0.0587s), `assignment`=50 (0.0091s), agree=True.
- **Repair (`split_first_break`)**: 117 splits created, 96 merges/eliminations, 4 splits remaining; by rule: `{'R4': 4, 'R5': 1}`.
- **Geometry check (50 trips)**: shape vs stop haversine mean `6.234%` (max `14.066%`); shape_dist vs shape haversine mean `2.525%` (max `5.879%`, within 10% tolerance=`True`).
- **Frequencies**: 0 templates -> 0 expanded trips (expected 0).
- **Exact OR-Tools CP-SAT slice (F11 / T06)**: 180 trips (routes `['A', 'B']`), status `FEASIBLE`, repaired=19, ilp_vehicles=19, ilp_bound=16, gap=0.0% (20.196s).

## Utilisation & Robustness (F13, F17)

- **Time breakdown**: driving `54.26%`, breaks `34.66%`, other idle/layover `11.08%` (sums to 100%).
- **Delay simulation**: lognormal mu=4.5, sigma=0.6, n_sim=200, seed=42 -> spares_p95=`2`, broken_chain_pct=`1.761%`.

## What-If Scenarios (§9.9)

- **depot_closed (`D2`)**: 74 vehicles (+3), deadhead 1651.5 km (+516.2 km), extra cost 959238 USD/yr, legal=True, uses_closed_depot=False.
- **electric (range 220.0 km, charge 60 min)**: 77 vehicles (+6), 34 base chains fit as-is, 37 require charging/re-split, 54 charges inserted, energy_never_negative=True, legal=True.
- **cut_k (k=5)**: 66 vehicles (-5), 41 trips dropped after rescuing 8, rider weight lost 2.454%, legal=True.

## Coverage & New Corridor Screening

- **Served share before**: `66.8%` within `400 m` (source: `proxy`).
- **Suggested corridors**: `1` chosen from `33` candidates (+5 vehicles), reaching `67.7%` total coverage (`gain_per_vehicle=14126.1`, selection `exact_cpsat` status=`OPTIMAL`, optimal_within_candidate_set=`True`).

## Internal Tuning Diagnostics & Operational Matrix

- **Internal tuning diagnostic `score_v1` J = 4.695** (used only to rank solver configs internally, not external validation): fleet_gap=`3.692`, deadhead=`0.777`, robustness=`0.225`, time=`0.0`, gate_penalty=`0.0`.
- **Capacity & Balance**: mean `8.63 h/chain` (IQR `0.41 h`), driving cap use `95.8%`.
- **Cost & CO2 (illustrative, using configurable assumptions)**: operating `31,709,454 USD/yr` (vehicle diff vs chained operator baseline `1,800,000 USD/yr`), CO2 proxy `18105.6 kg/day`.

## Limit Statement

This plan uses **71 vehicles** and is **within 9.23% of the lower bound (65) under the stated rules**. It is not claimed to be optimal. Dollar estimates are illustrative, using configurable assumptions (300,000 USD/vehicle-year, 35 USD/driver-hour, 0.45 USD/km fuel unless customized) and lognormal delay parameters (mu=4.5, sigma=0.6).
