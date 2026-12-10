# FleetKit Report — madison-2026-12-10

Feed `madison`, service date `2026-12-10` (weekday). Config `sha256:d236577854bb…`, plan `sha256:f16c0056d7cc…`.

**Result: 152 vehicles. Lower bound 143. Within 6.29% of the lower bound under the stated rules (internal diagnostic band B).**

## Honest Baseline Comparison

| Method | Vehicles | Notes |
| --- | ---: | --- |
| Proven lower bound (M4) | 143 | Mathematical floor (concurrency + R5/R6/R3/transfer MCF + cover) |
| FleetKit optimized fleet (M1) | **152** | Legal R1-R8 schedule across all trips |
| Operator chained blocks (`operator_vehicles`) | 191 | Chaining 211 published run groups (`block_id`) under same rules |
| Simple greedy R4 pack | 233 | Chronological first-fit greedy baseline |

## Primary Metrics (spec §12.2)

| ID | Metric | Value |
| --- | --- | ---: |
| M1 | Vehicles (chains) | 152 |
| M2 | Published run groups (distinct block_id) | 211 |
| M2b | Operator vehicles (published blocks chained) | 191 |
| M3 | Vehicles saved vs chained operator baseline | 39 |
| M4 | Lower bound | 143 |
| M5 | Gap % vs lower bound | 6.29% |
| M6 | Deadhead km | 2542.8 |
| M7 | Deadhead ratio | 0.09 |
| M8 | Empty minutes | 7819.8 |
| M9 | Legality (rule violations) | 0 |
| M10 | Coverage (uncovered trips) | 0 |
| M11 | Drive balance (stdev/mean) | 0.037 |
| M12 | Spares p95 (under delay) | 2 |
| M13 | Solve time (s) | 17.25 |
| M14 | Graph build time (s) | 0.06 |
| M15 | Peak memory (MB) | 862.1 |
| M16 | Determinism (hash stable) | true |
| M17 | Exact-slice ILP gap % | 0% |
| M18 | Rule price stability | verified by T14 (3 identical runs) |
| J | Internal tuning objective (score_v1) | 3.524 |
|  | Trips active / expanded / covered | 1704 / 1704 / 1704 |
|  | In-service km | 28220.9 |
|  | Broken chains % under delay | 1.743% |
|  | Max chain drive (s) | 32395 |

## Lower Bound Breakdown (§9.7)

- Concurrency sweep: `115` (concurrency-only gap `32.17%`)
- R5 driving-hours floor: `143`
- Uncapped path-cover floor: `134`
- Combined lower bound: `143`

## Rule Price Table (§8.3, F12)

| Rule | Vehicles without rule | Cost (vehicles) | USD/year (illustrative, using configurable assumptions) |
| --- | ---: | ---: | ---: |
| R2 | 147 | 5 | 1,500,000 |
| R3 | 152 | 0 | 0 |
| R5 | 138 | 14 | 4,200,000 |
| R7 | 152 | 0 | 0 |
| R8 | 152 | 0 | 0 |

- **R2** costs **5 vehicles**, about **1.50M USD/year** (illustrative, using configurable assumptions).
- **R3** costs **0 vehicles**, about **0.00M USD/year** (illustrative, using configurable assumptions).
- **R5** costs **14 vehicles**, about **4.20M USD/year** (illustrative, using configurable assumptions).
- **R7** costs **0 vehicles**, about **0.00M USD/year** (illustrative, using configurable assumptions).
- **R8** costs **0 vehicles**, about **0.00M USD/year** (illustrative, using configurable assumptions).

## Deadhead Model Evidence: 20 Hand-Checkable Pairs (§9.2, P2)

| From trip | To trip | From stop | To stop | km | deadhead_s | gap_s | needed_s | possible |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| 5558020 | 215020 | 2892 | 2892 | 0 | 0 | 1080 | 300 | yes |
| 1927020 | 3184020 | 3003 | 2486 | 13.884 | 2500 | -600 | 2800 | no |
| 916020 | 1471020 | 1061 | 2642 | 5.667 | 1020 | 1500 | 1320 | yes |
| 277020 | 3143020 | 1061 | 1061 | 0 | 0 | -600 | 300 | no |
| 5519020 | 2192020 | 2595 | 2595 | 0 | 0 | 360 | 300 | yes |
| 3741020 | 2979020 | 1 | 2595 | 11.058 | 1991 | -600 | 2291 | no |
| 2995020 | 1668020 | 2892 | 2893 | 0.001 | 1 | 360 | 301 | yes |
| 5094020 | 6279020 | 732 | 2068 | 5.706 | 1028 | -600 | 1328 | no |
| 6034020 | 1980020 | 2579 | 2579 | 0 | 0 | 360 | 300 | yes |
| 4588020 | 369020 | 2623 | 564 | 13.073 | 2354 | -480 | 2654 | no |
| 730020 | 4564020 | 18 | 17 | 0.285 | 52 | 360 | 352 | yes |
| 6325020 | 458020 | 2892 | 2786 | 13.295 | 2394 | -4080 | 2694 | no |
| 297020 | 1759020 | 2216 | 2216 | 0 | 0 | 720 | 300 | yes |
| 4410020 | 4320020 | 1669 | 3003 | 9.96 | 1793 | -600 | 2093 | no |
| 1111020 | 400020 | 3003 | 2099 | 3.459 | 623 | 1080 | 923 | yes |
| 2148020 | 4049020 | 2653 | 2473 | 9.834 | 1771 | -600 | 2071 | no |
| 5006020 | 3747020 | 2623 | 2893 | 5.289 | 952 | 1440 | 1252 | yes |
| 4163020 | 4844020 | 2579 | 3003 | 13.064 | 2352 | -600 | 2652 | no |
| 2494020 | 6598020 | 1607 | 2579 | 6.462 | 1164 | 1620 | 1464 | yes |
| 2907020 | 2210020 | 862 | 2893 | 8.325 | 1499 | -600 | 1799 | no |

## Graph, Solvers, Geometry & Exact ILP Slice

- **Compatibility arcs**: 1704 trips, 576580 pairs examined, 480696 arcs kept in 0.0594s.
- **Flow cross-check (T05)**: `network_simplex`=134 (0.5531s), `assignment`=134 (0.0665s), agree=True.
- **Repair (`split_first_break`)**: 189 splits created, 171 merges/eliminations, 12 splits remaining; by rule: `{'R2': 1, 'R4': 12, 'R5': 1}`.
- **Geometry check (50 trips)**: shape vs stop haversine mean `6.215%` (max `15.161%`); shape_dist vs shape haversine mean `2.279%` (max `5.739%`, within 10% tolerance=`True`).
- **Frequencies**: 0 templates -> 0 expanded trips (expected 0).
- **Exact OR-Tools CP-SAT slice (F11 / T06)**: 199 trips (routes `['84', 'O', 'R']`), status `OPTIMAL`, repaired=12, ilp_vehicles=12, ilp_bound=12, gap=0.0% (5.664s).

## Utilisation & Robustness (F13, F17)

- **Time breakdown**: driving `53.84%`, breaks `38.88%`, other idle/layover `7.28%` (sums to 100%).
- **Delay simulation**: lognormal mu=4.5, sigma=0.6, n_sim=200, seed=42 -> spares_p95=`2`, broken_chain_pct=`1.743%`.

## What-If Scenarios (§9.9)

- **depot_closed (`D2`)**: 173 vehicles (+21), deadhead 6154.6 km (+3611.8 km), extra cost 6714459 USD/yr, legal=True, uses_closed_depot=False.
- **electric (range 220.0 km, charge 60 min)**: 157 vehicles (+5), 97 base chains fit as-is, 55 require charging/re-split, 64 charges inserted, energy_never_negative=True, legal=True.
- **cut_k (k=5)**: 147 vehicles (-5), 40 trips dropped after rescuing 11, rider weight lost 0.811%, legal=True.

## Coverage & New Corridor Screening

- **Served share before**: `77.5%` within `400 m` (source: `proxy`).
- **Suggested corridors**: `1` chosen from `32` candidates (+3 vehicles), reaching `78.1%` total coverage (`gain_per_vehicle=14691.27`, selection method `density_greedy` — no worst-case approximation guarantee claimed under knapsack vehicle budgets).

## Internal Tuning Diagnostics & Operational Matrix

- **Internal tuning diagnostic `score_v1` J = 3.524** (used only to rank solver configs internally, not external validation): fleet_gap=`2.517`, deadhead=`0.901`, robustness=`0.105`, time=`0.0`, gate_penalty=`0.0`.
- **Capacity & Balance**: mean `8.67 h/chain` (IQR `0.36 h`), driving cap use `96.3%`.
- **Cost & CO2 (illustrative, using configurable assumptions)**: operating `67,489,067 USD/yr` (vehicle diff vs chained operator baseline `11,700,000 USD/yr`), CO2 proxy `35378.3 kg/day`.

## Limit Statement

This plan uses **152 vehicles** and is **within 6.29% of the lower bound (143) under the stated rules**. It is not claimed to be optimal. Dollar estimates are illustrative, using configurable assumptions (300,000 USD/vehicle-year, 35 USD/driver-hour, 0.45 USD/km fuel unless customized) and lognormal delay parameters (mu=4.5, sigma=0.6).
