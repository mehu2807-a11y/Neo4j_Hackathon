# FleetKit Report — madison-2026-12-13

Feed `madison`, service date `2026-12-13` (sunday). Config `sha256:e02f6762cf1e…`, plan `sha256:19968f48bc09…`.

**Result: 100 vehicles. Lower bound 69. Within 44.93% of the lower bound under the stated rules (internal diagnostic band Fail).**

## Honest Baseline Comparison

| Method | Vehicles | Notes |
| --- | ---: | --- |
| Proven lower bound (M4) | 69 | Mathematical floor (concurrency + R5/R6/R3/transfer MCF + cover) |
| FleetKit optimized fleet (M1) | **100** | Legal R1-R12 schedule across all trips |
| Operator chained blocks (`operator_vehicles`) | 112 | Chaining 62 published run groups (`block_id`) under same rules |
| Simple greedy R4 pack | 117 | Chronological first-fit greedy baseline |

Note on published `block_id` count (`62`) vs FleetKit fleet (`100`): the raw GTFS `block_id` run groups omit mid-shift breaks, 9h daily driving caps, and depot deadheads; chaining those published groups legally under R1–R12 requires **`112` vehicles**, versus **`100`** for FleetKit.

## Primary Metrics (spec §12.2)

| ID | Metric | Value |
| --- | --- | ---: |
| M1 | Vehicles (chains) | 100 |
| M2 | Published run groups (distinct block_id) | 62 |
| M2b | Operator vehicles (published blocks chained) | 112 |
| M3 | Vehicles saved vs chained operator baseline | 12 |
| M4 | Lower bound | 69 |
| M5 | Gap % vs lower bound | 44.93% |
| M6 | Deadhead km | 1537.7 |
| M7 | Deadhead ratio | 0.105 |
| M8 | Empty minutes | 4870.4 |
| M9 | Legality (rule violations) | 0 |
| M10 | Coverage (uncovered trips) | 0 |
| M11 | Drive balance (stdev/mean) | 0.232 |
| M12 | Spares p95 (under delay) | 1 |
| M13 | Solve time (s) | 23.12 |
| M14 | Graph build time (s) | 1.76 |
| M15 | Peak memory (MB) | 1234.2 |
| M16 | Determinism (hash stable) | true |
| M17 | Exact-slice ILP gap % | 0% |
| M18 | Rule price stability | verified by T14 (3 identical runs) |
| J | Internal tuning objective (score_v1) | 19.104 |
|  | Trips active / expanded / covered | 819 / 819 / 819 |
|  | In-service km | 14608.7 |
|  | Broken chains % under delay | 0.125% |
|  | Max chain drive (s) | 32345 |

## Lower Bound Breakdown (§9.7)

- Concurrency sweep: `38` (concurrency-only gap `163.16%`)
- R5 driving-hours floor: `66`
- Uncapped path-cover floor: `54`
- Combined lower bound: `69`

## Rule Price Table (§8.3, F12)

| Rule | Vehicles without rule | Cost (vehicles) | USD/year (illustrative, using configurable assumptions) |
| --- | ---: | ---: | ---: |
| R2 | 95 | 5 | 1,500,000 |
| R3 | 96 | 4 | 1,200,000 |
| R5 | 100 | 0 | 0 |
| R7 | 98 | 2 | 600,000 |
| R8 | 98 | 2 | 600,000 |
| R10 | 73 | 27 | 8,100,000 |
| R11 | 96 | 4 | 1,200,000 |

- **R2** costs **5 vehicles**, about **1.50M USD/year** (illustrative, using configurable assumptions).
- **R3** costs **4 vehicles**, about **1.20M USD/year** (illustrative, using configurable assumptions).
- **R5** costs **0 vehicles**, about **0.00M USD/year** (illustrative, using configurable assumptions).
- **R7** costs **2 vehicles**, about **0.60M USD/year** (illustrative, using configurable assumptions).
- **R8** costs **2 vehicles**, about **0.60M USD/year** (illustrative, using configurable assumptions).
- **R10** costs **27 vehicles**, about **8.10M USD/year** (illustrative, using configurable assumptions).
- **R11** costs **4 vehicles**, about **1.20M USD/year** (illustrative, using configurable assumptions).

## Deadhead Model Evidence: 20 Hand-Checkable Pairs (§9.2, P2)

| From trip | To trip | From stop | To stop | km | deadhead_s | gap_s | needed_s | possible |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| 5171010 | 5874010 | 3003 | 1272 | 2.285 | 412 | 1560 | 1012 | yes |
| 6398010 | 4839010 | 2579 | 2216 | 17.798 | 3204 | -600 | 3804 | no |
| 4557010 | 1701010 | 2989 | 2473 | 3.661 | 659 | 1620 | 1259 | yes |
| 897010 | 4756010 | 2099 | 2989 | 11.513 | 2073 | -540 | 2673 | no |
| 4786010 | 1438010 | 2991 | 2991 | 0 | 0 | 660 | 600 | yes |
| 1519010 | 241010 | 2893 | 2819 | 20.436 | 3679 | -360 | 4279 | no |
| 647010 | 6150010 | 2216 | 2653 | 0.027 | 120 | 1140 | 720 | yes |
| 1820010 | 1499010 | 2892 | 862 | 8.325 | 1499 | -540 | 2099 | no |
| 5027010 | 4502010 | 730 | 650 | 0.028 | 120 | 1020 | 720 | yes |
| 4606010 | 970010 | 2579 | 2893 | 1.702 | 307 | -600 | 907 | no |
| 6411010 | 3395010 | 2623 | 2642 | 0.072 | 120 | 720 | 720 | yes |
| 1203010 | 287010 | 2473 | 2892 | 10.365 | 1866 | -540 | 2466 | no |
| 5960010 | 616010 | 2511 | 2511 | 0 | 0 | 600 | 600 | yes |
| 3959010 | 1207010 | 2893 | 2892 | 0.001 | 1 | -420 | 601 | no |
| 4551010 | 6449010 | 2989 | 1 | 4.027 | 725 | 1560 | 1325 | yes |
| 5505010 | 6314010 | 2989 | 2653 | 12.07 | 2173 | -480 | 2773 | no |
| 5532010 | 2921010 | 2653 | 2834 | 2.86 | 515 | 1740 | 1115 | yes |
| 474010 | 1515010 | 2892 | 2893 | 0.001 | 1 | -600 | 601 | no |
| 3868010 | 4677010 | 1 | 2301 | 0.021 | 120 | 1140 | 720 | yes |
| 3132010 | 3941010 | 18 | 1 | 1.398 | 252 | -540 | 852 | no |

## Graph, Solvers, Geometry & Exact ILP Slice

- **Compatibility arcs**: 819 trips, 26519 pairs examined, 26519 arcs kept in 0.9791s.
- **Flow cross-check (T05)**: `network_simplex`=55 (0.0628s), `assignment`=55 (0.0186s), agree=True.
- **Repair (`split_first_break`)**: 110 splits created, 65 merges/eliminations, 14 splits remaining; by rule: `{'R10': 2, 'R4': 13}`.
- **Geometry check (50 trips)**: shape vs stop haversine mean `6.234%` (max `14.066%`); shape_dist vs shape haversine mean `2.525%` (max `5.879%`, within 10% tolerance=`True`).
- **Frequencies**: 0 templates -> 0 expanded trips (expected 0).
- **Exact OR-Tools CP-SAT slice (F11 / T06)**: 180 trips (routes `['A', 'B']`), status `FEASIBLE`, repaired=28, ilp_vehicles=28, ilp_bound=16, gap=0.0% (66.699s).

### Exact CP-SAT slice checks (gap = heuristic vs CP-SAT proven bound on that slice)

| Slice | Trips | Share of day | Hinted with plan | Status | Heuristic | CP-SAT | CP-SAT bound | Gap to bound | Seconds |
| --- | ---: | ---: | :---: | --- | ---: | ---: | ---: | ---: | ---: |
| `dense_largest_routes` | 180 | 22.0% | yes | FEASIBLE | 28 | 28 | 16 | 75.0% | 66.699 |
| `random_10pct_seed42` | 82 | 10.0% | no | FEASIBLE | 19 | 21 | 10 | 90.0% | 34.127 |
| `worst_deadhead_routes` | 164 | 20.0% | no | FEASIBLE | 32 | 36 | 20 | 60.0% | 57.763 |

- Exact CP-SAT checks cover 3 slices (426 trip-slots, up to 22.0% of the day each); the whole-day statement rests on the lower bound: the plan uses 100 vehicles, at most 44.93% above LB 69 under R1-R12. No slice result proves the whole plan.

## Utilisation & Robustness (F13, F17)

- **Time breakdown**: driving `57.09%`, breaks `27.98%`, other idle/layover `14.93%` (sums to 100%).
- **Delay simulation**: lognormal mu=4.5, sigma=0.6, n_sim=200, seed=42 -> spares_p95=`1`, broken_chain_pct=`0.125%`.

## What-If Scenarios (§9.9)

- **depot_closed (`D2`)**: 102 vehicles (+2), deadhead 2514.5 km (+976.8 km), extra cost 712092 USD/yr, legal=True, uses_closed_depot=False.
- **electric (range 220.0 km, charge 60 min)**: 100 vehicles (+0), 91 base chains fit as-is, 9 require charging/re-split, 27 charges inserted, energy_never_negative=True, legal=True.
- **cut_k (k=5)**: 95 vehicles (-5), 21 trips dropped after rescuing 13, rider weight lost 0.844%, legal=True.

## Coverage & New Corridor Screening

- **Served share before**: `58.8%` within `400 m` (source: `population`).
- **Suggested corridors**: `1` chosen from `29` candidates (+5 vehicles), reaching `59.4%` total coverage (`gain_per_vehicle=591.0`, selection `exact_cpsat` status=`OPTIMAL`, optimal_within_candidate_set=`True`).

## Internal Tuning Diagnostics & Operational Matrix

- **Internal tuning diagnostic `score_v1` J = 19.104** (used only to rank solver configs internally, not external validation): fleet_gap=`17.971`, deadhead=`1.053`, robustness=`0.08`, time=`0.0`, gate_penalty=`0.0`.
- **Capacity & Balance**: mean `6.34 h/chain` (IQR `2.46 h`), driving cap use `70.5%`.
- **Cost & CO2 (illustrative, using configurable assumptions)**: operating `40,752,553 USD/yr` (vehicle diff vs chained operator baseline `3,600,000 USD/yr`), CO2 proxy `18568.3 kg/day`.

## Limit Statement

This plan uses **100 vehicles** and is **within 44.93% of the lower bound (69) under the stated rules**. It is not claimed to be optimal. Dollar estimates are illustrative, using configurable assumptions (300,000 USD/vehicle-year, 35 USD/driver-hour, 0.45 USD/km fuel unless customized) and lognormal delay parameters (mu=4.5, sigma=0.6).
