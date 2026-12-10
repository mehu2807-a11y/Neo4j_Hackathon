# FleetKit Report — kingston-2026-12-10

Feed `kingston`, service date `2026-12-10` (weekday). Config `sha256:d236577854bb…`, plan `sha256:3032b604912f…`.

**Result: 91 vehicles. Lower bound 85. Within 7.06% of the lower bound under the stated rules (internal diagnostic band B).**

## Honest Baseline Comparison

| Method | Vehicles | Notes |
| --- | ---: | --- |
| Proven lower bound (M4) | 85 | Mathematical floor (concurrency + R5/R6/R3/transfer MCF + cover) |
| FleetKit optimized fleet (M1) | **91** | Legal R1-R8 schedule across all trips |
| Operator chained blocks (`operator_vehicles`) | 178 | Chaining 103 published run groups (`block_id`) under same rules |
| Simple greedy R4 pack | 164 | Chronological first-fit greedy baseline |

## Primary Metrics (spec §12.2)

| ID | Metric | Value |
| --- | --- | ---: |
| M1 | Vehicles (chains) | 91 |
| M2 | Published run groups (distinct block_id) | 103 |
| M2b | Operator vehicles (published blocks chained) | 178 |
| M3 | Vehicles saved vs chained operator baseline | 87 |
| M4 | Lower bound | 85 |
| M5 | Gap % vs lower bound | 7.06% |
| M6 | Deadhead km | 781.1 |
| M7 | Deadhead ratio | 0.044 |
| M8 | Empty minutes | 2621.8 |
| M9 | Legality (rule violations) | 0 |
| M10 | Coverage (uncovered trips) | 0 |
| M11 | Drive balance (stdev/mean) | 0.037 |
| M12 | Spares p95 (under delay) | 2 |
| M13 | Solve time (s) | 39.4 |
| M14 | Graph build time (s) | 0.11 |
| M15 | Peak memory (MB) | 663.2 |
| M16 | Determinism (hash stable) | true |
| M17 | Exact-slice ILP gap % | 0% |
| M18 | Rule price stability | verified by T14 (3 identical runs) |
| J | Internal tuning objective (score_v1) | 5.476 |
|  | Trips active / expanded / covered | 1485 / 1485 / 1485 |
|  | In-service km | 17646.1 |
|  | Broken chains % under delay | 3.022% |
|  | Max chain drive (s) | 32384 |

## Lower Bound Breakdown (§9.7)

- Concurrency sweep: `58` (concurrency-only gap `56.9%`)
- R5 driving-hours floor: `85`
- Uncapped path-cover floor: `79`
- Combined lower bound: `85`

## Rule Price Table (§8.3, F12)

| Rule | Vehicles without rule | Cost (vehicles) | USD/year (illustrative, using configurable assumptions) |
| --- | ---: | ---: | ---: |
| R2 | 90 | 1 | 300,000 |
| R3 | 90 | 1 | 300,000 |
| R5 | 87 | 4 | 1,200,000 |
| R7 | 91 | 0 | 0 |
| R8 | 91 | 0 | 0 |

- **R2** costs **1 vehicles**, about **0.30M USD/year** (illustrative, using configurable assumptions).
- **R3** costs **1 vehicles**, about **0.30M USD/year** (illustrative, using configurable assumptions).
- **R5** costs **4 vehicles**, about **1.20M USD/year** (illustrative, using configurable assumptions).
- **R7** costs **0 vehicles**, about **0.00M USD/year** (illustrative, using configurable assumptions).
- **R8** costs **0 vehicles**, about **0.00M USD/year** (illustrative, using configurable assumptions).

## Deadhead Model Evidence: 20 Hand-Checkable Pairs (§9.2, P2)

| From trip | To trip | From stop | To stop | km | deadhead_s | gap_s | needed_s | possible |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| 2404869:709202:716891 | 2405145:710969:719116 | S02078 | S02078 | 0 | 0 | 960 | 300 | yes |
| 2405217:711284:716773 | 2404825:710706:716863 | S02078 | 00814 | 10.759 | 1937 | -540 | 2237 | no |
| 2404875:707445:717199 | 2404966:714995:717207 | S09056 | 00832 | 0.053 | 120 | 420 | 420 | yes |
| 2404517:715900:716993 | 2404518:714614:716617 | S02079 | S02036 | 7.433 | 1338 | -600 | 1638 | no |
| 2404878:711592:717180 | 2404969:716329:719000 | S09056 | 00832 | 0.053 | 120 | 540 | 420 | yes |
| 2404764:708095:716786 | 2404754:715297:716717 | S02070 | S02080 | 8.367 | 1506 | -540 | 1806 | no |
| 2404379:709822:719000 | 2405569:708349:717006 | S09037 | S02085 | 4.02 | 724 | 1140 | 1024 | yes |
| 2405012:708863:718961 | 2404758:709173:716786 | S02039 | S02080 | 5.47 | 985 | -600 | 1285 | no |
| 2404614:709066:716718 | 2404637:711464:716718 | S02040 | S02040 | 0 | 0 | 480 | 300 | yes |
| 2404537:715025:716769 | 2405587:711863:717180 | S02079 | 00728 | 4.238 | 763 | -600 | 1063 | no |
| 2404347:715551:716873 | 2405020:712350:717046 | 09127 | S02077 | 2.75 | 495 | 840 | 795 | yes |
| 2405188:709520:716913 | 2405077:715825:719135 | S02037 | S02039 | 0.053 | 120 | -600 | 420 | no |
| 2404643:710871:716805 | 2404669:710673:716805 | Smspr1 | Smspr1 | 0 | 0 | 360 | 300 | yes |
| 2404790:714006:717068 | 2404834:711339:716663 | S02070 | S00426 | 2.524 | 455 | -600 | 755 | no |
| 2405311:712718:717046 | 2405088:708655:716805 | S02036 | S02039 | 0.08 | 120 | 480 | 420 | yes |
| 2405090:714418:717040 | 2405626:714048:716908 | S02077 | S00426 | 7.054 | 1270 | -540 | 1570 | no |
| 2404557:709299:717082 | 2405478:714168:717207 | S02079 | S02083 | 0.03 | 120 | 540 | 420 | yes |
| 2404675:711845:717012 | 2404209:711817:716987 | S02036 | S02083 | 7.455 | 1342 | -480 | 1642 | no |
| 2405135:712618:719182 | 2404655:707117:717308 | S02037 | S02040 | 0.053 | 120 | 660 | 420 | yes |
| 2404315:712210:717096 | 2404699:709476:716759 | Smspr1 | S09227 | 2.866 | 516 | -600 | 816 | no |

## Graph, Solvers, Geometry & Exact ILP Slice

- **Compatibility arcs**: 1485 trips, 440160 pairs examined, 408294 arcs kept in 0.1041s.
- **Flow cross-check (T05)**: `network_simplex`=79 (1.019s), `assignment`=79 (0.096s), agree=True.
- **Repair (`split_first_break`)**: 119 splits created, 107 merges/eliminations, 1 splits remaining; by rule: `{'R4': 1}`.
- **Geometry check (50 trips)**: shape vs stop haversine mean `13.235%` (max `13.511%`); shape_dist vs shape haversine mean `1.39%` (max `1.551%`, within 10% tolerance=`True`).
- **Frequencies**: 0 templates -> 0 expanded trips (expected 0).
- **Exact OR-Tools CP-SAT slice (F11 / T06)**: 192 trips (routes `['501', '7']`), status `OPTIMAL`, repaired=13, ilp_vehicles=13, ilp_bound=13, gap=0.0% (8.638s).

## Utilisation & Robustness (F13, F17)

- **Time breakdown**: driving `51.95%`, breaks `29.72%`, other idle/layover `18.33%` (sums to 100%).
- **Delay simulation**: lognormal mu=4.5, sigma=0.6, n_sim=200, seed=42 -> spares_p95=`2`, broken_chain_pct=`3.022%`.

## What-If Scenarios (§9.9)

- **depot_closed (`D1`)**: 93 vehicles (+2), deadhead 1272.6 km (+491.4 km), extra cost 656393 USD/yr, legal=True, uses_closed_depot=False.
- **electric (range 220.0 km, charge 60 min)**: 93 vehicles (+2), 67 base chains fit as-is, 24 require charging/re-split, 33 charges inserted, energy_never_negative=True, legal=True.
- **cut_k (k=5)**: 86 vehicles (-5), 69 trips dropped after rescuing 11, rider weight lost 3.116%, legal=True.

## Coverage & New Corridor Screening

- **Served share before**: `81.0%` within `400 m` (source: `proxy`).
- **Suggested corridors**: `1` chosen from `27` candidates (+3 vehicles), reaching `82.4%` total coverage (`gain_per_vehicle=16382.53`, selection method `density_greedy` — no worst-case approximation guarantee claimed under knapsack vehicle budgets).

## Internal Tuning Diagnostics & Operational Matrix

- **Internal tuning diagnostic `score_v1` J = 5.476** (used only to rank solver configs internally, not external validation): fleet_gap=`2.824`, deadhead=`0.443`, robustness=`0.176`, time=`2.034`, gate_penalty=`0.0`.
- **Capacity & Balance**: mean `8.66 h/chain` (IQR `0.37 h`), driving cap use `96.2%`.
- **Cost & CO2 (illustrative, using configurable assumptions)**: operating `40,392,048 USD/yr` (vehicle diff vs chained operator baseline `26,100,000 USD/yr`), CO2 proxy `21191.3 kg/day`.

## Limit Statement

This plan uses **91 vehicles** and is **within 7.06% of the lower bound (85) under the stated rules**. It is not claimed to be optimal. Dollar estimates are illustrative, using configurable assumptions (300,000 USD/vehicle-year, 35 USD/driver-hour, 0.45 USD/km fuel unless customized) and lognormal delay parameters (mu=4.5, sigma=0.6).
