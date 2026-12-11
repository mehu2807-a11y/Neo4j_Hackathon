# FleetKit Report — kingston-2026-12-10

Feed `kingston`, service date `2026-12-10` (weekday). Config `sha256:e02f6762cf1e…`, plan `sha256:e44bb61aa856…`.

**Result: 134 vehicles. Lower bound 88. Within 52.27% of the lower bound under the stated rules (internal diagnostic band Fail).**

## Honest Baseline Comparison

| Method | Vehicles | Notes |
| --- | ---: | --- |
| Proven lower bound (M4) | 88 | Mathematical floor (concurrency + R5/R6/R3/transfer MCF + cover) |
| FleetKit optimized fleet (M1) | **134** | Legal R1-R12 schedule across all trips |
| Operator chained blocks (`operator_vehicles`) | 192 | Chaining 103 published run groups (`block_id`) under same rules |
| Simple greedy R4 pack | 210 | Chronological first-fit greedy baseline |

Note on published `block_id` count (`103`) vs FleetKit fleet (`134`): the raw GTFS `block_id` run groups omit mid-shift breaks, 9h daily driving caps, and depot deadheads; chaining those published groups legally under R1–R12 requires **`192` vehicles**, versus **`134`** for FleetKit.

## Primary Metrics (spec §12.2)

| ID | Metric | Value |
| --- | --- | ---: |
| M1 | Vehicles (chains) | 134 |
| M2 | Published run groups (distinct block_id) | 103 |
| M2b | Operator vehicles (published blocks chained) | 192 |
| M3 | Vehicles saved vs chained operator baseline | 58 |
| M4 | Lower bound | 88 |
| M5 | Gap % vs lower bound | 52.27% |
| M6 | Deadhead km | 1533.8 |
| M7 | Deadhead ratio | 0.087 |
| M8 | Empty minutes | 5551.2 |
| M9 | Legality (rule violations) | 0 |
| M10 | Coverage (uncovered trips) | 0 |
| M11 | Drive balance (stdev/mean) | 0.21 |
| M12 | Spares p95 (under delay) | 1 |
| M13 | Solve time (s) | 86.56 |
| M14 | Graph build time (s) | 8.95 |
| M15 | Peak memory (MB) | 1057.4 |
| M16 | Determinism (hash stable) | true |
| M17 | Exact-slice ILP gap % | 0% |
| M18 | Rule price stability | verified by T14 (3 identical runs) |
| J | Internal tuning objective (score_v1) | 25.358 |
|  | Trips active / expanded / covered | 1485 / 1485 / 1485 |
|  | In-service km | 17646.1 |
|  | Broken chains % under delay | 0.187% |
|  | Max chain drive (s) | 31376 |

## Lower Bound Breakdown (§9.7)

- Concurrency sweep: `58` (concurrency-only gap `131.03%`)
- R5 driving-hours floor: `86`
- Uncapped path-cover floor: `86`
- Combined lower bound: `88`

## Rule Price Table (§8.3, F12)

| Rule | Vehicles without rule | Cost (vehicles) | USD/year (illustrative, using configurable assumptions) |
| --- | ---: | ---: | ---: |
| R2 | 132 | 2 | 600,000 |
| R3 | 134 | 0 | 0 |
| R5 | 134 | 0 | 0 |
| R7 | 134 | 0 | 0 |
| R8 | 134 | 0 | 0 |
| R10 | 94 | 40 | 12,000,000 |
| R11 | 122 | 12 | 3,600,000 |

- **R2** costs **2 vehicles**, about **0.60M USD/year** (illustrative, using configurable assumptions).
- **R3** costs **0 vehicles**, about **0.00M USD/year** (illustrative, using configurable assumptions).
- **R5** costs **0 vehicles**, about **0.00M USD/year** (illustrative, using configurable assumptions).
- **R7** costs **0 vehicles**, about **0.00M USD/year** (illustrative, using configurable assumptions).
- **R8** costs **0 vehicles**, about **0.00M USD/year** (illustrative, using configurable assumptions).
- **R10** costs **40 vehicles**, about **12.00M USD/year** (illustrative, using configurable assumptions).
- **R11** costs **12 vehicles**, about **3.60M USD/year** (illustrative, using configurable assumptions).

## Deadhead Model Evidence: 20 Hand-Checkable Pairs (§9.2, P2)

| From trip | To trip | From stop | To stop | km | deadhead_s | gap_s | needed_s | possible |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| 2404869:709202:716891 | 2405145:710969:719116 | S02078 | S02078 | 0 | 0 | 960 | 600 | yes |
| 2405217:711284:716773 | 2404825:710706:716863 | S02078 | 00814 | 10.759 | 1937 | -540 | 2537 | no |
| 2404875:707445:717199 | 2405601:710095:717068 | S09056 | 00728 | 2.2 | 397 | 1020 | 997 | yes |
| 2404517:715900:716993 | 2404518:714614:716617 | S02079 | S02036 | 7.433 | 1338 | -600 | 1938 | no |
| 2404878:711592:717180 | 2404764:708095:716786 | S09056 | S02039 | 3.614 | 651 | 1320 | 1251 | yes |
| 2404764:708095:716786 | 2404754:715297:716717 | S02070 | S02080 | 8.367 | 1506 | -540 | 2106 | no |
| 2404379:709822:719000 | 2404884:709862:716993 | S09037 | S02070 | 3.469 | 625 | 1260 | 1225 | yes |
| 2405012:708863:718961 | 2404758:709173:716786 | S02039 | S02080 | 5.47 | 985 | -600 | 1585 | no |
| 2404614:709066:716718 | 2404713:708297:716805 | S02040 | S02035 | 0.107 | 120 | 1080 | 720 | yes |
| 2404537:715025:716769 | 2405587:711863:717180 | S02079 | 00728 | 4.238 | 763 | -600 | 1363 | no |
| 2404347:715551:716873 | 2404348:716073:719137 | 09127 | S02084 | 2.813 | 507 | 1140 | 1107 | yes |
| 2405188:709520:716913 | 2405077:715825:719135 | S02037 | S02039 | 0.053 | 120 | -600 | 720 | no |
| 2404643:710871:716805 | 2404922:709962:716769 | Smspr1 | S09056 | 2.672 | 481 | 1380 | 1081 | yes |
| 2404790:714006:717068 | 2404834:711339:716663 | S02070 | S00426 | 2.524 | 455 | -600 | 1055 | no |
| 2405311:712718:717046 | 2405309:708925:716973 | S02036 | S02040 | 0.088 | 120 | 900 | 720 | yes |
| 2405090:714418:717040 | 2405626:714048:716908 | S02077 | S00426 | 7.054 | 1270 | -540 | 1870 | no |
| 2404557:709299:717082 | 2405207:712738:717006 | S02079 | S02078 | 0.013 | 120 | 840 | 720 | yes |
| 2404675:711845:717012 | 2404209:711817:716987 | S02036 | S02083 | 7.455 | 1342 | -480 | 1942 | no |
| 2405135:712618:719182 | 2405628:711848:716786 | S02037 | S00426 | 1.089 | 197 | 1260 | 797 | yes |
| 2404315:712210:717096 | 2404699:709476:716759 | Smspr1 | S09227 | 2.866 | 516 | -600 | 1116 | no |

## Graph, Solvers, Geometry & Exact ILP Slice

- **Compatibility arcs**: 1485 trips, 405550 pairs examined, 405550 arcs kept in 8.3863s.
- **Flow cross-check (T05)**: `network_simplex`=86 (0.8409s), `assignment`=86 (0.0697s), agree=True.
- **Repair (`split_first_break`)**: 130 splits created, 82 merges/eliminations, 17 splits remaining; by rule: `{'R10': 7, 'R4': 11}`.
- **Geometry check (50 trips)**: shape vs stop haversine mean `13.235%` (max `13.511%`); shape_dist vs shape haversine mean `1.39%` (max `1.551%`, within 10% tolerance=`True`).
- **Frequencies**: 0 templates -> 0 expanded trips (expected 0).
- **Exact OR-Tools CP-SAT slice (F11 / T06)**: 192 trips (routes `['501', '7']`), status `FEASIBLE`, repaired=20, ilp_vehicles=20, ilp_bound=14, gap=0.0% (84.835s).

### Exact CP-SAT slice checks (gap = heuristic vs CP-SAT proven bound on that slice)

| Slice | Trips | Share of day | Hinted with plan | Status | Heuristic | CP-SAT | CP-SAT bound | Gap to bound | Seconds |
| --- | ---: | ---: | :---: | --- | ---: | ---: | ---: | ---: | ---: |
| `dense_largest_routes` | 192 | 12.9% | yes | FEASIBLE | 20 | 20 | 14 | 42.86% | 84.835 |
| `random_10pct_seed42` | 148 | 10.0% | no | UNKNOWN | 23 | 23 | 15 | 53.33% | 56.053 |
| `worst_deadhead_routes` | 132 | 8.9% | no | UNKNOWN | 17 | 17 | 11 | 54.55% | 53.985 |

- Exact CP-SAT checks cover 3 slices (472 trip-slots, up to 12.9% of the day each); the whole-day statement rests on the lower bound: the plan uses 134 vehicles, at most 52.27% above LB 88 under R1-R12. No slice result proves the whole plan.

## Utilisation & Robustness (F13, F17)

- **Time breakdown**: driving `52.05%`, breaks `29.45%`, other idle/layover `18.5%` (sums to 100%).
- **Delay simulation**: lognormal mu=4.5, sigma=0.6, n_sim=200, seed=42 -> spares_p95=`1`, broken_chain_pct=`0.187%`.

## What-If Scenarios (§9.9)

- **depot_closed (`D1`)**: 135 vehicles (+1), deadhead 2330.2 km (+796.4 km), extra cost 391386 USD/yr, legal=True, uses_closed_depot=False.
- **electric (range 220.0 km, charge 60 min)**: 134 vehicles (+0), 132 base chains fit as-is, 2 require charging/re-split, 36 charges inserted, energy_never_negative=True, legal=True.
- **cut_k (k=5)**: 129 vehicles (-5), 18 trips dropped after rescuing 20, rider weight lost 0.414%, legal=True.

## Coverage & New Corridor Screening

- **Served share before**: `81.0%` within `400 m` (source: `proxy`).
- **Suggested corridors**: `1` chosen from `27` candidates (+5 vehicles), reaching `82.6%` total coverage (`gain_per_vehicle=11109.18`, selection `exact_cpsat` status=`OPTIMAL`, optimal_within_candidate_set=`True`).

## Internal Tuning Diagnostics & Operational Matrix

- **Internal tuning diagnostic `score_v1` J = 25.358** (used only to rank solver configs internally, not external validation): fleet_gap=`20.909`, deadhead=`0.869`, robustness=`0.06`, time=`3.52`, gate_penalty=`0.0`.
- **Capacity & Balance**: mean `6.24 h/chain` (IQR `1.88 h`), driving cap use `69.4%`.
- **Cost & CO2 (illustrative, using configurable assumptions)**: operating `54,039,391 USD/yr` (vehicle diff vs chained operator baseline `17,400,000 USD/yr`), CO2 proxy `22056.8 kg/day`.

## Limit Statement

This plan uses **134 vehicles** and is **within 52.27% of the lower bound (88) under the stated rules**. It is not claimed to be optimal. Dollar estimates are illustrative, using configurable assumptions (300,000 USD/vehicle-year, 35 USD/driver-hour, 0.45 USD/km fuel unless customized) and lognormal delay parameters (mu=4.5, sigma=0.6).
