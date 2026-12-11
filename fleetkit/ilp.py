"""Exact OR-Tools CP-SAT / ILP slice check with hard side rules R1..R11 (R12 meal window not modelled in the slice; it is off by default) (spec §9.6, F11)."""

from __future__ import annotations

import logging
import math
import os
import time
from dataclasses import dataclass, replace
from typing import Any

import numpy as np
from ortools.sat.python import cp_model

from fleetkit.bound import concurrency_sweep
from fleetkit.flow import chains_from_matching, solve_min_cost_flow
from fleetkit.model import ArcSet, NetworkContext, build_arcs, build_context
from fleetkit.repair import BuiltChain, RepairResult, params_from_cfg, repair_all, try_build

_LOGGER = logging.getLogger(__name__)


@dataclass
class SliceResult:
    trips: int
    routes: list[str]
    flow_chains: int
    flow_repaired_vehicles: int
    ilp_vehicles: int
    ilp_bound: int
    ilp_gap_pct: float
    status: str
    solve_seconds: float
    warning: str | None = None
    label: str = "dense_largest_routes"
    hinted: bool = True
    heuristic_vehicles: int | None = None
    gap_to_bound_pct: float | None = None


def select_slice_indices(ctx: NetworkContext, trip_cap: int, max_routes: int = 4) -> tuple[list[int], list[str]]:
    """Select a multi-route mixed slice (or single route if dense) up to ilp_trip_cap trips (§9.6)."""
    by_route: dict[str, list[int]] = {}
    for i, t in enumerate(ctx.trips):
        by_route.setdefault(t.route_id, []).append(i)

    routes_sorted = sorted(by_route.keys(), key=lambda r: (-len(by_route[r]), r))
    target_cap = min(trip_cap, 200)

    # Prefer multi-route mix (2..max_routes) when multiple routes >= 20 trips fit cleanly under target_cap
    if max_routes > 1 and len(routes_sorted) >= 2:
        medium = [r for r in routes_sorted if 20 <= len(by_route[r]) <= int(target_cap * 0.65)]
        chosen_idx: list[int] = []
        chosen_routes: list[str] = []
        for r in medium:
            grp = by_route[r]
            if len(chosen_routes) < max_routes and len(chosen_idx) + len(grp) <= target_cap:
                chosen_idx.extend(grp)
                chosen_routes.append(r)
        if len(chosen_routes) >= 2 and len(chosen_idx) >= 80:
            chosen_idx.sort()
            chosen_routes.sort()
            return chosen_idx, chosen_routes

    # Fallback: single large route >= 100 trips up to trip_cap
    for r in routes_sorted:
        if 100 <= len(by_route[r]) <= trip_cap:
            return sorted(by_route[r]), [r]

    # Otherwise pack routes up to target_cap
    chosen_idx = []
    chosen_routes = []
    for r in routes_sorted:
        grp = by_route[r]
        if len(chosen_idx) + len(grp) <= target_cap and (len(chosen_routes) < max(max_routes, 8) or len(chosen_idx) < 80):
            chosen_idx.extend(grp)
            chosen_routes.append(r)

    if not chosen_idx:
        r0 = routes_sorted[0]
        chosen_idx = by_route[r0][:trip_cap]
        chosen_routes = [r0]

    chosen_idx.sort()
    chosen_routes.sort()
    return chosen_idx, chosen_routes


def exact_ilp_slice(
    ctx: NetworkContext,
    cfg: dict[str, Any],
    warm_segments: list[BuiltChain] | None = None,
    prebuilt_arcs: ArcSet | None = None,
    *,
    indices: list[int] | None = None,
    label: str = "dense_largest_routes",
    use_hint: bool = True,
) -> SliceResult:
    """Solve an exact OR-Tools CP-SAT model on a <=ilp_trip_cap slice with rules R1..R11."""
    trip_cap = int(cfg["model"]["ilp_trip_cap"])
    max_routes = int(cfg["model"].get("ilp_slice_routes", 4))
    time_limit_s = float(cfg["model"]["ilp_time_limit_s"])
    if indices is None:
        idx, used_routes = select_slice_indices(ctx, trip_cap, max_routes=max_routes)
    else:
        idx = sorted(int(i) for i in indices)
        used_routes = sorted({ctx.trips[i].route_id for i in idx})
    n = len(idx)

    # Fast-path flow + repair on the exact same slice (projected from Relate prebuilt_arcs when available)
    if prebuilt_arcs is not None:
        g2l_map = {gi: li for li, gi in enumerate(idx)}
        idx_mask_arr = np.zeros(prebuilt_arcs.n, dtype=bool)
        idx_mask_arr[idx] = True
        in_slice = idx_mask_arr[prebuilt_arcs.from_idx] & idx_mask_arr[prebuilt_arcs.to_idx]
        sub_u = np.array([g2l_map[int(u)] for u in prebuilt_arcs.from_idx[in_slice].tolist()], dtype=np.int32)
        sub_v = np.array([g2l_map[int(v)] for v in prebuilt_arcs.to_idx[in_slice].tolist()], dtype=np.int32)
        arcs = ArcSet(
            n=n,
            from_idx=sub_u,
            to_idx=sub_v,
            cost_centi=prebuilt_arcs.cost_centi[in_slice],
            dh_s=prebuilt_arcs.dh_s[in_slice],
            dh_km=prebuilt_arcs.dh_km[in_slice],
            same_route=prebuilt_arcs.same_route[in_slice],
            same_stop=prebuilt_arcs.same_stop[in_slice],
            pairs_examined=int(n * (n - 1) // 2),
            build_seconds=0.0,
        )
    else:
        arcs = build_arcs(ctx, trip_indices=idx)
    matching = solve_min_cost_flow(arcs)
    chains_sub = chains_from_matching(matching.next_idx)
    local_chains = [[idx[x] for x in ch] for ch in chains_sub]
    P = params_from_cfg(cfg)
    rep = repair_all(ctx, P, local_chains, policy=str(cfg["model"]["repair_policy"]))
    slice_warning: str | None = None
    try:
        from fleetkit.optimize import optimize_chains

        sub_trips = [replace(ctx.trips[gi], seq=li) for li, gi in enumerate(idx)]
        ctx_sub = build_context(
            ctx.feed_id,
            ctx.service_date,
            ctx.day_type,
            sub_trips,
            ctx.stops,
            ctx.depots,
            cfg,
        )
        rep_sub = optimize_chains(ctx_sub, P, chains_sub, cfg, budget_s=4.0, prebuilt_arcs=arcs)
        charge_frac = float(cfg.get("electric", {}).get("charge_start_fraction", 0.35))
        mapped_segs = [
            try_build(ctx, P, [idx[li] for li in seg.ids], charge_frac=charge_frac)
            for seg in rep_sub.segments
        ]
        if mapped_segs and all(s.legal for s in mapped_segs) and len(mapped_segs) <= len(rep.segments):
            rep = RepairResult(
                segments=mapped_segs,
                splits=rep_sub.splits,
                splits_created=rep_sub.splits_created,
                merges_done=rep_sub.merges_done,
            )
    except Exception as exc:
        slice_warning = f"ILP slice pre-warm optimize failed (used base repaired slice): {exc}"
        _LOGGER.warning(slice_warning)
    if warm_segments is not None:
        idx_set = set(idx)
        slice_warm = [seg for seg in warm_segments if all(gi in idx_set for gi in seg.ids)]
        covered_warm = {gi for seg in slice_warm for gi in seg.ids}
        if covered_warm == idx_set and len(slice_warm) < len(rep.segments):
            rep = RepairResult(
                segments=slice_warm,
                splits=rep.splits,
                splits_created=rep.splits_created,
                merges_done=rep.merges_done,
            )
    flow_repaired = len(rep.segments)
    heuristic_v = flow_repaired

    trips_sub = [{"start_s": ctx.trips[gi].start_s, "end_s": ctx.trips[gi].end_s} for gi in idx]
    conc_lb = concurrency_sweep(trips_sub)
    hrs_lb = math.ceil(sum(t["end_s"] - t["start_s"] for t in trips_sub) / max(1, P.max_drive_day_s))
    lb_cut = max(conc_lb, hrs_lb, matching.chains)

    t0 = time.perf_counter()
    model = cp_model.CpModel()
    n_dep = len(ctx.depots)
    use_dep = bool(P.require_depot and n_dep > 0)
    same_dep = bool(P.require_same_depot and use_dep)

    max_brk = int(P.max_drive_before_break_s)
    brk_len = int(P.break_len_s)
    max_day = int(P.max_drive_day_s)
    range_100 = int(round(P.range_km * 100.0))

    dur = [int(ctx.trips[gi].end_s - ctx.trips[gi].start_s) for gi in idx]
    km100 = [int(round(ctx.trips[gi].km * 100.0)) for gi in idx]
    start_s = [int(ctx.trips[gi].start_s) for gi in idx]
    end_s = [int(ctx.trips[gi].end_s) for gi in idx]

    po_vars: dict[tuple[int, int], cp_model.IntVar] = {}
    pi_vars: dict[tuple[int, int], cp_model.IntVar] = {}
    po_s: dict[tuple[int, int], int] = {}
    po_km100: dict[tuple[int, int], int] = {}
    pi_s: dict[tuple[int, int], int] = {}
    pi_km100: dict[tuple[int, int], int] = {}

    if use_dep:
        for d in range(n_dep):
            for i, gi in enumerate(idx):
                sa = int(ctx.trip_stop_a[gi])
                sb = int(ctx.trip_stop_b[gi])
                ps = int(ctx.depot_s[d, sa])
                pk = int(round(float(ctx.depot_km[d, sa]) * 100.0))
                qs = int(ctx.depot_s[d, sb])
                qk = int(round(float(ctx.depot_km[d, sb]) * 100.0))
                if start_s[i] - ps >= 0 and ps + dur[i] <= max_brk and ps + dur[i] <= max_day and pk + km100[i] <= range_100:
                    po_vars[(d, i)] = model.NewBoolVar(f"po_{d}_{i}")
                    po_s[(d, i)] = ps
                    po_km100[(d, i)] = pk
                if qs + dur[i] <= max_brk and qs + dur[i] <= max_day and qk + km100[i] <= range_100:
                    pi_vars[(i, d)] = model.NewBoolVar(f"pi_{i}_{d}")
                    pi_s[(i, d)] = qs
                    pi_km100[(i, d)] = qk
    else:
        for i in range(n):
            po_vars[(0, i)] = model.NewBoolVar(f"po_0_{i}")
            pi_vars[(i, 0)] = model.NewBoolVar(f"pi_{i}_0")
            po_s[(0, i)] = 0
            po_km100[(0, i)] = 0
            pi_s[(i, 0)] = 0
            pi_km100[(i, 0)] = 0

    x_vars: list[cp_model.IntVar] = []
    in_arcs: list[list[int]] = [[] for _ in range(n)]
    out_arcs: list[list[int]] = [[] for _ in range(n)]
    arc_edges: list[tuple[int, int, int, int]] = []
    edge_var_by_uv: dict[tuple[int, int], cp_model.IntVar] = {}

    for u, v, dhs, dhk in zip(
        arcs.from_idx.tolist(),
        arcs.to_idx.tolist(),
        arcs.dh_s.tolist(),
        arcs.dh_km.tolist(),
    ):
        if dur[u] + int(dhs) + dur[v] > max_day:
            continue
        e_id = len(x_vars)
        xv = model.NewBoolVar(f"x_{u}_{v}")
        x_vars.append(xv)
        out_arcs[u].append(e_id)
        in_arcs[v].append(e_id)
        arc_edges.append((int(u), int(v), int(dhs), int(round(float(dhk) * 100.0))))
        edge_var_by_uv[(int(u), int(v))] = xv

    # Ensure arcs used by flow_repaired chains (e.g., long midday layovers) are also in the CP-SAT graph
    g2l_pre = {gi: li for li, gi in enumerate(idx)}
    for seg in rep.segments:
        l_ids = [g2l_pre[gi] for gi in seg.ids]
        for u, v in zip(l_ids, l_ids[1:]):
            if (u, v) not in edge_var_by_uv:
                gu, gv = idx[u], idx[v]
                sa = int(ctx.trip_stop_b[gu])
                sb = int(ctx.trip_stop_a[gv])
                dhs = int(ctx.dh_s[sa, sb])
                dhk = float(ctx.dh_km[sa, sb])
                e_id = len(x_vars)
                xv = model.NewBoolVar(f"x_{u}_{v}")
                x_vars.append(xv)
                out_arcs[u].append(e_id)
                in_arcs[v].append(e_id)
                arc_edges.append((u, v, dhs, int(round(dhk * 100.0))))
                edge_var_by_uv[(u, v)] = xv

    # R1: flow conservation
    for i in range(n):
        ins = [po_vars[(d, i)] for d in (range(n_dep) if use_dep else [0]) if (d, i) in po_vars]
        outs = [pi_vars[(i, d)] for d in (range(n_dep) if use_dep else [0]) if (i, d) in pi_vars]
        model.Add(sum(ins) + sum(x_vars[e] for e in in_arcs[i]) == 1)
        model.Add(sum(outs) + sum(x_vars[e] for e in out_arcs[i]) == 1)

    # R8/R9: single depot per chain
    if same_dep:
        dep_var = [model.NewIntVar(0, max(0, n_dep - 1), f"dep_{i}") for i in range(n)]
        for (d, i), pv in po_vars.items():
            model.Add(dep_var[i] == d).OnlyEnforceIf(pv)
        for (i, d), qv in pi_vars.items():
            model.Add(dep_var[i] == d).OnlyEnforceIf(qv)
        for e_id, (u, v, _, _) in enumerate(arc_edges):
            model.Add(dep_var[u] == dep_var[v]).OnlyEnforceIf(x_vars[e_id])

    # R3/R4/R5/R7 state tracking
    sb = [model.NewIntVar(0, max_brk, f"sb_{i}") for i in range(n)]
    day = [model.NewIntVar(0, max_day, f"day_{i}") for i in range(n)]
    dist = [model.NewIntVar(0, range_100, f"dist_{i}") for i in range(n)]

    for (d, i), pv in po_vars.items():
        model.Add(sb[i] == po_s[(d, i)] + dur[i]).OnlyEnforceIf(pv)
        model.Add(day[i] == po_s[(d, i)] + dur[i]).OnlyEnforceIf(pv)
        model.Add(dist[i] == po_km100[(d, i)] + km100[i]).OnlyEnforceIf(pv)

    for (i, d), qv in pi_vars.items():
        model.Add(sb[i] + pi_s[(i, d)] <= max_brk).OnlyEnforceIf(qv)
        model.Add(day[i] + pi_s[(i, d)] <= max_day).OnlyEnforceIf(qv)
        model.Add(dist[i] + pi_km100[(i, d)] <= range_100).OnlyEnforceIf(qv)

    # R10: duty spread. first[i] = pullout start time of the chain holding trip i.
    max_spread = int(P.max_spread_s)
    if max_spread > 0:
        first = [model.NewIntVar(-86400, 4 * 86400, f"first_{i}") for i in range(n)]
        for (d, i), pv in po_vars.items():
            model.Add(first[i] == start_s[i] - po_s[(d, i)]).OnlyEnforceIf(pv)
        for (i, d), qv in pi_vars.items():
            model.Add(end_s[i] + pi_s[(i, d)] - first[i] <= max_spread).OnlyEnforceIf(qv)
        for e_id, (u, v, _, _) in enumerate(arc_edges):
            model.Add(first[v] == first[u]).OnlyEnforceIf(x_vars[e_id])

    for e_id, (u, v, dhs, dhk100) in enumerate(arc_edges):
        xv = x_vars[e_id]
        idle = start_s[v] - end_s[u] - dhs
        if idle >= brk_len:
            model.Add(sb[u] + dhs <= max_brk).OnlyEnforceIf(xv)
            model.Add(sb[v] == dur[v]).OnlyEnforceIf(xv)
        else:
            model.Add(sb[v] == sb[u] + dhs + dur[v]).OnlyEnforceIf(xv)
        model.Add(day[v] == day[u] + dhs + dur[v]).OnlyEnforceIf(xv)
        model.Add(dist[v] == dist[u] + dhk100 + km100[v]).OnlyEnforceIf(xv)

    veh_expr = sum(po_vars.values())
    tot_drive_expr = (
        sum(dur)
        + sum(po_s[(d, i)] * pv for (d, i), pv in po_vars.items())
        + sum(pi_s[(i, d)] * qv for (i, d), qv in pi_vars.items())
        + sum(dhs * x_vars[e_id] for e_id, (_, _, dhs, _) in enumerate(arc_edges))
    )
    model.Add(tot_drive_expr <= max_day * veh_expr)
    model.Add(veh_expr >= lb_cut)

    # Warm-start hint from repaired flow solution so CP-SAT never returns worse than flow_repaired
    g2l = {gi: li for li, gi in enumerate(idx)}
    used_po: set[tuple[int, int]] = set()
    used_pi: set[tuple[int, int]] = set()
    used_x: set[tuple[int, int]] = set()
    all_hints_valid = True
    for seg in rep.segments:
        if not seg.legal:
            all_hints_valid = False
            break
        d = int(seg.depot_idx) if seg.depot_idx is not None else 0
        l_ids = [g2l[gi] for gi in seg.ids]
        if (d, l_ids[0]) not in po_vars or (l_ids[-1], d) not in pi_vars:
            all_hints_valid = False
            break
        used_po.add((d, l_ids[0]))
        used_pi.add((l_ids[-1], d))
        for a, b in zip(l_ids, l_ids[1:]):
            if (a, b) not in edge_var_by_uv:
                all_hints_valid = False
                break
            used_x.add((a, b))
        if not all_hints_valid:
            break
    if all_hints_valid and use_hint:
        for k, pv in po_vars.items():
            model.AddHint(pv, 1 if k in used_po else 0)
        for k, qv in pi_vars.items():
            model.AddHint(qv, 1 if k in used_pi else 0)
        for uv, xv in edge_var_by_uv.items():
            model.AddHint(xv, 1 if uv in used_x else 0)

    model.Minimize(veh_expr)
    solver = cp_model.CpSolver()
    solver.parameters.max_deterministic_time = min(time_limit_s, 20.0)  # deterministic, machine-independent
    solver.parameters.num_search_workers = 1
    solver.parameters.random_seed = int(cfg["sim"]["seed"])
    status_code = solver.Solve(model)
    elapsed = round(time.perf_counter() - t0, 3)

    if status_code in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        ilp_v = int(round(solver.ObjectiveValue()))
        ilp_bound = int(math.ceil(solver.BestObjectiveBound() - 1e-6))
        if status_code == cp_model.OPTIMAL:
            ilp_bound = ilp_v
        gap_pct = round(((flow_repaired - ilp_v) / max(ilp_v, 1)) * 100.0, 2)
        status_name = "OPTIMAL" if status_code == cp_model.OPTIMAL else "FEASIBLE"
    else:
        ilp_v = flow_repaired
        ilp_bound = lb_cut
        gap_pct = round(((flow_repaired - ilp_bound) / max(ilp_bound, 1)) * 100.0, 2)
        status_name = solver.StatusName(status_code)

    gap_bound = round(((heuristic_v - ilp_bound) / max(ilp_bound, 1)) * 100.0, 2)
    return SliceResult(
        trips=n,
        routes=used_routes,
        flow_chains=matching.chains,
        flow_repaired_vehicles=flow_repaired,
        ilp_vehicles=ilp_v,
        ilp_bound=ilp_bound,
        ilp_gap_pct=gap_pct,
        status=status_name,
        solve_seconds=elapsed,
        warning=slice_warning,
        label=label,
        hinted=bool(use_hint),
        heuristic_vehicles=heuristic_v,
        gap_to_bound_pct=gap_bound,
    )


def _worst_route_indices(ctx: NetworkContext, warm_segments: list[BuiltChain] | None, cap: int) -> list[int]:
    """Routes whose trips sit on the plan's highest-deadhead-per-trip chains, packed up to cap trips."""
    by_route: dict[str, list[int]] = {}
    for i, t in enumerate(ctx.trips):
        by_route.setdefault(t.route_id, []).append(i)
    score: dict[str, list[float]] = {}
    for seg in warm_segments or []:
        per = float(seg.deadhead_km) / max(1, len(seg.ids))
        for gi in seg.ids:
            score.setdefault(ctx.trips[gi].route_id, []).append(per)
    ranked = sorted(by_route, key=lambda r: (-(sum(score.get(r, [0.0])) / max(1, len(score.get(r, [0.0])))), r))
    out: list[int] = []
    for r in ranked:
        if len(out) + len(by_route[r]) <= cap:
            out.extend(by_route[r])
        if len(out) >= int(cap * 0.6):
            break
    return sorted(out) or sorted(by_route[ranked[0]][:cap])


def ilp_slice_table(
    ctx: NetworkContext,
    cfg: dict[str, Any],
    warm_segments: list[BuiltChain] | None = None,
    prebuilt_arcs: ArcSet | None = None,
    dense: SliceResult | None = None,
) -> list[dict[str, Any]]:
    """Three exact checks: dense largest routes (hinted), seeded random 10% (no hint), worst routes (no hint).

    Each row's gap_to_bound_pct compares the heuristic on that slice with CP-SAT's proven bound, so a
    0% row means the heuristic is provably minimal on that slice only. No row says anything about the
    whole plan; the whole-day statement rests on the lower bound.
    """
    import random as _random

    cap = min(int(cfg["model"]["ilp_trip_cap"]), 200)
    rows: list[SliceResult] = []
    rows.append(dense if dense is not None else exact_ilp_slice(ctx, cfg, warm_segments=warm_segments, prebuilt_arcs=prebuilt_arcs))
    rng = _random.Random(int(cfg["sim"]["seed"]))
    k = min(cap, max(20, int(round(0.10 * len(ctx.trips)))))
    rand_idx = sorted(rng.sample(range(len(ctx.trips)), k)) if len(ctx.trips) > k else list(range(len(ctx.trips)))
    rows.append(
        exact_ilp_slice(
            ctx, cfg, warm_segments=None, prebuilt_arcs=prebuilt_arcs, indices=rand_idx, label="random_10pct_seed42", use_hint=False
        )
    )
    rows.append(
        exact_ilp_slice(
            ctx,
            cfg,
            warm_segments=None,
            prebuilt_arcs=prebuilt_arcs,
            indices=_worst_route_indices(ctx, warm_segments, cap),
            label="worst_deadhead_routes",
            use_hint=False,
        )
    )
    total = max(1, len(ctx.trips))
    return [
        {
            "slice": r.label,
            "trips": r.trips,
            "share_of_day_pct": round(100.0 * r.trips / total, 1),
            "routes": len(r.routes),
            "hinted_with_plan": r.hinted,
            "status": r.status,
            "heuristic_vehicles": r.heuristic_vehicles,
            "cpsat_vehicles": r.ilp_vehicles,
            "cpsat_bound": r.ilp_bound,
            "gap_to_bound_pct": r.gap_to_bound_pct,
            "seconds": r.solve_seconds,
        }
        for r in rows
    ]
