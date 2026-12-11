# FleetKit Report — madison-2026-12-10

Feed `madison`, service date `2026-12-10` (weekday). Config `sha256:e02f6762cf1e…`, plan `sha256:8fdb44d5679b…`.

**Result: 204 vehicles. Lower bound 153. Within 33.33% of the lower bound under the stated rules (internal diagnostic band Fail).**

## Honest Baseline Comparison

| Method | Vehicles | Notes |
| --- | ---: | --- |
| Proven lower bound (M4) | 153 | Mathematical floor (concurrency + R5/R6/R3/transfer MCF + cover) |
| FleetKit optimized fleet (M1) | **204** | Legal R1-R12 schedule across all trips |
| Operator chained blocks (`operator_vehicles`) | 245 | Chaining 211 published run groups (`block_id`) under same rules |
| Simple greedy R4 pack | 273 | Chronological first-fit greedy baseline |

## Primary Metrics (spec §12.2)

| ID | Metric | Value |
| --- | --- | ---: |
| M1 | Vehicles (chains) | 204 |
| M2 | Published run groups (distinct block_id) | 211 |
| M2b | Operator vehicles (published blocks chained) | 245 |
| M3 | Vehicles saved vs chained operator baseline | 41 |
| M4 | Lower bound | 153 |
| M5 | Gap % vs lower bound | 33.33% |
| M6 | Deadhead km | 3754.6 |
| M7 | Deadhead ratio | 0.133 |
| M8 | Empty minutes | 11472 |
| M9 | Legality (rule violations) | 0 |
| M10 | Coverage (uncovered trips) | 0 |
| M11 | Drive balance (stdev/mean) | 0.209 |
| M12 | Spares p95 (under delay) | 1 |
| M13 | Solve time (s) | 62.01 |
| M14 | Graph build time (s) | 13.06 |
| M15 | Peak memory (MB) | 1234.2 |
| M16 | Determinism (hash stable) | true |
| M17 | Exact-slice ILP gap % | 0% |
| M18 | Rule price stability | verified by T14 (3 identical runs) |
| J | Internal tuning objective (score_v1) | 17.74 |
|  | Trips active / expanded / covered | 1704 / 1704 / 1704 |
|  | In-service km | 28220.9 |
|  | Broken chains % under delay | 0.12% |
|  | Max chain drive (s) | 32263 |

## Lower Bound Breakdown (§9.7)

- Concurrency sweep: `115` (concurrency-only gap `77.39%`)
- R5 driving-hours floor: `143`
- Uncapped path-cover floor: `145`
- Combined lower bound: `153`

## Rule Price Table (§8.3, F12)

| Rule | Vehicles without rule | Cost (vehicles) | USD/year (illustrative, using configurable assumptions) |
| --- | ---: | ---: | ---: |
| R2 | 196 | 8 | 2,400,000 |
| R3 | 201 | 3 | 900,000 |
| R5 | 204 | 0 | 0 |
| R7 | 204 | 0 | 0 |
| R8 | 204 | 0 | 0 |
| R10 | 159 | 45 | 13,500,000 |
| R11 | 196 | 8 | 2,400,000 |

- **R2** costs **8 vehicles**, about **2.40M USD/year** (illustrative, using configurable assumptions).
- **R3** costs **3 vehicles**, about **0.90M USD/year** (illustrative, using configurable assumptions).
- **R5** costs **0 vehicles**, about **0.00M USD/year** (illustrative, using configurable assumptions).
- **R7** costs **0 vehicles**, about **0.00M USD/year** (illustrative, using configurable assumptions).
- **R8** costs **0 vehicles**, about **0.00M USD/year** (illustrative, using configurable assumptions).
- **R10** costs **45 vehicles**, about **13.50M USD/year** (illustrative, using configurable assumptions).
- **R11** costs **8 vehicles**, about **2.40M USD/year** (illustrative, using configurable assumptions).

## Deadhead Model Evidence: 20 Hand-Checkable Pairs (§9.2, P2)

| From trip | To trip | From stop | To stop | km | deadhead_s | gap_s | needed_s | possible |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| 5558020 | 215020 | 2892 | 2892 | 0 | 0 | 1080 | 600 | yes |
| 1927020 | 3184020 | 3003 | 2486 | 13.884 | 2500 | -600 | 3100 | no |
| 916020 | 4488020 | 1061 | 2892 | 7.371 | 1327 | 2040 | 1927 | yes |
| 277020 | 3143020 | 1061 | 1061 | 0 | 0 | -600 | 600 | no |
| 5519020 | 2979020 | 2595 | 2595 | 0 | 0 | 1260 | 600 | yes |
| 3741020 | 2979020 | 1 | 2595 | 11.058 | 1991 | -600 | 2591 | no |
| 2995020 | 2639020 | 2892 | 732 | 5.303 | 955 | 1740 | 1555 | yes |
| 5094020 | 6279020 | 732 | 2068 | 5.706 | 1028 | -600 | 1628 | no |
| 6034020 | 4721020 | 2579 | 2892 | 1.702 | 307 | 1560 | 907 | yes |
| 4588020 | 369020 | 2623 | 564 | 13.073 | 2354 | -480 | 2954 | no |
| 730020 | 851020 | 18 | 1 | 1.398 | 252 | 1020 | 852 | yes |
| 6325020 | 458020 | 2892 | 2786 | 13.295 | 2394 | -4080 | 2994 | no |
| 297020 | 1759020 | 2216 | 2216 | 0 | 0 | 720 | 600 | yes |
| 4410020 | 4320020 | 1669 | 3003 | 9.96 | 1793 | -600 | 2393 | no |
| 1111020 | 3853020 | 3003 | 2847 | 7.187 | 1294 | 2100 | 1894 | yes |
| 2148020 | 4049020 | 2653 | 2473 | 9.834 | 1771 | -600 | 2371 | no |
| 5006020 | 4845020 | 2623 | 2511 | 6.3 | 1134 | 1800 | 1734 | yes |
| 4163020 | 4844020 | 2579 | 3003 | 13.064 | 2352 | -600 | 2952 | no |
| 2494020 | 619020 | 1607 | 862 | 5.328 | 959 | 2040 | 1559 | yes |
| 2907020 | 2210020 | 862 | 2893 | 8.325 | 1499 | -600 | 2099 | no |

## Graph, Solvers, Geometry & Exact ILP Slice

- **Compatibility arcs**: 1704 trips, 477622 pairs examined, 477622 arcs kept in 12.2399s.
- **Flow cross-check (T05)**: `network_simplex`=145 (1.5119s), `assignment`=145 (0.1818s), agree=True.
- **Repair (`split_first_break`)**: 192 splits created, 133 merges/eliminations, 31 splits remaining; by rule: `{'R10': 16, 'R4': 17, 'R5': 1}`.
- **Geometry check (50 trips)**: shape vs stop haversine mean `6.215%` (max `15.161%`); shape_dist vs shape haversine mean `2.279%` (max `5.739%`, within 10% tolerance=`True`).
- **Frequencies**: 0 templates -> 0 expanded trips (expected 0).
- **Exact OR-Tools CP-SAT slice (F11 / T06)**: 199 trips (routes `['84', 'O', 'R']`), status `FEASIBLE`, repaired=17, ilp_vehicles=17, ilp_bound=12, gap=0.0% (82.304s).

### Exact CP-SAT slice checks (gap = heuristic vs CP-SAT proven bound on that slice)

| Slice | Trips | Share of day | Hinted with plan | Status | Heuristic | CP-SAT | CP-SAT bound | Gap to bound | Seconds |
| --- | ---: | ---: | :---: | --- | ---: | ---: | ---: | ---: | ---: |
| `dense_largest_routes` | 199 | 11.7% | yes | FEASIBLE | 17 | 17 | 12 | 41.67% | 82.304 |
| `random_10pct_seed42` | 170 | 10.0% | no | UNKNOWN | 32 | 32 | 20 | 60.0% | 79.463 |
| `worst_deadhead_routes` | 150 | 8.8% | no | UNKNOWN | 42 | 42 | 35 | 20.0% | 75.233 |

- Exact CP-SAT checks cover 3 slices (519 trip-slots, up to 11.7% of the day each); the whole-day statement rests on the lower bound: the plan uses 204 vehicles, at most 33.33% above LB 153 under R1-R12. No slice result proves the whole plan.

## Utilisation & Robustness (F13, F17)

- **Time breakdown**: driving `59.04%`, breaks `26.9%`, other idle/layover `14.06%` (sums to 100%).
- **Delay simulation**: lognormal mu=4.5, sigma=0.6, n_sim=200, seed=42 -> spares_p95=`1`, broken_chain_pct=`0.12%`.

## What-If Scenarios (§9.9)

- **depot_closed (`D2`)**: 220 vehicles (+16), deadhead 8102.6 km (+4348.0 km), extra cost 5298930 USD/yr, legal=True, uses_closed_depot=False.
- **electric (range 220.0 km, charge 60 min)**: 204 vehicles (+0), 197 base chains fit as-is, 7 require charging/re-split, 50 charges inserted, energy_never_negative=True, legal=True.
- **cut_k (k=5)**: 199 vehicles (-5), 14 trips dropped after rescuing 11, rider weight lost 0.208%, legal=True.

## Coverage & New Corridor Screening

- **Served share before**: `67.6%` within `400 m` (source: `population`).
- **Suggested corridors**: `1` chosen from `27` candidates (+5 vehicles), reaching `68.8%` total coverage (`gain_per_vehicle=1124.2`, selection `exact_cpsat` status=`OPTIMAL`, optimal_within_candidate_set=`True`).

## Internal Tuning Diagnostics & Operational Matrix

- **Internal tuning diagnostic `score_v1` J = 17.74** (used only to rank solver configs internally, not external validation): fleet_gap=`13.333`, deadhead=`1.33`, robustness=`0.039`, time=`3.037`, gate_penalty=`0.0`.
- **Capacity & Balance**: mean `6.76 h/chain` (IQR `2.32 h`), driving cap use `75.1%`.
- **Cost & CO2 (illustrative, using configurable assumptions)**: operating `84,065,727 USD/yr` (vehicle diff vs chained operator baseline `12,300,000 USD/yr`), CO2 proxy `36771.9 kg/day`.

## Limit Statement

This plan uses **204 vehicles** and is **within 33.33% of the lower bound (153) under the stated rules**. It is not claimed to be optimal. Dollar estimates are illustrative, using configurable assumptions (300,000 USD/vehicle-year, 35 USD/driver-hour, 0.45 USD/km fuel unless customized) and lognormal delay parameters (mu=4.5, sigma=0.6).
