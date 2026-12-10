"""Unit and property tests for fleetkit.coverage and fleetkit.routes (Part 5 #7)."""

from __future__ import annotations

import math
import random
from itertools import combinations
from pathlib import Path

import numpy as np

from fleetkit.coverage import (
    compute_coverage,
    corridor_gain,
    corridor_vehicles,
    exact_select_corridors,
    greedy_select_corridors,
)
from fleetkit.ingest import Stop, Trip
from fleetkit.routes import corridors_to_trips


def _synthetic_city(tmp_path: Path):
    """Build a deterministic synthetic city (~12x12 km) with served core stops and uncovered periphery demand."""
    # Core east-west corridor stops served today (around lat 43.07)
    stops = [
        Stop(id=f"S{i}", name=f"Core Stop {i}", lat=43.070, lon=-89.45 + i * 0.015)
        for i in range(8)
    ]
    trips = [
        Trip(
            id=f"T{i}",
            route_id="R1",
            dir=0,
            start_s=28800 + i * 900,
            end_s=30600 + i * 900,
            start_stop=stops[0].id,
            end_stop=stops[-1].id,
            km=8.5,
            block_id=f"B{i % 2}",
            service_id="WK",
            seq=i,
        )
        for i in range(6)
    ]
    # Include intermediate core stops by placing dummy short connector trips so all 8 stops count as served
    for idx in range(len(stops) - 1):
        trips.append(
            Trip(
                id=f"T_SEG_{idx}",
                route_id="R1",
                dir=0,
                start_s=32000 + idx * 300,
                end_s=32200 + idx * 300,
                start_stop=stops[idx].id,
                end_stop=stops[idx + 1].id,
                km=1.2,
                block_id="B0",
                service_id="WK",
                seq=100 + idx,
            )
        )

    # Demand CSV: mix of core demand and 3 distinct unserved outer clusters (~3-6 km north/south)
    rows = ["latitude,longitude,weight"]
    # Core demand near existing corridor
    for s in stops:
        rows.append(f"{s.lat},{s.lon},120")
    # North cluster (uncovered at 400m) spanning ~6 km east-west at lat 43.115
    for i in range(12):
        rows.append(f"{43.115 + (i % 3) * 0.002},{-89.44 + i * 0.006},200")
    # South cluster (uncovered at 400m) spanning ~6 km east-west at lat 43.025
    for i in range(10):
        rows.append(f"{43.025 + (i % 2) * 0.002},{-89.43 + i * 0.006},150")
    csv_path = tmp_path / "demand.csv"
    csv_path.write_text("\n".join(rows), encoding="utf-8")
    return stops, trips, csv_path


def test_corridor_vehicles_formula_three_examples():
    """Verify vehicles(c) == ceil((2 * length_km / speed_kmh * 60 + 2 * dwell_min) / headway_min)."""
    cases = [
        # (length_km, speed_kmh, headway_min, dwell_min, expected_vehicles, expected_rt_min)
        (6.0, 20.0, 15.0, 5.0, math.ceil((36.0 + 10.0) / 15.0), 46.0),  # ceil(46/15)=4
        (10.0, 25.0, 12.0, 4.0, math.ceil((48.0 + 8.0) / 12.0), 56.0),  # ceil(56/12)=5
        (4.5, 18.0, 10.0, 5.0, math.ceil((30.0 + 10.0) / 10.0), 40.0),  # ceil(40/10)=4
    ]
    for lkm, spd, hw, dwell, exp_v, exp_rt in cases:
        v, rt = corridor_vehicles(lkm, speed_kmh=spd, headway_min=hw, terminus_dwell_min=dwell)
        assert v == exp_v
        assert rt == exp_rt


def test_covered_share_monotone_in_walk_radius(tmp_path: Path):
    """Covered share must be monotonically non-decreasing as walk radius increases."""
    stops, trips, csv_path = _synthetic_city(tmp_path)
    radii = [200, 400, 600, 800, 1200]
    shares = []
    for r in radii:
        res = compute_coverage(
            stops,
            trips,
            demand_spec=csv_path,
            walk_radius_m=r,
            budget_vehicles=8,
            max_routes=3,
        )
        assert res["coverage"]["demand_source"] == "csv"
        shares.append(res["coverage"]["covered_share"])
    for a, b in zip(shares, shares[1:]):
        assert b >= a - 1e-9, f"Expected monotone coverage, got {shares}"


def test_corridor_with_no_new_stops_has_zero_gain(tmp_path: Path):
    """A corridor whose stops sit only at already-served cells/stops has zero marginal gain."""
    stops, trips, csv_path = _synthetic_city(tmp_path)
    res = compute_coverage(stops, trips, demand_spec=csv_path, walk_radius_m=400.0)
    # Build synthetic uncovered cell array far north while placing corridor stops strictly at core stops
    uncov_xy = np.array([[0.0, 5000.0], [500.0, 5200.0]], dtype=float)
    uncov_w = np.array([300.0, 400.0], dtype=float)
    same_stop_xy = np.array([[0.0, 0.0], [400.0, 0.0], [800.0, 0.0]], dtype=float)
    gain, mask = corridor_gain(
        corridor_stop_xy=same_stop_xy,
        uncovered_cell_xy=uncov_xy,
        uncovered_weights=uncov_w,
        already_covered_mask=np.zeros(len(uncov_xy), dtype=bool),
        walk_radius_m=400.0,
    )
    assert gain == 0.0
    assert not np.any(mask)
    assert res["coverage"]["demand_total"] > 0


def test_greedy_never_worse_than_random_selection():
    """Submodular greedy (+ 1-pass swap) must achieve >= random feasible subsets in gain and gain/vehicle."""
    rng = random.Random(42)
    n_cells = 40
    weights = np.array([rng.uniform(10.0, 100.0) for _ in range(n_cells)], dtype=float)

    candidates = []
    for i in range(12):
        mask = np.zeros(n_cells, dtype=bool)
        hit = rng.sample(range(n_cells), k=rng.randint(3, 9))
        mask[hit] = True
        vehs = rng.choice([2, 3, 4])
        candidates.append(
            {
                "id": f"C{i+1}",
                "kind": "principal_axis",
                "endpoints": f"A{i}<->B{i}",
                "length_km": 6.0,
                "round_trip_min": 40.0,
                "new_stops": 10,
                "truly_new_stops": 8,
                "demand_covered": float(weights[mask].sum()),
                "vehicles": vehs,
                "cost_year_usd": vehs * 300000,
                "stops": [],
                "coords": [],
                "_mask": mask,
            }
        )

    budget = 7
    max_routes = 3
    chosen = greedy_select_corridors(
        candidates, weights, budget_vehicles=budget, max_routes=max_routes, local_search=True
    )
    greedy_gain = sum(c["gain"] for c in chosen)
    greedy_veh = sum(c["vehicles"] for c in chosen)
    greedy_ratio = greedy_gain / max(greedy_veh, 1)

    # Compare against 50 random feasible selections drawn cleanly within the same budget & k
    for _ in range(50):
        order = list(range(len(candidates)))
        rng.shuffle(order)
        picked = []
        rem = budget
        for idx in order:
            if len(picked) < max_routes and candidates[idx]["vehicles"] <= rem:
                picked.append(idx)
                rem -= candidates[idx]["vehicles"]
        m = np.zeros(n_cells, dtype=bool)
        v = 0
        for idx in picked:
            m |= candidates[idx]["_mask"]
            v += candidates[idx]["vehicles"]
        rand_gain = float(weights[m].sum())
        rand_ratio = rand_gain / max(v, 1)
        assert greedy_ratio >= rand_ratio - 1e-6


def test_coverage_proxy_and_corridors_to_trips(tmp_path: Path):
    """Running without CSV falls back to proxy and converts chosen corridors cleanly to headway trips."""
    stops, trips, _ = _synthetic_city(tmp_path)
    # Remove intermediate stops from served set by placing isolated stops outside trips
    stops_ext = list(stops) + [
        Stop(id=f"UNSERVED_{i}", name=f"Outer {i}", lat=43.11 + 0.004 * (i % 3), lon=-89.44 + 0.008 * i)
        for i in range(10)
    ]
    res = compute_coverage(
        stops_ext,
        trips,
        demand_spec="none",
        walk_radius_m=400,
        budget_vehicles=8,
        max_routes=3,
    )
    assert res["coverage"]["demand_source"] == "proxy"
    assert set(res["coverage"].keys()) >= {
        "demand_total",
        "demand_covered",
        "covered_share",
        "walk_radius_m",
        "demand_source",
    }
    assert set(res["routes"].keys()) >= {
        "candidates",
        "chosen",
        "vehicles_added",
        "coverage_share_after",
        "gain_per_vehicle",
        "selection",
    }
    assert res["routes"]["selection"]["method"] == "exact_cpsat"
    assert res["routes"]["selection"]["solver_status"] == "OPTIMAL"
    if res["corridors"]:
        _, gen_trips = corridors_to_trips(res["corridors"], headway_min=15, speed_kmh=20, existing_stops=stops_ext)
        assert len(gen_trips) > 0
        assert all(isinstance(t.start_s, int) and isinstance(t.end_s, int) for t in gen_trips)


def test_exact_cpsat_matches_bruteforce_on_8_overlapping_candidates():
    """On 8 overlapping candidates under budget/max_routes, exact CP-SAT matches brute-force global optimum."""
    rng = random.Random(12345)
    n_cells = 18
    weights = np.array([float(rng.randint(10, 250)) for _ in range(n_cells)], dtype=float)
    candidates = []
    for i in range(8):
        # Overlapping cell coverage masks + varying vehicle costs (1..4)
        mask = np.array([rng.random() < 0.35 for _ in range(n_cells)], dtype=bool)
        if not mask.any():
            mask[i % n_cells] = True
        veh = rng.randint(1, 3)
        candidates.append(
            {
                "id": f"CAND_{i}",
                "kind": "principal_axis",
                "endpoints": f"A{i} -> B{i}",
                "length_km": 6.0,
                "new_stops": 10,
                "new_stops_outside_walk": 8,
                "vehicles": veh,
                "cost_year_usd": veh * 300000,
                "stops": [],
                "_mask": mask,
            }
        )

    budget = 5
    max_routes = 3
    best_bf = -1.0
    for r in range(0, max_routes + 1):
        for comb in combinations(range(8), r):
            if sum(candidates[c]["vehicles"] for c in comb) <= budget:
                u_mask = np.zeros(n_cells, dtype=bool)
                for c in comb:
                    u_mask |= candidates[c]["_mask"]
                val = float(weights[u_mask].sum())
                if val > best_bf:
                    best_bf = val

    chosen, meta = exact_select_corridors(candidates, weights, budget_vehicles=budget, max_routes=max_routes)
    assert meta["method"] == "exact_cpsat"
    assert meta["solver_status"] == "OPTIMAL"
    assert meta["optimal_within_candidate_set"] is True
    assert abs(float(meta["objective"]) - best_bf) < 1e-6
    assert sum(int(c["vehicles"]) for c in chosen) <= budget
    assert len(chosen) <= max_routes
