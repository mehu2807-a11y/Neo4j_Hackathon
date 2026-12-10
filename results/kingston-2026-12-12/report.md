# FleetKit Report — kingston-2026-12-12

Feed `kingston`, service date `2026-12-12` (saturday). Config `sha256:07cb98d1e696…`, plan `sha256:8bbdabac068d…`.

**Result: 86 vehicles. Lower bound 67. Within 28.36% of the lower bound under the stated rules (band Fail).**

## Primary Metrics (spec §12.2)

| ID | Metric | Value |
| --- | --- | ---: |
| M1 | Vehicles (chains) | 86 |
| M2 | Operator baseline (distinct block_id) | 66 |
| M3 | Vehicles saved vs baseline | -20 |
| M4 | Lower bound | 67 |
| M5 | Gap % vs lower bound | 28.36% |
| M6 | Deadhead km | 1177.1 |
| M7 | Deadhead ratio | 0.081 |
| M8 | Empty minutes | 3763.8 |
| M9 | Legality (rule violations) | 0 |
| M10 | Coverage (uncovered trips) | 0 |
| M11 | Drive balance (stdev/mean) | 0.126 |
| M12 | Spares p95 (under delay) | 2 |
| M13 | Solve time (s) | 1.47 |
| M14 | Graph build time (s) | 0.13 |
| M15 | Peak memory (MB) | 548.3 |
| M16 | Determinism (hash stable) | true |
| M17 | Exact-slice ILP gap % | -53.85% |
| M18 | Rule price stability | verified by T14 (3 identical runs) |
| J | Objective score_v1 | 12.337 |
|  | Trips active / expanded / covered | 1228 / 1228 / 1228 |
|  | In-service km | 14570.9 |
|  | Broken chains % under delay | 2.727% |
|  | Max chain drive (s) | 32332 |

## Lower Bound Breakdown (§9.7)

- Concurrency sweep: `43` (concurrency-only gap `100.0%`)
- R5 driving-hours floor: `67`
- Uncapped path-cover floor: `61`
- Combined lower bound: `67`

## Rule Price Table (§8.3, F12)

| Rule | Vehicles without rule | Cost (vehicles) | USD per year (stated assumption) |
| --- | ---: | ---: | ---: |
| R2 | 84 | 2 | 600,000 |
| R3 | 80 | 6 | 1,800,000 |
| R5 | 82 | 4 | 1,200,000 |
| R7 | 86 | 0 | 0 |
| R8 | 85 | 1 | 300,000 |

- **R2** costs **2 vehicles**, about **0.60M USD/year**.
- **R3** costs **6 vehicles**, about **1.80M USD/year**.
- **R5** costs **4 vehicles**, about **1.20M USD/year**.
- **R7** costs **0 vehicles**, about **0.00M USD/year**.
- **R8** costs **1 vehicles**, about **0.30M USD/year**.

## Deadhead Model Evidence: 20 Hand-Checkable Pairs (§9.2, P2)

| From trip | To trip | From stop | To stop | km | deadhead_s | gap_s | needed_s | possible |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| 2283119:661590:717106 | 2282176:662614:716651 | S02070 | S00503 | 2.153 | 388 | 1200 | 688 | yes |
| 2282559:665739:716829 | 2282083:664978:678502 | S02039 | S09227 | 4.005 | 721 | -600 | 1021 | no |
| 2282970:665514:667308 | 2282149:694650:716658 | S02080 | Smspr1 | 2.239 | 403 | 780 | 703 | yes |
| 2282674:718788:719080 | 2282868:663743:716861 | S02084 | S02083 | 0.013 | 120 | -540 | 420 | no |
| 2282855:665446:678423 | 2282161:685872:716651 | Smspr1 | Smspr1 | 0 | 0 | 300 | 300 | yes |
| 2282966:663427:667143 | 2282787:666243:679930 | S02080 | S02040 | 5.482 | 987 | -600 | 1287 | no |
| 2282745:662523:678501 | 2282975:665409:667308 | S02040 | S00426 | 1.135 | 205 | 720 | 505 | yes |
| 2282205:678244:719195 | 2282858:663616:678498 | S02081 | S02083 | 0.018 | 120 | -540 | 420 | no |
| 2282457:663587:678501 | 2282840:665645:678501 | S02083 | S02079 | 0.03 | 120 | 600 | 420 | yes |
| 2282595:677596:717106 | 2282744:662838:679838 | S02078 | Smspr1 | 8.383 | 1509 | -600 | 1809 | no |
| 2282829:663746:719081 | 2282978:661898:667308 | S02036 | S00426 | 1.069 | 193 | 720 | 493 | yes |
| 2281968:663681:716651 | 2282792:678290:719059 | S09149 | S02036 | 3.642 | 656 | -600 | 956 | no |
| 2282876:662742:678460 | 2282857:663754:678498 | S02083 | S02083 | 0 | 0 | 420 | 300 | yes |
| 2281892:679536:719095 | 2282194:662135:719144 | S02037 | S02084 | 7.503 | 1351 | -480 | 1651 | no |
| 2281868:663853:717059 | 2282958:661564:667143 | S02039 | S00426 | 1.142 | 206 | 780 | 506 | yes |
| 2282320:693955:696199 | 2282463:662468:719091 | S02070 | S02083 | 5.075 | 914 | -540 | 1214 | no |
| 2282181:692789:716619 | 2282500:662761:719081 | Smspr1 | Smspr1 | 0 | 0 | 360 | 300 | yes |
| 2281778:662541:717248 | 2282321:692981:696019 | S02039 | 00832 | 3.662 | 660 | -480 | 960 | no |
| 2282848:661999:719081 | 2282053:663452:678503 | Smspr1 | S09227 | 2.866 | 516 | 1080 | 816 | yes |
| 2282953:664675:667143 | 2282981:666439:719107 | S02080 | S02081 | 10.255 | 1846 | -480 | 2146 | no |

## Graph, Solvers, Geometry & Exact ILP Slice

- **Compatibility arcs**: 1228 trips, 306939 pairs examined, 286849 arcs kept in 0.1251s.
- **Flow cross-check (T05)**: `network_simplex`=61 (1.1271s), `assignment`=61 (0.1383s), agree=True.
- **Repair (`split_first_break`)**: 110 splits created, 85 merges/eliminations, 24 splits remaining; by rule: `{'R2': 1, 'R4': 22, 'R5': 2}`.
- **Geometry check (50 trips)**: shape vs stop haversine mean `10.999%` (max `20.357%`); shape_dist vs shape haversine mean `0.312%`.
- **Frequencies**: 0 templates -> 0 expanded trips (expected 0).
- **Exact OR-Tools CP-SAT slice (F11 / T06)**: 197 trips (routes `['701', '702']`), status `FEASIBLE`, repaired=12, ilp_vehicles=26, ilp_bound=9, gap=-53.85% (21.707s).

## Utilisation & Robustness (F13, F17)

- **Time breakdown**: driving `55.03%`, breaks `20.65%`, other idle/layover `24.32%` (sums to 100%).
- **Delay simulation**: lognormal mu=4.5, sigma=0.6, n_sim=200, seed=42 -> spares_p95=`2`, broken_chain_pct=`2.727%`.

## What-If Scenarios (§9.9)

- **depot_closed (`D1`)**: 85 vehicles (+-1), deadhead 1374.1 km (+197.0 km), extra cost -277389 USD/yr, legal=True, uses_closed_depot=False.
- **electric (range 220.0 km, charge 60 min)**: 86 vehicles (+0), 79 base chains fit as-is, 7 require charging/re-split, 49 charges inserted, energy_never_negative=True, legal=True.
- **cut_k (k=5)**: 81 vehicles (-5), 10 trips dropped after rescuing 63, rider weight lost 0.447%, legal=True.

## Limit Statement

This plan uses **86 vehicles** and is **within 28.36% of the lower bound (67) under the stated rules**. It is not claimed to be optimal. Cost inputs (300,000 USD/vehicle-year, 35 USD/driver-hour, 0.45 USD/km fuel) and the lognormal delay parameters (mu=4.5, sigma=0.6) are stated assumptions.
