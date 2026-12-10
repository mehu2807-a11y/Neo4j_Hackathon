"""Deadhead distance/time matrices, compatibility arc builder (R6/S3), and 20-pair evidence."""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Any

import numpy as np

from fleetkit.config import EARTH_RADIUS_KM
from fleetkit.ingest import Depot, Stop, Trip


def deadhead_seconds(km: float, cfg: dict[str, Any]) -> int:
    """Compute integer deadhead seconds from section 9.2 formula."""
    if km <= 0.0:
        return 0
    m = cfg["model"]
    return int(math.ceil((float(m["time_factor"]) * km / float(m["deadhead_speed_kmh"])) * 3600.0))


@dataclass
class NetworkContext:
    feed_id: str
    service_date: str
    day_type: str
    trips: list[Trip]
    stops: list[Stop]
    depots: list[Depot]
    cfg: dict[str, Any]
    stop_idx: dict[str, int]
    dh_km: np.ndarray       # (nS, nS) float64
    dh_s: np.ndarray        # (nS, nS) int32
    same_name: np.ndarray   # (nS, nS) bool
    depot_km: np.ndarray    # (nD, nS) float64
    depot_s: np.ndarray     # (nD, nS) int32
    trip_stop_a: np.ndarray # (nT,) int32
    trip_stop_b: np.ndarray # (nT,) int32
    trip_start: np.ndarray  # (nT,) int32
    trip_end: np.ndarray    # (nT,) int32
    trip_route: list[str]


def _vector_haversine(lats_a: np.ndarray, lons_a: np.ndarray, lats_b: np.ndarray, lons_b: np.ndarray) -> np.ndarray:
    ra = np.radians(lats_a)[:, None]
    oa = np.radians(lons_a)[:, None]
    rb = np.radians(lats_b)[None, :]
    ob = np.radians(lons_b)[None, :]
    dlat = rb - ra
    dlon = ob - oa
    a = np.sin(dlat / 2.0) ** 2 + np.cos(ra) * np.cos(rb) * np.sin(dlon / 2.0) ** 2
    return 2.0 * EARTH_RADIUS_KM * np.arcsin(np.minimum(1.0, np.sqrt(np.maximum(0.0, a))))


def build_context(
    feed_id: str,
    service_date: str,
    day_type: str,
    trips: list[Trip],
    stops: list[Stop],
    depots: list[Depot],
    cfg: dict[str, Any],
) -> NetworkContext:
    """Build stop-to-stop and depot-to-stop deadhead matrices in vectorized NumPy."""
    stops_sorted = sorted(stops, key=lambda s: s.id)
    depots_sorted = sorted(depots, key=lambda d: d.id)
    trips_sorted = sorted(trips, key=lambda t: (t.start_s, t.end_s, t.id))
    for i, t in enumerate(trips_sorted):
        t.seq = i

    stop_idx = {s.id: i for i, s in enumerate(stops_sorted)}
    n_s = len(stops_sorted)
    lats = np.array([s.lat for s in stops_sorted], dtype=np.float64)
    lons = np.array([s.lon for s in stops_sorted], dtype=np.float64)

    dh_km = _vector_haversine(lats, lons, lats, lons)
    np.fill_diagonal(dh_km, 0.0)

    factor = float(cfg["model"]["time_factor"])
    speed = float(cfg["model"]["deadhead_speed_kmh"])
    dh_s = np.ceil((factor * dh_km / speed) * 3600.0).astype(np.int32)
    np.fill_diagonal(dh_s, 0)

    names = np.array([s.name for s in stops_sorted], dtype=object)
    same_name = (names[:, None] == names[None, :]) & (dh_km <= 0.5)
    np.fill_diagonal(same_name, False)
    transfer_s = int(cfg["rules"]["transfer_stop_s"])
    dh_s[same_name] = transfer_s

    if depots_sorted:
        d_lats = np.array([d.lat for d in depots_sorted], dtype=np.float64)
        d_lons = np.array([d.lon for d in depots_sorted], dtype=np.float64)
        depot_km = _vector_haversine(d_lats, d_lons, lats, lons)
        depot_s = np.ceil((factor * depot_km / speed) * 3600.0).astype(np.int32)
        depot_s[depot_km < 1e-6] = 0
    else:
        depot_km = np.zeros((0, n_s), dtype=np.float64)
        depot_s = np.zeros((0, n_s), dtype=np.int32)

    trip_stop_a = np.array([stop_idx[t.start_stop] for t in trips_sorted], dtype=np.int32)
    trip_stop_b = np.array([stop_idx[t.end_stop] for t in trips_sorted], dtype=np.int32)
    trip_start = np.array([t.start_s for t in trips_sorted], dtype=np.int32)
    trip_end = np.array([t.end_s for t in trips_sorted], dtype=np.int32)
    trip_route = [t.route_id for t in trips_sorted]

    return NetworkContext(
        feed_id=feed_id,
        service_date=service_date,
        day_type=day_type,
        trips=trips_sorted,
        stops=stops_sorted,
        depots=depots_sorted,
        cfg=cfg,
        stop_idx=stop_idx,
        dh_km=dh_km,
        dh_s=dh_s,
        same_name=same_name,
        depot_km=depot_km,
        depot_s=depot_s,
        trip_stop_a=trip_stop_a,
        trip_stop_b=trip_stop_b,
        trip_start=trip_start,
        trip_end=trip_end,
        trip_route=trip_route,
    )


def arc_cost_single(ctx: NetworkContext, i: int, j: int) -> float:
    """Section 9.3 + 8.2 arc cost in seconds-equivalent (float, >= 0)."""
    m = ctx.cfg["model"]
    a = int(ctx.trip_stop_b[i])
    b = int(ctx.trip_stop_a[j])
    dhs = float(ctx.dh_s[a, b])
    dhk = float(ctx.dh_km[a, b])
    base = float(m["alpha"]) * dhs + (1.0 - float(m["alpha"])) * dhk * float(m["km_to_s"])
    same_r = 1.0 if ctx.trip_route[i] == ctx.trip_route[j] else 0.0
    same_s = 1.0 if a == b else 0.0
    bonus = float(m["same_route_bonus"]) * same_r + float(m["same_stop_bonus"]) * same_s
    return max(0.0, base * (1.0 - bonus))


def arc_feasible_single(ctx: NetworkContext, i: int, j: int) -> bool:
    """Section 9.3 R6 + S3 arc feasibility test."""
    dhs = int(ctx.dh_s[ctx.trip_stop_b[i], ctx.trip_stop_a[j]])
    if dhs > int(ctx.cfg["model"]["max_deadhead_s"]):
        return False
    return int(ctx.trip_start[j]) - int(ctx.trip_end[i]) >= dhs + int(ctx.cfg["rules"]["min_layover_s"])


def deadhead_evidence_pairs(ctx: NetworkContext, count: int = 20) -> list[dict[str, Any]]:
    """Return 20 deterministic hand-checkable pairs mixing feasible and infeasible connections."""
    n = len(ctx.trips)
    if n < 2:
        return []
    rows: list[dict[str, Any]] = []
    min_lay = int(ctx.cfg["rules"]["min_layover_s"])
    used: set[tuple[int, int]] = set()

    for idx in range(count):
        i = min(n - 2, (idx * (n - 2)) // count)
        want_feasible = (idx % 2 == 0)
        chosen_j: int | None = None
        if want_feasible:
            # Scan forward for a feasible connection (preferring a different stop on half of them)
            want_diff = (idx % 4 == 2)
            for k in range(i + 1, n):
                if arc_feasible_single(ctx, i, k):
                    if not want_diff or ctx.trip_stop_b[i] != ctx.trip_stop_a[k]:
                        chosen_j = k
                        break
            if chosen_j is None:
                for k in range(i + 1, n):
                    if arc_feasible_single(ctx, i, k):
                        chosen_j = k
                        break
        else:
            # Pick a pair after trip i finishes that is tight/infeasible (or overlapping)
            for k in range(i + 1, min(n, i + 80)):
                if not arc_feasible_single(ctx, i, k) and (ctx.trips[k].start_s - ctx.trips[i].end_s) >= -600:
                    chosen_j = k
                    break
        if chosen_j is None or (i, chosen_j) in used:
            chosen_j = min(n - 1, i + 1 + ((idx * 7) % max(1, min(25, n - i - 1))))
        used.add((i, chosen_j))
        j = chosen_j
        ti = ctx.trips[i]
        tj = ctx.trips[j]
        sa = int(ctx.trip_stop_b[i])
        sb = int(ctx.trip_stop_a[j])
        dist_km = round(float(ctx.dh_km[sa, sb]), 3)
        dhs = int(ctx.dh_s[sa, sb])
        gap_s = tj.start_s - ti.end_s
        needed_s = dhs + min_lay
        poss = arc_feasible_single(ctx, i, j)
        rows.append(
            {
                "from_trip": ti.id,
                "to_trip": tj.id,
                "from_stop": ti.end_stop,
                "to_stop": tj.start_stop,
                "from_stop_name": ctx.stops[sa].name,
                "to_stop_name": ctx.stops[sb].name,
                "distance_km": dist_km,
                "deadhead_s": dhs,
                "gap_s": gap_s,
                "needed_s": needed_s,
                "possible": poss,
                "arc_cost": round(arc_cost_single(ctx, i, j), 2) if poss else None,
            }
        )
    return rows


def format_deadhead_table(rows: list[dict[str, Any]]) -> str:
    """Format 20-pair deadhead evidence table for console and Markdown report."""
    lines = [
        "| From trip | To trip | From stop | To stop | km | deadhead_s | gap_s | needed_s | possible |",
        "| --- | --- | --- | --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for r in rows:
        lines.append(
            f"| {r['from_trip']} | {r['to_trip']} | {r['from_stop']} | {r['to_stop']} | "
            f"{r['distance_km']:.3f} | {r['deadhead_s']} | {r['gap_s']} | {r['needed_s']} | "
            f"{'yes' if r['possible'] else 'no'} |"
        )
    return "\n".join(lines)


@dataclass
class ArcSet:
    n: int
    from_idx: np.ndarray     # int32
    to_idx: np.ndarray       # int32
    cost_centi: np.ndarray   # int64 (100 * cost_s, plus small tie-break bonus so 0-km same-route beats 0-km diff-route)
    dh_s: np.ndarray         # int32
    dh_km: np.ndarray        # float64
    same_route: np.ndarray   # bool
    same_stop: np.ndarray    # bool
    pairs_examined: int
    build_seconds: float


def build_arcs(
    ctx: NetworkContext,
    trip_indices: list[int] | None = None,
    max_wait_s: int | None = None,
) -> ArcSet:
    """Build CAN_FOLLOW compatibility arcs (R6, S3) with bucket pruning from config pair_bucket_min."""
    t0 = time.perf_counter()
    if trip_indices is None:
        idx = np.arange(len(ctx.trips), dtype=np.int32)
    else:
        idx = np.array(sorted(trip_indices), dtype=np.int32)
    n = len(idx)
    if n == 0:
        empty_i32 = np.zeros(0, dtype=np.int32)
        empty_i64 = np.zeros(0, dtype=np.int64)
        empty_f64 = np.zeros(0, dtype=np.float64)
        empty_b = np.zeros(0, dtype=bool)
        return ArcSet(0, empty_i32, empty_i32, empty_i64, empty_i32, empty_f64, empty_b, empty_b, 0, 0.0)

    cfg = ctx.cfg
    min_lay = int(cfg["rules"]["min_layover_s"])
    max_dh_s = int(cfg["model"]["max_deadhead_s"])
    bucket_min = int(cfg["model"]["pair_bucket_min"])
    if max_wait_s is None:
        # 12 buckets of pair_bucket_min (= 10800s when pair_bucket_min=15)
        max_wait_s = 12 * bucket_min * 60

    starts = ctx.trip_start[idx]
    ends = ctx.trip_end[idx]
    sA = ctx.trip_stop_a[idx]
    sB = ctx.trip_stop_b[idx]
    routes = np.array([ctx.trip_route[int(i)] for i in idx], dtype=object)

    # Candidate temporal window: end(A) + min_lay <= start(B) <= end(A) + min_lay + max_dh_s + max_wait_s
    max_span = min_lay + max_dh_s + max_wait_s
    gap = starts[None, :] - ends[:, None]
    dhs_mat = ctx.dh_s[sB[:, None], sA[None, :]]
    dhk_mat = ctx.dh_km[sB[:, None], sA[None, :]]

    # Bucket-pruned temporal candidates examined
    cand_mask = (gap >= min_lay) & (gap <= max_span)
    pairs_examined = int(np.sum(cand_mask))

    feas_mask = cand_mask & (dhs_mat <= max_dh_s) & (gap >= dhs_mat + min_lay)
    ri, cj = np.where(feas_mask)

    # Guarantee strictly DAG ordering even if start==end (only i < j when times tie)
    keep_order = ri < cj
    ri = ri[keep_order].astype(np.int32)
    cj = cj[keep_order].astype(np.int32)

    arc_dhs = dhs_mat[ri, cj].astype(np.int32)
    arc_dhk = dhk_mat[ri, cj].astype(np.float64)
    same_r = routes[ri] == routes[cj]
    same_s = sB[ri] == sA[cj]

    m = cfg["model"]
    alpha = float(m["alpha"])
    km_to_s = float(m["km_to_s"])
    rb = float(m["same_route_bonus"])
    sb = float(m["same_stop_bonus"])

    base = alpha * arc_dhs.astype(np.float64) + (1.0 - alpha) * arc_dhk * km_to_s
    mult = np.maximum(0.0, 1.0 - rb * same_r.astype(np.float64) - sb * same_s.astype(np.float64))
    # Centisecond integer cost with tiny S1/S2 preference tie-break when base==0 (kept >= 0)
    raw_centi = np.rint(base * mult * 100.0) - np.rint((rb * same_r.astype(np.float64) + sb * same_s.astype(np.float64)) * 10.0)
    cost_centi = np.maximum(0, raw_centi).astype(np.int64)

    return ArcSet(
        n=n,
        from_idx=ri,
        to_idx=cj,
        cost_centi=cost_centi,
        dh_s=arc_dhs,
        dh_km=arc_dhk,
        same_route=same_r,
        same_stop=same_s,
        pairs_examined=pairs_examined,
        build_seconds=round(time.perf_counter() - t0, 4),
    )


def compact_arcs_for_store(arcs: ArcSet, top_k: int | None = 45) -> ArcSet:
    """Keep top_k cheapest outgoing arcs per trip plus all same-route/same-stop arcs, or all arcs if top_k is None."""
    if arcs.n == 0 or len(arcs.from_idx) == 0 or top_k is None or int(top_k) <= 0 or int(top_k) >= arcs.n:
        return arcs
    order = np.lexsort((arcs.to_idx, arcs.cost_centi, arcs.from_idx))
    f_sorted = arcs.from_idx[order]
    counts = np.bincount(f_sorted, minlength=arcs.n)
    starts = np.cumsum(np.r_[0, counts[:-1]])
    keep = np.zeros(len(arcs.from_idx), dtype=bool)
    for i in range(arcs.n):
        s = int(starts[i])
        c = min(int(counts[i]), int(top_k))
        keep[order[s : s + c]] = True
    keep |= arcs.same_route | arcs.same_stop
    return ArcSet(
        n=arcs.n,
        from_idx=arcs.from_idx[keep],
        to_idx=arcs.to_idx[keep],
        cost_centi=arcs.cost_centi[keep],
        dh_s=arcs.dh_s[keep],
        dh_km=arcs.dh_km[keep],
        same_route=arcs.same_route[keep],
        same_stop=arcs.same_stop[keep],
        pairs_examined=arcs.pairs_examined,
        build_seconds=arcs.build_seconds,
    )
