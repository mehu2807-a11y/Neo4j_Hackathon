"""Independent lower bound on fleet size (spec §9.7): interval sweep + R5 hours + path cover."""

from __future__ import annotations

import argparse
import bisect
import json
import logging
import math
import sys
from pathlib import Path
from typing import Any

_EARTH_R_KM = 6371.0088
_LOGGER = logging.getLogger(__name__)


def _hav_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = math.pi / 180.0
    dlat = (lat2 - lat1) * r
    dlon = (lon2 - lon1) * r
    x = math.sin(dlat / 2.0) ** 2 + math.cos(lat1 * r) * math.cos(lat2 * r) * math.sin(dlon / 2.0) ** 2
    return 2.0 * _EARTH_R_KM * math.asin(min(1.0, math.sqrt(max(0.0, x))))


def concurrency_sweep(trips: list[dict[str, Any]]) -> int:
    """O(n log n) sweep over half-open intervals [start_s, end_s)."""
    events: list[tuple[int, int]] = []
    for t in trips:
        events.append((int(t["start_s"]), 1))
        events.append((int(t["end_s"]), -1))
    # Process trip ends (-1) before trip starts (+1) at the same second
    events.sort(key=lambda e: (e[0], e[1]))
    cur = 0
    best = 0
    for _, delta in events:
        cur += delta
        if cur > best:
            best = cur
    return best


def spread_window_lb(trips: list[dict[str, Any]], max_spread_s: int) -> int:
    """Valid R10 lower bound: every duty lives inside one window of length max_spread_s.

    At each trip start time t, the trips active at t need distinct duties, and each duty's
    [pullout, pullin] window (length <= max_spread_s) must contain t. Covering point demands
    with fixed-length windows has the consecutive-ones property, so the left-to-right greedy
    (open just enough new windows at each point) is optimal for that relaxation.
    """
    if not trips:
        return 0
    if max_spread_s <= 0:
        return concurrency_sweep(trips)
    starts = sorted({int(t["start_s"]) for t in trips})
    ivs = sorted((int(t["start_s"]), int(t["end_s"])) for t in trips)
    demand: list[tuple[int, int]] = []
    import bisect as _bis

    st_sorted = [a for a, _ in ivs]
    for p in starts:
        hi = _bis.bisect_right(st_sorted, p)
        demand.append((p, sum(1 for a, b in ivs[:hi] if b > p)))
    opened: list[tuple[int, int]] = []  # (window start, count)
    total = 0
    for p, need in demand:
        active = sum(c for a, c in opened if p - a <= max_spread_s)
        if need > active:
            opened.append((p, need - active))
            total += need - active
    return total


def brute_force_concurrency(trips: list[dict[str, Any]]) -> int:
    """O(n^2) independent reference for T04 verification."""
    best = 0
    for a in trips:
        t0 = int(a["start_s"])
        n = sum(1 for b in trips if int(b["start_s"]) <= t0 < int(b["end_s"]))
        if n > best:
            best = n
    return best


def _min_drive_hours_bound(
    trips: list[dict[str, Any]],
    depots: list[dict[str, Any]],
    params: dict[str, Any],
    base_lb: int,
    warnings_out: list[str] | None = None,
) -> tuple[int, int, float]:
    """Tight valid R5+R6+R2 driving-hours lower bound via min-cost flow over exact R6 arcs."""
    max_day = int(params.get("max_drive_day_s", 32400))
    total_trip_s = sum(int(t["end_s"]) - int(t["start_s"]) for t in trips)
    if not trips or max_day >= 86400:
        lb0 = 1 if trips else 0
        return lb0, lb0, round(total_trip_s / 3600.0, 2)

    lb_trips_only = int(math.ceil(total_trip_s / max_day))
    n = len(trips)
    # Guard runtime for ultra-large feeds (e.g. T13 5,112 trips)
    if n > 2500:
        msg = f"bound: n={n} > 2500 skipped O(n^2) MCF deadhead tightening; using trip-only hours bound."
        _LOGGER.info(msg)
        if warnings_out is not None:
            warnings_out.append(msg)
        return lb_trips_only, lb_trips_only, round(total_trip_s / 3600.0, 2)

    try:
        from ortools.graph.python import min_cost_flow  # type: ignore
    except Exception as exc:
        msg = f"bound: OR-Tools min_cost_flow unavailable ({exc}); using trip-only hours bound."
        _LOGGER.warning(msg)
        if warnings_out is not None:
            warnings_out.append(msg)
        return lb_trips_only, lb_trips_only, round(total_trip_s / 3600.0, 2)

    tf = float(params.get("time_factor", 1.2))
    spd = float(params.get("speed_kmh", 24.0))
    min_lay = int(params.get("min_layover_s", 300)) + int(params.get("recovery_s", 0))  # R6 + R11
    req_dep = bool(params.get("require_depot", True) and depots)

    # Index unique stop geometries/identifiers to build exact O(|S|^2) deadhead floor once
    stop_keys: list[tuple[float, float, str, str]] = []
    stop_map: dict[tuple[float, float, str, str], int] = {}
    sa_idx: list[int] = []
    sb_idx: list[int] = []
    for t in trips:
        ka = (
            round(float(t["start_lat"]), 5),
            round(float(t["start_lon"]), 5),
            str(t.get("start_stop", "")).strip(),
            str(t.get("start_stop_name", "")).strip(),
        )
        kb = (
            round(float(t["end_lat"]), 5),
            round(float(t["end_lon"]), 5),
            str(t.get("end_stop", "")).strip(),
            str(t.get("end_stop_name", "")).strip(),
        )
        ia = stop_map.get(ka)
        if ia is None:
            ia = len(stop_keys)
            stop_keys.append(ka)
            stop_map[ka] = ia
        ib = stop_map.get(kb)
        if ib is None:
            ib = len(stop_keys)
            stop_keys.append(kb)
            stop_map[kb] = ib
        sa_idx.append(ia)
        sb_idx.append(ib)

    max_brk = int(params.get("max_drive_before_break_s", 16200))
    brk_len = int(params.get("break_len_s", 2700))
    transfer_s = int(params.get("transfer_stop_s", 120))

    ns = len(stop_keys)
    dh_mat = [[0] * ns for _ in range(ns)]
    dh_has = [[False] * ns for _ in range(ns)]
    for i in range(ns):
        lat1, lon1, id1, nm1 = stop_keys[i]
        row = dh_mat[i]
        hrow = dh_has[i]
        for j in range(ns):
            if i == j:
                continue
            lat2, lon2, id2, nm2 = stop_keys[j]
            if id1 and id1 == id2:
                continue
            km = _hav_km(lat1, lon1, lat2, lon2)
            # check.py enforces spatial continuity whenever distance > 0.05 km
            if nm1 and nm1 == nm2:
                if km > 0.05 and km <= 0.5 and transfer_s > 1:
                    hrow[j] = True
                    row[j] = transfer_s - 1
                elif km <= 0.5:
                    continue
            if km < 1e-4:
                continue
            if not hrow[j]:
                hrow[j] = True
                # Floor ensures bound never exceeds floating-point rounded solver deadhead seconds
                row[j] = max(0, int(math.floor((tf * km / spd) * 3600.0)))

    min_dep_s = [0] * ns
    if req_dep:
        for i in range(ns):
            lat1, lon1, _, _ = stop_keys[i]
            best_d = 10**9
            for d in depots:
                km = _hav_km(float(d["lat"]), float(d["lon"]), lat1, lon1)
                ds = 0 if km < 1e-4 else max(0, int(math.floor((tf * km / spd) * 3600.0)))
                if ds < best_d:
                    best_d = ds
            min_dep_s[i] = best_d if best_d < 10**9 else 0

    # Canonical acyclic trip order
    order = sorted(range(n), key=lambda idx: (int(trips[idx]["start_s"]), int(trips[idx]["end_s"]), idx))
    st = [int(trips[idx]["start_s"]) for idx in order]
    en = [int(trips[idx]["end_s"]) for idx in order]
    dur = [en[i] - st[i] for i in range(n)]
    sa = [sa_idx[idx] for idx in order]
    sb = [sb_idx[idx] for idx in order]

    arcs_uvc: list[tuple[int, int, int]] = []
    try:
        import numpy as _np  # optional speedup; falls back to pure stdlib below

        st_arr = _np.array(st, dtype=_np.int64)
        dur_arr = _np.array(dur, dtype=_np.int64)
        sa_arr = _np.array(sa, dtype=_np.int32)
        dh_np = _np.array(dh_mat, dtype=_np.int64)
        has_np = _np.array(dh_has, dtype=bool)
        for u in range(n):
            eu = en[u]
            du = dur[u]
            v_start = max(u + 1, bisect.bisect_left(st, eu + min_lay))
            if v_start >= n:
                continue
            sav = sa_arr[v_start:]
            dhs_v = dh_np[sb[u], sav]
            sv_v = st_arr[v_start:]
            dv_v = dur_arr[v_start:]
            has_v = has_np[sb[u], sav]
            tot_v = du + dhs_v + dv_v
            eff_end = _np.where(has_v, eu + dhs_v, eu)
            idle_ub = sv_v - eff_end
            ok = (sv_v - eu >= dhs_v + min_lay) & (tot_v <= max_day) & ~((idle_ub < brk_len) & (tot_v > max_brk))
            if _np.any(ok):
                vs = _np.flatnonzero(ok) + v_start
                for vi, c_dhs in zip(vs.tolist(), dhs_v[ok].tolist()):
                    arcs_uvc.append((u, vi, c_dhs))
    except ImportError:
        for u in range(n):
            eu = en[u]
            du = dur[u]
            sbu = sb[u]
            row_u = dh_mat[sbu]
            hrow_u = dh_has[sbu]
            v_start = max(u + 1, bisect.bisect_left(st, eu + min_lay))
            du_rem_day = max_day - du
            for v in range(v_start, n):
                dv = dur[v]
                if dv > du_rem_day:
                    continue
                sv = st[v]
                sav = sa[v]
                dhs = row_u[sav]
                if sv - eu < dhs + min_lay:
                    continue
                if du + dhs + dv > max_day:
                    continue
                eff_end_lb = (eu + dhs) if hrow_u[sav] else eu
                idle_ub = sv - eff_end_lb
                if idle_ub < brk_len and du + dhs + dv > max_brk:
                    continue
                arcs_uvc.append((u, v, dhs))

    def _solve_with_chain_cap(chain_cap: int | None) -> tuple[bool, int]:
        smcf = min_cost_flow.SimpleMinCostFlow()
        bypass_in = 2 * n
        bypass_out = 2 * n + 1
        for u in range(n):
            smcf.set_node_supply(u, 1)
            smcf.set_node_supply(n + u, -1)
        smcf.set_node_supply(bypass_in, 0)
        if chain_cap is not None:
            smcf.set_node_supply(bypass_out, 0)
            smcf.add_arc_with_capacity_and_unit_cost(bypass_in, bypass_out, int(chain_cap), 0)
            b_out_node = bypass_out
        else:
            b_out_node = bypass_in
        for u, v, dhs in arcs_uvc:
            smcf.add_arc_with_capacity_and_unit_cost(u, n + v, 1, dhs)
        for u in range(n):
            smcf.add_arc_with_capacity_and_unit_cost(u, bypass_in, 1, min_dep_s[sb[u]])
            smcf.add_arc_with_capacity_and_unit_cost(b_out_node, n + u, 1, min_dep_s[sa[u]])
        status = smcf.solve()
        if status != smcf.OPTIMAL:
            return False, 0
        return True, int(smcf.optimal_cost())

    ok0, nontrip_s0 = _solve_with_chain_cap(None)
    if not ok0:
        return lb_trips_only, lb_trips_only, round(total_trip_s / 3600.0, 2)

    min_total_s = total_trip_s + nontrip_s0
    lb_hours = max(lb_trips_only, int(math.ceil(min_total_s / max_day)))
    lb_cand = max(base_lb, lb_hours)

    # Tighten when enforcing <= lb_cand chains increases unavoidable deadhead hours past lb_cand * max_day
    for _ in range(8):
        ok_k, nt_k = _solve_with_chain_cap(lb_cand)
        if not ok_k:
            lb_cand += 1
            continue
        tot_k = total_trip_s + nt_k
        if tot_k > lb_cand * max_day:
            min_total_s = max(min_total_s, tot_k)
            lb_cand += 1
        else:
            min_total_s = max(min_total_s, tot_k)
            break

    lb_hours = max(lb_hours, lb_cand if lb_cand > base_lb else lb_hours)
    return lb_trips_only, lb_hours, round(min_total_s / 3600.0, 2)


def uncapped_path_cover_lb(trips: list[dict[str, Any]], params: dict[str, Any]) -> int:
    """Standalone uncapped R6 maximum bipartite path-cover lower bound (no solver imports)."""
    n = len(trips)
    if n <= 1:
        return n
    if n > 2500:
        return concurrency_sweep(trips)
    try:
        import numpy as np
        from ortools.graph.python import min_cost_flow  # type: ignore
    except Exception as exc:
        _LOGGER.warning("bound: uncapped_path_cover fallback (%s)", exc)
        return concurrency_sweep(trips)

    tf = float(params.get("time_factor", 1.2))
    spd = float(params.get("speed_kmh", 24.0))
    min_lay = int(params.get("min_layover_s", 300)) + int(params.get("recovery_s", 0))  # R6 + R11
    max_dh_s = int(params.get("max_deadhead_s", 3600))

    stop_keys: list[tuple[float, float, str, str]] = []
    stop_map: dict[tuple[float, float, str, str], int] = {}
    sa = np.zeros(n, dtype=np.int32)
    sb = np.zeros(n, dtype=np.int32)
    starts = np.zeros(n, dtype=np.int64)
    ends = np.zeros(n, dtype=np.int64)
    for i, t in enumerate(trips):
        starts[i] = int(t["start_s"])
        ends[i] = int(t["end_s"])
        ka = (float(t["start_lat"]), float(t["start_lon"]), str(t.get("start_stop", "")), "")
        kb = (float(t["end_lat"]), float(t["end_lon"]), str(t.get("end_stop", "")), "")
        for arr, idx_v, key in ((sa, i, ka), (sb, i, kb)):
            si = stop_map.get(key)
            if si is None:
                si = len(stop_keys)
                stop_map[key] = si
                stop_keys.append(key)
            arr[idx_v] = si

    ns = len(stop_keys)
    dh_mat = np.zeros((ns, ns), dtype=np.int64)
    for i in range(ns):
        for j in range(ns):
            if stop_keys[i][2] and stop_keys[i][2] == stop_keys[j][2]:
                continue
            km = _hav_km(stop_keys[i][0], stop_keys[i][1], stop_keys[j][0], stop_keys[j][1])
            dh_mat[i, j] = 0 if km < 1e-6 else int(math.ceil((tf * km / spd) * 3600.0))

    gap = starts[None, :] - ends[:, None]
    dhs = dh_mat[sb[:, None], sa[None, :]]
    feas = (gap >= dhs + min_lay) & (dhs <= max_dh_s)
    ri, cj = np.where(feas)
    keep = ri < cj
    ri = ri[keep]
    cj = cj[keep]

    smcf = min_cost_flow.SimpleMinCostFlow()
    src = 2 * n
    snk = 2 * n + 1
    big_u = 10_000_000
    for i in range(n):
        smcf.add_arc_with_capacity_and_unit_cost(src, i, 1, 0)
        smcf.add_arc_with_capacity_and_unit_cost(n + i, snk, 1, 0)
        smcf.add_arc_with_capacity_and_unit_cost(i, snk, 1, big_u)
    for u, v in zip(ri.tolist(), cj.tolist()):
        smcf.add_arc_with_capacity_and_unit_cost(int(u), n + int(v), 1, 0)
    smcf.set_node_supply(src, n)
    smcf.set_node_supply(snk, -n)
    if smcf.solve() != smcf.OPTIMAL:
        return concurrency_sweep(trips)
    matched = sum(
        1 for a in range(smcf.num_arcs())
        if smcf.flow(a) > 0 and smcf.tail(a) < n and n <= smcf.head(a) < 2 * n
    )
    return n - matched


def lower_bound(plan: dict[str, Any], lb_cover: int | None = None) -> dict[str, Any]:
    """Compute LB from plan.json independently of solver code."""
    params = plan["params"]
    dropped = set(plan.get("dropped_trip_ids", []))
    trips = [t for t in plan["trips"] if t["id"] not in dropped]
    depots = plan.get("depots", [])

    conc = concurrency_sweep(trips)

    # Depot entry check (§9.7): if any trip cannot be reached from any depot at t >= 0, add 1
    unreachable = 0
    if params.get("require_depot", True) and depots:
        tf = float(params["time_factor"])
        spd = float(params["speed_kmh"])
        for t in trips:
            reachable = False
            for d in depots:
                km = _hav_km(float(d["lat"]), float(d["lon"]), float(t["start_lat"]), float(t["start_lon"]))
                s = 0 if km < 1e-6 else int(math.ceil((tf * km / spd) * 3600.0))
                if int(t["start_s"]) - s >= 0:
                    reachable = True
                    break
            if not reachable:
                unreachable += 1
    lb_entry = 1 if unreachable > 0 else 0

    bound_warnings: list[str] = []
    if lb_cover is None:
        lb_cover = uncapped_path_cover_lb(trips, params)
    # Valid R5 driving-hours floor: trip duration + unavoidable depot/inter-trip deadhead under R6 & R5
    base_lb = max(conc + lb_entry, int(lb_cover))
    lb_hours_trips, lb_hours, min_total_drive_h = _min_drive_hours_bound(
        trips, depots, params, base_lb, warnings_out=bound_warnings
    )

    lb_spread = spread_window_lb(trips, int(params.get("max_spread_s", 0) or 0))
    lb = max(base_lb, lb_hours, lb_spread)
    v = len(plan["chains"])
    gap_pct = round(((v - lb) / max(lb, 1)) * 100.0, 2)
    gap_conc_pct = round(((v - (conc + lb_entry)) / max(conc + lb_entry, 1)) * 100.0, 2)

    return {
        "vehicles": v,
        "lb_concurrency": conc,
        "lb_entry": lb_entry,
        "lb_hours": lb_hours,
        "lb_hours_trips_only": lb_hours_trips,
        "min_total_drive_hours": min_total_drive_h,
        "lb_cover": int(lb_cover),
        "lb_spread": int(lb_spread),
        "lb": lb,
        "gap_pct": gap_pct,
        "gap_pct_concurrency_only": gap_conc_pct,
        "unreachable_from_depot": unreachable,
        "valid": v >= lb,
        "warnings": bound_warnings,
        "note": "LB = max(concurrency+entry, ceil(min_R5_R6_drive_s / R5_limit), path_cover, R10 spread-window cover)",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="fleetkit-bound", description="Independent lower bound calculator")
    parser.add_argument("--plan", required=True, help="Path to plan.json")
    parser.add_argument("--out", required=True, help="Path to write bound.json")
    args = parser.parse_args(argv)

    plan_path = Path(args.plan)
    if not plan_path.exists():
        print(f"ERROR: plan file not found: {plan_path}", file=sys.stderr)
        return 3
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    res = lower_bound(plan)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(res, indent=2), encoding="utf-8")
    return 0 if res["valid"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
