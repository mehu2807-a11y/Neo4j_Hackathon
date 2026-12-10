# FleetKit Optimizer & Algorithm Internals

This document details the mathematical optimization, lower bounds, exact verification, and route-coverage selection algorithms implemented inside FleetKit.

## 1. Relate-Backed Candidate Retrieval & Arc Graph
1. Vectorized `build_context()` (`fleetkit/model.py`) precomputes pairwise stop distances (Haversine `km`), same-name stop transfer times (`R6`), integer second deadhead durations (`time_factor * km / speed_kmh`), and depot pullout/pullin matrices.
2. `persist_graph()` (`fleetkit/graph.py`) writes all `CAN_FOLLOW` edges (`deadhead_s`, `deadhead_km`, `gap_s`, `same_route`, `same_stop`, `feasible`, `cost_centi`, `candidate_version`) and `DEPOT_ACCESS` edges (`pullout_ok`, `pullin_ok`, `feasible_roundtrip`, `deadhead_s`, `deadhead_km`) atomically into `.rl`. Primary demo/validation dates (`madison 2026-12-10`, `kingston 2026-12-10`) persist **100% unpruned** candidate arcs; secondary archive dates keep top-60 per trip + same-route/same-stop arcs to keep stores well under GitHub's 100 MB limit.
3. During solving (`prepare_flow` with `allow_in_memory=False`), `fleetkit/graphrepo.py` retrieves the stored `CAN_FOLLOW` subgraph directly via chunked Cypher (`can_follow_arcs.cypher`) without calling the in-memory arc builder.

## 2. Two-Solver Flow Cross-Check (`T05`)
- Solves minimum-cost directed acyclic path cover over `CAN_FOLLOW` using OR-Tools `SimpleMinCostFlow` and cross-checks against `scipy.optimize.linear_sum_assignment` (and NetworkX on 150-trip slices).

## 3. Rule-Feasible Chain Construction (`fleetkit/optimize.py`, `fleetkit/repair.py`)
Multi-stage local & global metaheuristic seeded from:
1. Dynamic-programming shift splitting (`dp_split_chain`) asserting singleton legality (`b0.legal`).
2. Multi-weight break-aware, cross-peak, same-stop, and slack-regularized bipartite path cover flow (`solve_break_aware_flow`).
3. Chronological first-fit greedy R4 packing (`greedy_r4_pack`) and greedy bipartite merging (`pass1_net_merge`).
4. Search phases:
   - Single-chain eviction & Ruin-and-Repack (`_ruin_and_repack` + `_regret2_pack`).
   - Variance-unbalancing `2-opt*` squeeze eviction (`_squeeze_evict`).
   - Spatial/temporal localized Cluster LNS (`_cluster_lns`).
   - Intra/inter-chain 1-relocate, 2-trip loop, `2-opt*`, and 1-for-1 deadhead polishing (`_polish_deadhead`).
   - Deterministic single-worker warm-started OR-Tools CP-SAT Set Partitioning (`_solve_set_partitioning`) over the deduplicated pool of legal columns (`max_deterministic_time`, `num_search_workers=1`).

## 4. Standalone Checker & Lower Bounds
- **`fleetkit/check.py`:** Zero solver imports (`tests/test_p4_rules.py`); verifies rules `R1`–`R9` plus locked rule hash (`R0` when `--config` supplied).
- **`fleetkit/bound.py`:** Computes `LB = max(concurrency + depot_entry, ceil(min_R5_R6_drive_s / max_day), uncapped_path_cover)` independently from `plan.json` without importing solver code.

## 5. Exact CP-SAT Sub-Slices & Corridor Screening
- **`fleetkit/ilp.py`:** Multi-route subset verified via OR-Tools CP-SAT modeling layover, breaks, daily drive caps, depot symmetry, and range.
- **`fleetkit/coverage.py`:** Discretizes the service bounding box into 250 m cells (`cKDTree`), clusters uncovered cells with weighted KMeans, generates principal-axis + feeder alignments filtered for 4–25 km length and `<= 60%` route overlap, and selects corridors via exact binary CP-SAT `(x_c, y_g)` preventing demand double-counting across overlapping stops.

## 6. Hyperparameter Tuning & Internal Diagnostics (`experiments/tune.py`)
`score_v1` (`40 * gap + 10 * dh_ratio + 8 * spares/V + 2 * excess_time + 200 * legality`) and Band A/B/C are strictly internal solver-tuning diagnostics, never external agency validation.
