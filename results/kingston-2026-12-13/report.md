# FleetKit Report — kingston-2026-12-13

Feed `kingston`, service date `2026-12-13` (sunday). Config `sha256:07cb98d1e696…`, plan `sha256:710255f35321…`.

**Result: 67 vehicles. Lower bound 53. Within 26.42% of the lower bound under the stated rules (band Fail).**

## Primary Metrics (spec §12.2)

| ID | Metric | Value |
| --- | --- | ---: |
| M1 | Vehicles (chains) | 67 |
| M2 | Operator baseline (distinct block_id) | 58 |
| M3 | Vehicles saved vs baseline | -9 |
| M4 | Lower bound | 53 |
| M5 | Gap % vs lower bound | 26.42% |
| M6 | Deadhead km | 752.6 |
| M7 | Deadhead ratio | 0.064 |
| M8 | Empty minutes | 2485.3 |
| M9 | Legality (rule violations) | 0 |
| M10 | Coverage (uncovered trips) | 0 |
| M11 | Drive balance (stdev/mean) | 0.141 |
| M12 | Spares p95 (under delay) | 2 |
| M13 | Solve time (s) | 1.15 |
| M14 | Graph build time (s) | 0.1 |
| M15 | Peak memory (MB) | 548.3 |
| M16 | Determinism (hash stable) | true |
| M17 | Exact-slice ILP gap % | -78.43% |
| M18 | Rule price stability | verified by T14 (3 identical runs) |
| J | Objective score_v1 | 11.448 |
|  | Trips active / expanded / covered | 1026 / 1026 / 1026 |
|  | In-service km | 11709 |
|  | Broken chains % under delay | 4.44% |
|  | Max chain drive (s) | 32360 |

## Lower Bound Breakdown (§9.7)

- Concurrency sweep: `37` (concurrency-only gap `81.08%`)
- R5 driving-hours floor: `53`
- Uncapped path-cover floor: `52`
- Combined lower bound: `53`

## Rule Price Table (§8.3, F12)

| Rule | Vehicles without rule | Cost (vehicles) | USD per year (stated assumption) |
| --- | ---: | ---: | ---: |
| R2 | 67 | 0 | 0 |
| R3 | 60 | 7 | 2,100,000 |
| R5 | 65 | 2 | 600,000 |
| R7 | 67 | 0 | 0 |
| R8 | 67 | 0 | 0 |

- **R2** costs **0 vehicles**, about **0.00M USD/year**.
- **R3** costs **7 vehicles**, about **2.10M USD/year**.
- **R5** costs **2 vehicles**, about **0.60M USD/year**.
- **R7** costs **0 vehicles**, about **0.00M USD/year**.
- **R8** costs **0 vehicles**, about **0.00M USD/year**.

## Deadhead Model Evidence: 20 Hand-Checkable Pairs (§9.2, P2)

| From trip | To trip | From stop | To stop | km | deadhead_s | gap_s | needed_s | possible |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| 2285347:668095:719154 | 2285209:663582:719154 | S02078 | S02079 | 0.013 | 120 | 660 | 420 | yes |
| 2285486:662370:667198 | 2284583:713788:716676 | S02080 | S02039 | 5.47 | 985 | -600 | 1285 | no |
| 2285481:661641:667198 | 2284797:685832:696282 | S02080 | Smspr1 | 2.239 | 403 | 900 | 703 | yes |
| 2284587:662160:717089 | 2285301:661978:716784 | S02039 | 00832 | 3.662 | 660 | -540 | 960 | no |
| 2284830:678347:716577 | 2285368:664627:719025 | S02081 | S02081 | 0 | 0 | 360 | 300 | yes |
| 2285018:662368:717221 | 2285426:665076:678520 | S02083 | S02083 | 0 | 0 | -600 | 300 | no |
| 2284678:679656:716784 | 2285476:662841:667198 | S02037 | S00426 | 1.089 | 197 | 960 | 497 | yes |
| 2284820:665086:716577 | 2285020:664775:719168 | 09127 | S02083 | 2.805 | 505 | -600 | 805 | no |
| 2284625:679292:719128 | 2285471:663139:667062 | S02037 | S00426 | 1.089 | 197 | 780 | 497 | yes |
| 2284853:661585:718951 | 2285378:718901:718955 | S02039 | 09162 | 13.859 | 2495 | -600 | 2795 | no |
| 2285180:661884:719018 | 2285600:664080:678527 | S02036 | S02040 | 0.088 | 120 | 960 | 420 | yes |
| 2284864:679280:719128 | 2284714:666749:686013 | S02037 | 09127 | 5.153 | 928 | -600 | 1228 | no |
| 2284942:662654:696113 | 2284709:685819:686013 | 00832 | 00150 | 2.007 | 362 | 780 | 662 | yes |
| 2285068:665771:678527 | 2285445:666257:696315 | S02036 | S02083 | 7.455 | 1342 | -480 | 1642 | no |
| 2284599:664333:719168 | 2285458:664195:667198 | S02039 | S00426 | 1.142 | 206 | 900 | 506 | yes |
| 2285133:678195:696315 | 2285291:685648:686013 | S02079 | 00150 | 7.844 | 1412 | -600 | 1712 | no |
| 2285001:664553:669124 | 2285676:678157:696161 | 00728 | 09127 | 1.74 | 314 | 900 | 614 | yes |
| 2284699:685863:685986 | 2285015:664415:696288 | 09127 | S09056 | 3.287 | 592 | -600 | 892 | no |
| 2285590:666818:678527 | 2285233:661652:678496 | Smspr1 | S09227 | 2.866 | 516 | 1080 | 816 | yes |
| 2285171:678302:718951 | 2285123:662733:696315 | S02079 | S09227 | 5.66 | 1019 | -420 | 1319 | no |

## Graph, Solvers, Geometry & Exact ILP Slice

- **Compatibility arcs**: 1026 trips, 221126 pairs examined, 206653 arcs kept in 0.0972s.
- **Flow cross-check (T05)**: `network_simplex`=52 (0.946s), `assignment`=52 (0.1271s), agree=True.
- **Repair (`split_first_break`)**: 74 splits created, 59 merges/eliminations, 16 splits remaining; by rule: `{'R2': 3, 'R4': 13, 'R5': 3}`.
- **Geometry check (50 trips)**: shape vs stop haversine mean `11.675%` (max `20.357%`); shape_dist vs shape haversine mean `0.26%`.
- **Frequencies**: 0 templates -> 0 expanded trips (expected 0).
- **Exact OR-Tools CP-SAT slice (F11 / T06)**: 197 trips (routes `['701', '702']`), status `FEASIBLE`, repaired=11, ilp_vehicles=51, ilp_bound=9, gap=-78.43% (21.752s).

## Utilisation & Robustness (F13, F17)

- **Time breakdown**: driving `53.62%`, breaks `22.64%`, other idle/layover `23.74%` (sums to 100%).
- **Delay simulation**: lognormal mu=4.5, sigma=0.6, n_sim=200, seed=42 -> spares_p95=`2`, broken_chain_pct=`4.44%`.

## What-If Scenarios (§9.9)

- **depot_closed (`D1`)**: 68 vehicles (+1), deadhead 1059.9 km (+307.3 km), extra cost 335264 USD/yr, legal=True, uses_closed_depot=False.
- **electric (range 220.0 km, charge 60 min)**: 68 vehicles (+1), 61 base chains fit as-is, 6 require charging/re-split, 41 charges inserted, energy_never_negative=True, legal=True.
- **cut_k (k=5)**: 62 vehicles (-5), 21 trips dropped after rescuing 43, rider weight lost 1.896%, legal=True.

## Limit Statement

This plan uses **67 vehicles** and is **within 26.42% of the lower bound (53) under the stated rules**. It is not claimed to be optimal. Cost inputs (300,000 USD/vehicle-year, 35 USD/driver-hour, 0.45 USD/km fuel) and the lognormal delay parameters (mu=4.5, sigma=0.6) are stated assumptions.
