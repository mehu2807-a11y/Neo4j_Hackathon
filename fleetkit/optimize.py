"""High-performance R1..R12 duty optimizer: DP splits, break-aware flow, Ruin-K eviction, 2-opt*, and Set Partitioning."""

from __future__ import annotations

import bisect
import random
from typing import Any

import numpy as np
from ortools.graph.python import min_cost_flow
from ortools.sat.python import cp_model

from fleetkit.model import ArcSet, NetworkContext, arc_feasible_single, build_arcs
from fleetkit.repair import (
    BuiltChain,
    PlanParams,
    RepairResult,
    break_window_ok,
    repair_all,
    try_build,
)

# Tuple representation for zero-allocation optimization:
# (trip_ids: list[int], deadhead_km: float, drive_s: int, depot_idx: int | None)
ChainTuple = tuple[list[int], float, int, int | None]


def fast_eval(ctx: NetworkContext, P: PlanParams, ids: list[int]) -> ChainTuple | None:
    """Zero-allocation exact R2..R8 legality & stats evaluator matching repair.scan_items."""
    if not ids:
        return None
    m = len(ids)
    t_st = ctx.trip_start
    t_en = ctx.trip_end
    sa_arr = ctx.trip_stop_a
    sb_arr = ctx.trip_stop_b
    dh_s = ctx.dh_s
    dh_km = ctx.dh_km
    dep_s = ctx.depot_s
    dep_km = ctx.depot_km
    trips = ctx.trips

    min_lay = P.turn_s
    max_brk = P.max_drive_before_break_s
    brk_len = P.break_len_s
    max_day = P.max_drive_day_s
    range_km = P.range_km
    max_spread = int(P.max_spread_s)

    mid_dh_s = 0
    mid_dh_km = 0.0
    in_km = 0.0
    for q in range(m):
        ti = ids[q]
        in_km += trips[ti].km
        if q + 1 < m:
            nx = ids[q + 1]
            b = int(sb_arr[ti])
            c = int(sa_arr[nx])
            dhs = int(dh_s[b, c])
            if int(t_st[nx]) - int(t_en[ti]) < dhs + min_lay:
                return None
            mid_dh_s += dhs
            mid_dh_km += float(dh_km[b, c])

    trip_dur = sum(int(t_en[ti]) - int(t_st[ti]) for ti in ids)
    base_day = trip_dur + mid_dh_s
    if base_day > max_day:
        return None
    base_km = in_km + mid_dh_km
    if base_km > range_km + 1e-6:
        return None

    n_dep = len(ctx.depots)
    first_ti = ids[0]
    last_ti = ids[-1]
    s0 = int(sa_arr[first_ti])
    sN = int(sb_arr[last_ti])
    t0_st = int(t_st[first_ti])

    dep_order: list[int | None] = (
        [None]
        if (not P.require_depot or n_dep == 0)
        else sorted(range(n_dep), key=lambda d: (float(dep_km[d, s0]) + float(dep_km[d, sN]), d))
    )

    for d in dep_order:
        if d is None:
            ps, pkm, qs, qkm = 0, 0.0, 0, 0.0
        else:
            ps = int(dep_s[d, s0])
            if t0_st - ps < 0:
                continue
            pkm = float(dep_km[d, s0])
            if P.require_same_depot or n_dep == 1:
                qs = int(dep_s[d, sN])
                qkm = float(dep_km[d, sN])
            else:
                d2 = int(np.argmin(dep_km[:, sN]))
                qs = int(dep_s[d2, sN])
                qkm = float(dep_km[d2, sN])

        tot_day = base_day + ps + qs
        if tot_day > max_day:
            continue
        if max_spread > 0 and (int(t_en[last_ti]) + qs) - (t0_st - ps) > max_spread:
            continue
        tot_km = base_km + pkm + qkm
        if tot_km > range_km + 1e-6:
            continue

        since = ps + (int(t_en[first_ti]) - t0_st)
        if since > max_brk:
            continue
        ok = True
        last_end = int(t_en[first_ti])
        for q in range(m - 1):
            ti = ids[q]
            nx = ids[q + 1]
            b = int(sb_arr[ti])
            c = int(sa_arr[nx])
            dhs = int(dh_s[b, c])
            if dhs > 0 or float(dh_km[b, c]) > 0.0:
                xs = int(t_en[ti])
                since += dhs
                if since > max_brk:
                    ok = False
                    break
                last_end = xs + dhs
            idle = int(t_st[nx]) - last_end
            if idle >= brk_len:
                since = 0
            since += int(t_en[nx]) - int(t_st[nx])
            if since > max_brk:
                ok = False
                break
            last_end = int(t_en[nx])
        if ok and since + qs <= max_brk:
            if P.break_window_len_s > 0 and not _window_ok_fast(ctx, P, ids, t0_st - ps, int(t_en[last_ti]) + qs):
                continue
            return (ids, mid_dh_km + pkm + qkm, tot_day, d)
    return None


def _window_ok_fast(ctx: NetworkContext, P: PlanParams, ids: list[int], d_start: int, d_end: int) -> bool:
    """R12 check on the idle spans between trips (deadhead placed right after each trip, as in build_chain_items)."""
    spans: list[tuple[int, int]] = []
    for q in range(len(ids) - 1):
        ti, nx = ids[q], ids[q + 1]
        b = int(ctx.trip_stop_b[ti])
        c = int(ctx.trip_stop_a[nx])
        a0 = int(ctx.trip_end[ti]) + int(ctx.dh_s[b, c])
        spans.append((a0, int(ctx.trip_start[nx])))
    return break_window_ok(d_start, d_end, spans, P)


def _best_insert(
    ctx: NetworkContext,
    P: PlanParams,
    ids: list[int],
    t: int,
    work_cb=None,
) -> ChainTuple | None:
    pos = bisect.bisect_left(ids, t)
    p = ids[pos - 1] if pos > 0 else -1
    nx = ids[pos] if pos < len(ids) else -1
    if p >= 0 and not arc_feasible_single(ctx, p, t):
        if work_cb is not None:
            work_cb[0] += 1
        return None
    if nx >= 0 and not arc_feasible_single(ctx, t, nx):
        if work_cb is not None:
            work_cb[0] += 1
        return None
    if work_cb is not None:
        work_cb[0] += 2 * len(ids) + 4
    return fast_eval(ctx, P, ids[:pos] + [t] + ids[pos:])


def dp_split_chain(
    ctx: NetworkContext,
    P: PlanParams,
    chain: list[int],
    charge_frac: float = 0.35,
) -> list[ChainTuple]:
    """Split an unconstrained flow chain into minimum legal R2..R8 segments via shortest-path DP."""
    m = len(chain)
    inf_state = (10**9, 1e18, 1e18)
    dp: list[tuple[int, float, float]] = [inf_state] * (m + 1)
    dp[0] = (0, 0.0, 0.0)
    prev = [-1] * (m + 1)
    segs: list[ChainTuple | None] = [None] * (m + 1)

    use_fast = P.charge_s == 0
    for i in range(m):
        if dp[i][0] >= 10**9:
            continue
        for j in range(i + 1, m + 1):
            sub = chain[i:j]
            ev = fast_eval(ctx, P, sub) if use_fast else None
            if not use_fast:
                b = try_build(ctx, P, sub, charge_frac)
                ev = (sub, b.deadhead_km, b.drive_s, b.depot_idx) if b.legal else None
            if ev is None:
                if j == i + 1:
                    b0 = try_build(ctx, P, sub, charge_frac)
                    if not b0.legal:
                        trip_obj = ctx.trips[sub[0]]
                        raise ValueError(
                            f"Trip {trip_obj.id} is illegal as a singleton chain under active rules: {b0.violations}"
                        )
                    cand = (dp[i][0] + 1, dp[i][1] + b0.deadhead_km, dp[i][2])
                    if cand < dp[j]:
                        dp[j] = cand
                        prev[j] = i
                        segs[j] = (sub, b0.deadhead_km, b0.drive_s, b0.depot_idx)
                break
            pen = ((P.max_drive_day_s - ev[2]) / 3600.0) ** 2
            cand = (dp[i][0] + 1, dp[i][1] + ev[1], dp[i][2] + pen)
            if cand < dp[j]:
                dp[j] = cand
                prev[j] = i
                segs[j] = ev

    out: list[ChainTuple] = []
    cur = m
    while cur > 0:
        seg = segs[cur]
        assert seg is not None
        out.append(seg)
        cur = prev[cur]
    out.reverse()
    return out


def solve_break_aware_flow(
    ctx: NetworkContext,
    P: PlanParams,
    arcs,
    *,
    dh_mult: float = 250.0,
    extra_wait_pen: float = 12.0,
    max_dh_s: int = 2400,
    break_bonus_s: float = 500.0,
    cross_peak_bonus_s: float = 220.0,
    same_stop_flow_bonus_s: float = 140.0,
    depot_weight: float = 0.45,
    slack_weight: float = 0.10,
    slack_target_s: int = 360,
) -> list[list[int]]:
    """Solve R4-break-aware, cross-peak-aware, delay-slack-regularized bipartite min-cost path cover."""
    from fleetkit.flow import chains_from_matching

    n = arcs.n
    if n == 0:
        return []
    n_dep = len(ctx.depots)
    min_po = ctx.depot_s[:, ctx.trip_stop_a].min(axis=0) if n_dep else np.zeros(n, dtype=np.int32)
    min_pi = ctx.depot_s[:, ctx.trip_stop_b].min(axis=0) if n_dep else np.zeros(n, dtype=np.int32)

    smcf = min_cost_flow.SimpleMinCostFlow()
    src, sink = 0, 2 * n + 1
    off_cost = 2_000_000
    for i in range(n):
        smcf.add_arc_with_capacity_and_unit_cost(src, 1 + i, 1, 0)
        smcf.add_arc_with_capacity_and_unit_cost(1 + i, sink, 1, off_cost)
        smcf.add_arc_with_capacity_and_unit_cost(1 + n + i, sink, 1, 0)

    a0 = smcf.num_arcs()
    starts = ctx.trip_start
    ends = ctx.trip_end
    dh_s_arr = arcs.dh_s
    mask = dh_s_arr <= max_dh_s
    us_a = arcs.from_idx[mask]
    vs_a = arcs.to_idx[mask]
    dhs_a = dh_s_arr[mask].astype(np.int64, copy=False)
    dhk_a = arcs.dh_km[mask]
    sr_a = arcs.same_route[mask]
    brk_len = int(P.break_len_s)
    min_lay = int(P.turn_s)

    gaps = starts[vs_a].astype(np.int64) - ends[us_a].astype(np.int64)
    idles = gaps - dhs_a
    costs = np.rint(dhk_a * dh_mult).astype(np.int64) + dhs_a - np.rint(depot_weight * (min_pi[us_a] + min_po[vs_a])).astype(np.int64)
    brk_mask = (idles >= brk_len) & (idles <= 5400)
    costs[brk_mask] -= int(round(break_bonus_s))
    if cross_peak_bonus_s > 0.0:
        cp_mask = (ends[us_a] <= 43200) & (starts[vs_a] >= 43200) & (idles >= brk_len) & (idles <= 7200)
        if np.any(cp_mask):
            costs[cp_mask] -= int(round(cross_peak_bonus_s))
    if same_stop_flow_bonus_s > 0.0:
        ss_mask = ctx.trip_stop_b[us_a] == ctx.trip_stop_a[vs_a]
        if np.any(ss_mask):
            costs[ss_mask] -= int(round(same_stop_flow_bonus_s))
    wait_mask = idles > 7200
    if np.any(wait_mask):
        costs[wait_mask] += np.rint(extra_wait_pen * (idles[wait_mask] - 7200) / 60.0).astype(np.int64)
    if slack_weight > 0.0 and slack_target_s > 0:
        slacks = idles - min_lay
        s_mask = slacks < int(slack_target_s)
        if np.any(s_mask):
            costs[s_mask] += np.rint(slack_weight * (int(slack_target_s) - slacks[s_mask])).astype(np.int64)
    costs[~sr_a] += 80
    units = off_cost - 150_000 + np.maximum(-140_000, costs)

    kept_uv: list[tuple[int, int]] = list(zip(us_a.tolist(), vs_a.tolist()))
    for (u, v), unit in zip(kept_uv, units.tolist()):
        smcf.add_arc_with_capacity_and_unit_cost(1 + u, 1 + n + v, 1, unit)

    smcf.set_node_supply(src, n)
    smcf.set_node_supply(sink, -n)
    smcf.solve()

    nxt = np.full(n, -1, dtype=np.int32)
    for idx_e, (u, v) in enumerate(kept_uv):
        if smcf.flow(a0 + idx_e) > 0:
            nxt[u] = v
    return chains_from_matching(nxt)


def greedy_bestfit_pack(ctx: NetworkContext, P: PlanParams) -> list[ChainTuple]:
    """Spread-aware best-fit construction: trips in start order, each appended to the legal open duty
    with the smallest idle gap (exact fast_eval, so R2-R11 hold), else a new duty is opened."""
    trips_order = sorted(range(len(ctx.trips)), key=lambda i: (int(ctx.trip_start[i]), i))
    duties: list[ChainTuple] = []
    for t in trips_order:
        st = int(ctx.trip_start[t])
        best_k, best_key, best_ev = -1, None, None
        for k, (ids, _, _, _) in enumerate(duties):
            last = ids[-1]
            if int(ctx.trip_end[last]) + P.turn_s > st:
                continue
            if P.max_spread_s > 0 and st - int(ctx.trip_start[ids[0]]) > P.max_spread_s:
                continue
            ev = fast_eval(ctx, P, ids + [t])
            if ev is None:
                continue
            key = (st - int(ctx.trip_end[last]), k)
            if best_key is None or key < best_key:
                best_k, best_key, best_ev = k, key, ev
        if best_ev is not None:
            duties[best_k] = best_ev
        else:
            ev = fast_eval(ctx, P, [t])
            if ev is None:
                # Single trip infeasible from every depot: keep it (repair/check will report it).
                ev = ([t], 0.0, int(ctx.trip_end[t]) - st, None)
            duties.append(ev)
    return duties


def pass1_net_merge(ctx: NetworkContext, P: PlanParams, tups: list[ChainTuple]) -> list[ChainTuple]:
    """Merge compatible tail-to-head chain pairs sorted by net deadhead km reduction."""
    trips = ctx.trips
    keyed = list(enumerate(tups))
    nxt = len(keyed)
    bad: set[tuple[int, int]] = set()
    max_dh_s = int(ctx.cfg["model"]["max_deadhead_s"])

    while True:
        smap = dict(keyed)
        cands: list[tuple[float, int, int]] = []
        for kx, (idx_x, _, drv_x, dep_x) in keyed:
            lx = idx_x[-1]
            lx_en = trips[lx].end_s
            sb_x = int(ctx.trip_stop_b[lx])
            po_x = float(ctx.depot_km[dep_x, sb_x]) if dep_x is not None else 0.0
            for ky, (idx_y, _, drv_y, dep_y) in keyed:
                if kx == ky or (kx, ky) in bad:
                    continue
                fy = idx_y[0]
                if trips[fy].start_s < lx_en or drv_x + drv_y - 600 > P.max_drive_day_s:
                    continue
                sa_y = int(ctx.trip_stop_a[fy])
                dhs_val = int(ctx.dh_s[sb_x, sa_y])
                if dhs_val > max_dh_s or trips[fy].start_s - lx_en < dhs_val + P.turn_s:
                    continue
                po_y = float(ctx.depot_km[dep_y, sa_y]) if dep_y is not None else 0.0
                est = float(ctx.dh_km[sb_x, sa_y]) - po_x - po_y
                cands.append((est, kx, ky))
        if not cands:
            break
        cands.sort()
        used: set[int] = set()
        merged = False
        for _, kx, ky in cands:
            if kx in used or ky in used:
                continue
            cand_ids = smap[kx][0] + smap[ky][0]
            ev = fast_eval(ctx, P, cand_ids)
            if ev is None:
                bad.add((kx, ky))
                continue
            used.add(kx)
            used.add(ky)
            keyed = [(k, s) for k, s in keyed if k not in (kx, ky)]
            keyed.append((nxt, ev))
            nxt += 1
            merged = True
        if not merged:
            break
    return [s for _, s in keyed]


def greedy_r4_pack(ctx: NetworkContext, P: PlanParams, arcs, mode: int = 0) -> list[ChainTuple]:
    """Construct legal R2..R8 chains greedily in time order with R4 break bias."""
    n = len(ctx.trips)
    trips = ctx.trips
    adj: list[list[tuple[float, int]]] = [[] for _ in range(n)]
    for u, v, dhs, dhk in zip(
        arcs.from_idx.tolist(), arcs.to_idx.tolist(), arcs.dh_s.tolist(), arcs.dh_km.tolist()
    ):
        gap = trips[v].start_s - trips[u].end_s
        idle = gap - int(dhs)
        sc = float(dhk) * 100.0 + float(dhs) * 0.5 + (0.0 if ctx.trip_route[u] == ctx.trip_route[v] else 15.0)
        if mode == 1:
            sc += float(idle) * 0.02
        elif mode == 2:
            sc += -250.0 if P.break_len_s <= idle <= 5400 else float(idle) * 0.02
        adj[u].append((sc, v))
    for i in range(n):
        adj[i].sort()
        adj[i] = adj[i][:30]

    unassigned = [True] * n
    out: list[ChainTuple] = []
    for s0 in range(n):
        if not unassigned[s0]:
            continue
        unassigned[s0] = False
        seq = [s0]
        cur = fast_eval(ctx, P, seq)
        if cur is None:
            b0 = try_build(ctx, P, seq)
            cur = (seq, b0.deadhead_km, b0.drive_s, b0.depot_idx)
        while True:
            last = seq[-1]
            best_v: int | None = None
            best_ev: ChainTuple | None = None
            checked = 0
            for _, v in adj[last]:
                if not unassigned[v]:
                    continue
                checked += 1
                if checked > 15:
                    break
                if (
                    cur[2] + int(ctx.dh_s[ctx.trip_stop_b[last], ctx.trip_stop_a[v]]) + (trips[v].end_s - trips[v].start_s)
                    > P.max_drive_day_s
                ):
                    continue
                ev = fast_eval(ctx, P, seq + [v])
                if ev is not None:
                    best_v = v
                    best_ev = ev
                    break
            if best_v is None or best_ev is None:
                break
            unassigned[best_v] = False
            seq.append(best_v)
            cur = best_ev
        out.append(cur)
    return out


def _polish_deadhead(
    ctx: NetworkContext,
    P: PlanParams,
    segs_in: list[ChainTuple],
    deadline: float | None = None,  # unused; kept for call compatibility (work counters only)
    pool_cb=None,
    max_work: int = 800_000,
) -> list[ChainTuple]:
    """Deterministically cut deadhead via relaxed 1-relocate, 2-trip loop relocate, 2-opt*, and 1-for-1 trip swap."""
    trips = ctx.trips
    segs = list(segs_in)
    pwork = [0]
    for _ in range(4):
        if pwork[0] >= max_work:
            break
        moved = False
        order_ci = sorted(range(len(segs)), key=lambda i: (-segs[i][1], segs[i][0]))

        # 1. Single-trip relocation (allows slight removal increase rem_gain >= -1.0 when net gain >= 0.08 km)
        for ci in order_ci:
            if pwork[0] >= max_work:
                break
            s_ids, s_dhk, _, _ = segs[ci]
            if len(s_ids) <= 1 or s_dhk < 0.25:
                continue
            for ui in range(len(s_ids)):
                t = s_ids[ui]
                if 0 < ui < len(s_ids) - 1 and not arc_feasible_single(ctx, s_ids[ui - 1], s_ids[ui + 1]):
                    pwork[0] += 1
                    continue
                rem = s_ids[:ui] + s_ids[ui + 1 :]
                pwork[0] += 2 * len(rem) + 4
                ev_r = fast_eval(ctx, P, rem)
                if ev_r is None:
                    continue
                rem_gain = s_dhk - ev_r[1]
                if rem_gain < -1.0:
                    continue
                td = trips[t].end_s - trips[t].start_s
                best_j, best_bj, best_save = -1, None, 0.08
                for cj in range(len(segs)):
                    pwork[0] += 1
                    if cj == ci:
                        continue
                    j_ids, j_dhk, j_drv, _ = segs[cj]
                    if j_drv + td > P.max_drive_day_s + 2400:
                        continue
                    if rem_gain <= 0.0 and j_dhk < 0.08:
                        continue
                    bj = _best_insert(ctx, P, j_ids, t, work_cb=pwork)
                    if bj is not None:
                        save = rem_gain - (bj[1] - j_dhk)
                        if save > best_save:
                            best_save, best_j, best_bj = save, cj, bj
                if best_j >= 0 and best_bj is not None:
                    segs[ci], segs[best_j] = ev_r, best_bj
                    if pool_cb is not None:
                        pool_cb([ev_r, best_bj])
                    moved = True
                    break

        # 2. Two-trip consecutive loop relocation
        for ci in order_ci[:50]:
            if pwork[0] >= max_work:
                break
            s_ids, s_dhk, _, _ = segs[ci]
            if len(s_ids) < 3 or s_dhk < 1.5:
                continue
            for ui in range(len(s_ids) - 1):
                t1, t2 = s_ids[ui], s_ids[ui + 1]
                if 0 < ui and ui + 2 < len(s_ids) and not arc_feasible_single(ctx, s_ids[ui - 1], s_ids[ui + 2]):
                    continue
                ev_r = fast_eval(ctx, P, s_ids[:ui] + s_ids[ui + 2 :])
                if ev_r is None:
                    continue
                rem_gain = s_dhk - ev_r[1]
                if rem_gain < 0.8:
                    continue
                t12_d = (trips[t1].end_s - trips[t1].start_s) + (trips[t2].end_s - trips[t2].start_s)
                best_j, best_bj, best_save = -1, None, 0.25
                for cj in range(len(segs)):
                    pwork[0] += 1
                    if cj == ci:
                        continue
                    j_ids, j_dhk, j_drv, _ = segs[cj]
                    if j_drv + t12_d > P.max_drive_day_s + 2400:
                        continue
                    pos1 = bisect.bisect_left(j_ids, t1)
                    if pos1 < len(j_ids) and j_ids[pos1] < t2:
                        continue
                    cand_j = j_ids[:pos1] + [t1, t2] + j_ids[pos1:]
                    pwork[0] += len(cand_j)
                    bj = fast_eval(ctx, P, cand_j)
                    if bj is not None:
                        save = rem_gain - (bj[1] - j_dhk)
                        if save > best_save:
                            best_save, best_j, best_bj = save, cj, bj
                if best_j >= 0 and best_bj is not None:
                    segs[ci], segs[best_j] = ev_r, best_bj
                    if pool_cb is not None:
                        pool_cb([ev_r, best_bj])
                    moved = True
                    break

        # 3. Tail exchange (2-opt*)
        m = len(segs)
        for ci in range(m):
            if pwork[0] >= max_work:
                break
            a_ids, a_dhk, _, _ = segs[ci]
            if len(a_ids) < 2:
                continue
            for cj in range(ci + 1, m):
                if pwork[0] >= max_work:
                    break
                b_ids, b_dhk, _, _ = segs[cj]
                if len(b_ids) < 2 or a_dhk + b_dhk < 0.5:
                    continue
                best_swap, best_new = None, a_dhk + b_dhk - 0.08
                for pa in range(1, len(a_ids)):
                    la, fa = a_ids[pa - 1], a_ids[pa]
                    for pb in range(1, len(b_ids)):
                        pwork[0] += 1
                        lb, fb = b_ids[pb - 1], b_ids[pb]
                        if trips[fb].start_s < trips[la].end_s + P.turn_s:
                            continue
                        if trips[fa].start_s < trips[lb].end_s + P.turn_s:
                            break
                        if not arc_feasible_single(ctx, la, fb) or not arc_feasible_single(ctx, lb, fa):
                            continue
                        ea = fast_eval(ctx, P, a_ids[:pa] + b_ids[pb:])
                        if ea is None or ea[1] > best_new:
                            continue
                        eb = fast_eval(ctx, P, b_ids[:pb] + a_ids[pa:])
                        if eb is not None and ea[1] + eb[1] < best_new:
                            best_new = ea[1] + eb[1]
                            best_swap = (ea, eb)
                if best_swap is not None:
                    segs[ci], segs[cj] = best_swap
                    if pool_cb is not None:
                        pool_cb(list(best_swap))
                    moved = True
                    break

        # 4. 1-for-1 trip exchange across high-deadhead chains
        if max_work >= 600_000:
            for ci in order_ci[:55]:
                if pwork[0] >= max_work:
                    break
                a_ids, a_dhk, a_drv, _ = segs[ci]
                if a_dhk < 0.5:
                    continue
                for cj in range(len(segs)):
                    if cj <= ci or pwork[0] >= max_work:
                        continue
                    b_ids, b_dhk, b_drv, _ = segs[cj]
                    if a_dhk + b_dhk < 1.0:
                        continue
                    best_pair, best_dh = None, a_dhk + b_dhk - 0.12
                    for ua_i, ta in enumerate(a_ids):
                        ta_d = trips[ta].end_s - trips[ta].start_s
                        if 0 < ua_i < len(a_ids) - 1 and not arc_feasible_single(ctx, a_ids[ua_i - 1], a_ids[ua_i + 1]):
                            continue
                        a_rem = a_ids[:ua_i] + a_ids[ua_i + 1 :]
                        for ub_i, tb in enumerate(b_ids):
                            pwork[0] += 1
                            tb_d = trips[tb].end_s - trips[tb].start_s
                            if abs(ta_d - tb_d) > 3600 or abs(trips[ta].start_s - trips[tb].start_s) > 10800:
                                continue
                            if (
                                a_drv - ta_d + tb_d > P.max_drive_day_s + 2400
                                or b_drv - tb_d + ta_d > P.max_drive_day_s + 2400
                            ):
                                continue
                            if 0 < ub_i < len(b_ids) - 1 and not arc_feasible_single(ctx, b_ids[ub_i - 1], b_ids[ub_i + 1]):
                                continue
                            b_rem = b_ids[:ub_i] + b_ids[ub_i + 1 :]
                            ea = _best_insert(ctx, P, a_rem, tb, work_cb=pwork)
                            if ea is None or ea[1] >= best_dh:
                                continue
                            eb = _best_insert(ctx, P, b_rem, ta, work_cb=pwork)
                            if eb is not None and ea[1] + eb[1] < best_dh:
                                best_dh = ea[1] + eb[1]
                                best_pair = (ea, eb)
                    if best_pair is not None:
                        segs[ci], segs[cj] = best_pair
                        if pool_cb is not None:
                            pool_cb(list(best_pair))
                        moved = True
                        break

        if not moved:
            break
    return segs


def _ruin_and_repack(
    ctx: NetworkContext,
    P: PlanParams,
    init_tups: list[ChainTuple],
    max_sec: float,
    pool: dict[tuple[int, ...], ChainTuple],
    *,
    polish_work: int = 800_000,
    max_stall: int = 5,
) -> list[ChainTuple]:
    """max_sec is a nominal work budget: it is converted to an integer pack count (no wall clock).

    Compress fleet count deterministically by single-chain eviction and Ruin-K-Into-(K-1) + 2-opt*."""
    packs_per_s = 150.0 if len(init_tups) > 130 else 70.0
    max_packs = max(60, int(round(max_sec * packs_per_s)))
    max_passes = 28 if len(init_tups) > 130 else 18
    if P.max_drive_day_s >= 86400 and max_sec <= 4.0:
        max_packs = 25
        max_passes = 4
    pack_calls = [0]
    trips = ctx.trips
    segs = list(init_tups)

    def _bi(ids: list[int], t: int) -> ChainTuple | None:
        return _best_insert(ctx, P, ids, t)

    def record(tups: list[ChainTuple]) -> None:
        for t in tups:
            k = tuple(t[0])
            prev = pool.get(k)
            if prev is None or t[1] < prev[1]:
                pool[k] = t

    record(segs)

    def try_pack(
        hosts: list[ChainTuple],
        rem_trips: list[int],
        max_new: int,
        max_dh_ins: float,
        seed: int,
    ) -> list[ChainTuple] | None:
        hmap = list(hosts)
        rng = random.Random(seed)
        order = sorted(rem_trips, key=lambda ti: (-(trips[ti].end_s - trips[ti].start_s), ti))
        if seed > 0:
            rng.shuffle(order)
            order.sort(key=lambda ti: (-(trips[ti].end_s - trips[ti].start_s) // 900, rng.random()))

        leftovers: list[int] = []
        for t in order:
            td = trips[t].end_s - trips[t].start_s
            best_hi, best_tup, best_c = -1, None, (1e18, 1e18)
            for hi, hseg in enumerate(hmap):
                if hseg[2] + td > P.max_drive_day_s + 2400:
                    continue
                bn = _bi(hseg[0], t)
                if bn is not None:
                    ddh = bn[1] - hseg[1]
                    if ddh <= max_dh_ins and (ddh, bn[2] - hseg[2]) < best_c:
                        best_c = (ddh, bn[2] - hseg[2])
                        best_hi = hi
                        best_tup = bn
            if best_hi >= 0 and best_tup is not None:
                hmap[best_hi] = best_tup
            else:
                leftovers.append(t)

        new_chains: list[ChainTuple] = []
        if leftovers:
            for t in sorted(leftovers):
                td = trips[t].end_s - trips[t].start_s
                best_ni, best_tup, best_c = -1, None, (1e18, 1e18)
                for ni, nseg in enumerate(new_chains):
                    if nseg[2] + td > P.max_drive_day_s + 2400:
                        continue
                    bn = _bi(nseg[0], t)
                    if bn is not None:
                        ddh = bn[1] - nseg[1]
                        if (ddh, bn[2] - nseg[2]) < best_c:
                            best_c = (ddh, bn[2] - nseg[2])
                            best_ni = ni
                            best_tup = bn
                if best_ni >= 0 and best_tup is not None:
                    new_chains[best_ni] = best_tup
                else:
                    ev = fast_eval(ctx, P, [t])
                    if ev is None:
                        return None
                    new_chains.append(ev)

            while len(new_chains) > max_new:
                new_chains.sort(key=lambda s: (len(s[0]), s[2]))
                vic = new_chains[0]
                if len(vic[0]) > 10:
                    break
                all_hosts = hmap + new_chains[1:]
                ok_v = True
                for t in vic[0]:
                    td = trips[t].end_s - trips[t].start_s
                    best_i, best_tup, best_c = -1, None, (1e18, 1e18)
                    for hi, hseg in enumerate(all_hosts):
                        if hseg[2] + td > P.max_drive_day_s + 2400:
                            continue
                        bn = _bi(hseg[0], t)
                        if bn is not None:
                            ddh = bn[1] - hseg[1]
                            if (ddh, bn[2] - hseg[2]) < best_c:
                                best_c = (ddh, bn[2] - hseg[2])
                                best_i = hi
                                best_tup = bn
                    if best_i >= 0 and best_tup is not None:
                        all_hosts[best_i] = best_tup
                    else:
                        placed = False
                        for hi, hseg in enumerate(all_hosts):
                            h_ids = hseg[0]
                            for ui, u in enumerate(h_ids):
                                ud = trips[u].end_s - trips[u].start_s
                                if hseg[2] - ud + td > P.max_drive_day_s + 2400:
                                    continue
                                if ui > 0 and ui < len(h_ids) - 1 and not arc_feasible_single(ctx, h_ids[ui - 1], h_ids[ui + 1]):
                                    continue
                                bh = _bi(h_ids[:ui] + h_ids[ui + 1 :], t)
                                if bh is None:
                                    continue
                                for h2i, h2seg in enumerate(all_hosts):
                                    if h2i == hi or h2seg[2] + ud > P.max_drive_day_s + 2400:
                                        continue
                                    bu = _bi(h2seg[0], u)
                                    if bu is not None:
                                        all_hosts[hi] = bh
                                        all_hosts[h2i] = bu
                                        placed = True
                                        break
                                if placed:
                                    break
                            if placed:
                                break
                        if not placed:
                            ok_v = False
                            break
                if ok_v:
                    hmap = all_hosts[: len(hmap)]
                    new_chains = all_hosts[len(hmap) :]
                else:
                    break

        res = hmap + new_chains
        return res if len(res) <= len(hosts) + max_new else None

    pass_no = 0
    stalled = 0
    while pass_no < max_passes and pack_calls[0] < max_packs:
        pass_no += 1
        segs.sort(key=lambda s: (s[2], len(s[0])))
        did = False
        for i in range(min(len(segs), 30)):
            if pack_calls[0] >= max_packs:
                break
            pack_calls[0] += 1
            res = try_pack(segs[:i] + segs[i + 1 :], segs[i][0], max_new=0, max_dh_ins=18.0, seed=pass_no)
            if res is not None:
                segs = res
                record(segs)
                did = True
                break
        if did:
            stalled = 0
            continue

        rng = random.Random(42 + pass_no)
        for k_ruin in (2, 3, 4, 6):
            if pack_calls[0] >= max_packs or len(segs) <= k_ruin:
                break
            csets: list[list[int]] = [
                list(range(k_ruin)),
                sorted(range(len(segs)), key=lambda idx: -segs[idx][1] / max(1, len(segs[idx][0])))[:k_ruin],
            ]
            weights = [max(0.2, (P.max_drive_day_s - s[2]) / 3600.0) + s[1] * 0.1 for s in segs]
            for _ in range(3):
                picked, avail = [], list(range(len(segs)))
                while len(picked) < k_ruin and avail:
                    r = rng.random() * sum(weights[a] for a in avail)
                    acc = 0.0
                    for ia, a in enumerate(avail):
                        acc += weights[a]
                        if acc >= r:
                            picked.append(avail.pop(ia))
                            break
                csets.append(sorted(picked))

            for rset in csets:
                if pack_calls[0] >= max_packs:
                    break
                rlook = set(rset)
                hosts = [segs[idx] for idx in range(len(segs)) if idx not in rlook]
                rem_tr = [ti for idx in rset for ti in segs[idx][0]]
                for md in (8.0, 20.0):
                    pack_calls[0] += 1
                    cand = try_pack(hosts, rem_tr, max_new=k_ruin - 1, max_dh_ins=md, seed=pass_no * 10 + k_ruin)
                    if cand is not None and (len(cand), sum(s[1] for s in cand)) < (len(segs), sum(s[1] for s in segs) - 0.1):
                        segs = cand
                        record(segs)
                        did = True
                        break
                if did:
                    break
            if did:
                break
        if did:
            stalled = 0
        else:
            stalled += 1
            if stalled >= max_stall and pass_no >= 10:
                break

    if polish_work <= 0:
        return segs
    return _polish_deadhead(ctx, P, segs, pool_cb=record, max_work=polish_work)


def _record_pool(pool: dict[tuple[int, ...], ChainTuple], tups: list[ChainTuple]) -> None:
    """Keep the minimum-deadhead ChainTuple for every visited trip subset in the pool."""
    for t in tups:
        k = tuple(t[0])
        prev = pool.get(k)
        if prev is None or t[1] < prev[1]:
            pool[k] = t


def _regret2_pack(
    ctx: NetworkContext,
    P: PlanParams,
    hosts_in: list[ChainTuple],
    rem_trips: list[int],
    *,
    max_new: int = 0,
    max_rescues: int = 12,
    seed: int = 0,
) -> list[ChainTuple] | None:
    """Deterministic cached Regret-2 insertion placing constrained trips into scarce hosts first."""
    trips = ctx.trips
    hmap = list(hosts_in)
    rem = sorted(rem_trips, key=lambda ti: (-(trips[ti].end_s - trips[ti].start_s), ti))
    if not rem:
        return hmap
    rng = random.Random(seed) if seed > 0 else None

    ins_cache: dict[int, list[tuple[float, ChainTuple] | None]] = {}
    for ti in rem:
        td = trips[ti].end_s - trips[ti].start_s
        row: list[tuple[float, ChainTuple] | None] = []
        for hseg in hmap:
            if hseg[2] + td > P.max_drive_day_s + 2400:
                row.append(None)
                continue
            bn = _best_insert(ctx, P, hseg[0], ti)
            if bn is None:
                row.append(None)
                continue
            sc = (bn[1] - hseg[1]) * 100.0 + (bn[2] - hseg[2]) * 0.015
            if rng is not None:
                sc *= 0.85 + 0.30 * rng.random()
            row.append((sc, bn))
        ins_cache[ti] = row

    new_chains: list[ChainTuple] = []
    rem_set = set(rem)
    rescues = 0

    def _refresh_host(hi: int, hseg: ChainTuple) -> None:
        for tq in rem_set:
            tdq = trips[tq].end_s - trips[tq].start_s
            if hseg[2] + tdq > P.max_drive_day_s + 2400:
                ins_cache[tq][hi] = None
                continue
            bnq = _best_insert(ctx, P, hseg[0], tq)
            ins_cache[tq][hi] = None if bnq is None else ((bnq[1] - hseg[1]) * 100.0 + (bnq[2] - hseg[2]) * 0.015, bnq)

    while rem_set:
        best_reg = -1e18
        ct, ch, cbn = -1, -1, None
        for ti in rem:
            if ti not in rem_set:
                continue
            c1, h1, b1 = 1e18, -1, None
            c2 = 1e18
            for hi, entry in enumerate(ins_cache[ti]):
                if entry is not None:
                    sc, bn = entry
                    if sc < c1:
                        c2 = c1
                        c1, h1, b1 = sc, hi, bn
                    elif sc < c2:
                        c2 = sc
            reg = (1e15 + (trips[ti].end_s - trips[ti].start_s)) if h1 < 0 else ((c2 - c1) + (trips[ti].end_s - trips[ti].start_s) * 0.04)
            if reg > best_reg:
                best_reg, ct, ch, cbn = reg, ti, h1, b1

        rem_set.remove(ct)
        if ch >= 0 and cbn is not None:
            hmap[ch] = cbn
            _refresh_host(ch, cbn)
            continue

        td = trips[ct].end_s - trips[ct].start_s
        best_ni, best_bn, best_sc = -1, None, 1e18
        for ni, nseg in enumerate(new_chains):
            if nseg[2] + td > P.max_drive_day_s + 2400:
                continue
            bn = _best_insert(ctx, P, nseg[0], ct)
            if bn is not None:
                sc = (bn[1] - nseg[1]) * 100.0 + (bn[2] - nseg[2]) * 0.015
                if sc < best_sc:
                    best_sc, best_ni, best_bn = sc, ni, bn
        if best_ni >= 0 and best_bn is not None:
            new_chains[best_ni] = best_bn
        elif len(new_chains) < max_new:
            ev = fast_eval(ctx, P, [ct])
            if ev is None:
                return None
            new_chains.append(ev)
        else:
            if rescues >= max_rescues:
                return None
            rescues += 1
            all_h = hmap + new_chains
            rescued = False
            for hi, hseg in enumerate(all_h):
                h_ids = hseg[0]
                for ui, u in enumerate(h_ids):
                    ud = trips[u].end_s - trips[u].start_s
                    if hseg[2] - ud + td > P.max_drive_day_s + 2400:
                        continue
                    if 0 < ui < len(h_ids) - 1 and not arc_feasible_single(ctx, h_ids[ui - 1], h_ids[ui + 1]):
                        continue
                    bh = _best_insert(ctx, P, h_ids[:ui] + h_ids[ui + 1 :], ct)
                    if bh is None:
                        continue
                    for h2i, h2seg in enumerate(all_h):
                        if h2i == hi or h2seg[2] + ud > P.max_drive_day_s + 2400:
                            continue
                        bu = _best_insert(ctx, P, h2seg[0], u)
                        if bu is not None:
                            all_h[hi] = bh
                            all_h[h2i] = bu
                            hmap = all_h[: len(hmap)]
                            new_chains = all_h[len(hmap) :]
                            for mod_idx in (hi, h2i):
                                if mod_idx < len(hmap):
                                    _refresh_host(mod_idx, hmap[mod_idx])
                            rescued = True
                            break
                    if rescued:
                        break
                if rescued:
                    break
            if not rescued:
                return None
    return hmap + new_chains


def _squeeze_evict(
    ctx: NetworkContext,
    P: PlanParams,
    segs_in: list[ChainTuple],
    pool: dict[tuple[int, ...], ChainTuple],
    max_outer: int = 5,
) -> list[ChainTuple]:
    """Deterministically unbalance 2-opt* tails to shrink weak chains and evict them cleanly."""
    trips = ctx.trips
    segs = list(segs_in)
    _record_pool(pool, segs)

    for _ in range(max_outer):
        segs.sort(key=lambda s: (s[2], len(s[0]), s[0]))
        improved = False
        for ci in range(min(len(segs), 35)):
            res = _regret2_pack(ctx, P, segs[:ci] + segs[ci + 1 :], segs[ci][0], max_new=0)
            if res is not None:
                segs = res
                _record_pool(pool, segs)
                improved = True
                break
        if improved:
            continue

        m = len(segs)
        best_sq: tuple[int, int, ChainTuple, ChainTuple] | None = None
        best_sc = 0.0
        for ci in range(min(m, 22)):
            a_ids, a_dhk, a_drv, _ = segs[ci]
            if len(a_ids) < 2:
                continue
            for cj in range(ci + 1, min(m, ci + 55)):
                b_ids, b_dhk, b_drv, _ = segs[cj]
                if len(b_ids) < 2:
                    continue
                cur_sq = a_drv * a_drv + b_drv * b_drv
                for pa in range(1, len(a_ids)):
                    la, fa = a_ids[pa - 1], a_ids[pa]
                    for pb in range(1, len(b_ids)):
                        lb, fb = b_ids[pb - 1], b_ids[pb]
                        if trips[fb].start_s < trips[la].end_s + P.turn_s:
                            continue
                        if trips[fa].start_s < trips[lb].end_s + P.turn_s:
                            break
                        if not arc_feasible_single(ctx, la, fb) or not arc_feasible_single(ctx, lb, fa):
                            continue
                        ea = fast_eval(ctx, P, a_ids[:pa] + b_ids[pb:])
                        if ea is None:
                            continue
                        eb = fast_eval(ctx, P, b_ids[:pb] + a_ids[pa:])
                        if eb is None:
                            continue
                        ddh = (ea[1] + eb[1]) - (a_dhk + b_dhk)
                        if ddh <= 3.5 and min(ea[2], eb[2]) < min(a_drv, b_drv) - 1800:
                            gain = ((ea[2] ** 2 + eb[2] ** 2) - cur_sq) / 1e7 - ddh * 2.5
                            if gain > best_sc:
                                best_sc = gain
                                best_sq = (ci, cj, ea, eb)
        if best_sq is None:
            break

        ci, cj, ea, eb = best_sq
        cand = list(segs)
        cand[ci], cand[cj] = ea, eb
        _record_pool(pool, [ea, eb])
        sh_i = ci if ea[2] <= eb[2] else cj
        ev_try = _regret2_pack(ctx, P, cand[:sh_i] + cand[sh_i + 1 :], cand[sh_i][0], max_new=0)
        if ev_try is not None:
            segs = ev_try
            _record_pool(pool, segs)
            continue

        sh = cand[sh_i]
        sh_mid = 0.5 * (trips[sh[0][0]].start_s + trips[sh[0][-1]].end_s)
        nbrs = sorted(
            range(len(cand)),
            key=lambda i: (
                0 if i == sh_i else 1,
                abs(0.5 * (trips[cand[i][0][0]].start_s + trips[cand[i][0][-1]].end_s) - sh_mid),
                cand[i][2],
            ),
        )[:12]
        nset = set(nbrs)
        sub = _ruin_and_repack(ctx, P, [cand[i] for i in nbrs], max_sec=0.6, pool=pool, polish_work=100_000, max_stall=2)
        if len(sub) < len(nbrs):
            segs = [cand[i] for i in range(len(cand)) if i not in nset] + sub
            _record_pool(pool, segs)
            continue
        break
    return segs


def _cluster_lns(
    ctx: NetworkContext,
    P: PlanParams,
    segs_in: list[ChainTuple],
    pool: dict[tuple[int, ...], ChainTuple],
    *,
    n_clusters: int = 4,
) -> list[ChainTuple]:
    """Focus Ruin-and-Repack + jittered Regret-2 over overlapping high-slack / high-deadhead neighborhoods."""
    best = list(segs_in)
    trips = ctx.trips
    k_target = 24 if len(trips) > 1000 else 20
    for cl_no in range(n_clusters):
        best.sort(key=lambda s: (s[2], -s[1] / max(1, len(s[0])), s[0]))
        an_i = cl_no % max(1, min(len(best), 6))
        an = best[an_i]
        an_mid = 0.5 * (trips[an[0][0]].start_s + trips[an[0][-1]].end_s)
        scored = sorted(
            range(len(best)),
            key=lambda i: (
                0 if i == an_i else 1,
                abs(0.5 * (trips[best[i][0][0]].start_s + trips[best[i][0][-1]].end_s) - an_mid) / 3600.0
                - best[i][1] * 0.25,
                i,
            ),
        )
        k_cl = min(len(best), k_target)
        cl_idx = set(scored[:k_cl])
        hosts = [best[i] for i in range(len(best)) if i not in cl_idx]
        sub = [best[i] for i in scored[:k_cl]]
        sub_opt = _ruin_and_repack(ctx, P, sub, max_sec=0.75, pool=pool, polish_work=100_000, max_stall=3)
        for rseed in (1, 2):
            if len(sub_opt) >= 4:
                rj = _regret2_pack(ctx, P, sub_opt[1:], sub_opt[0][0], max_new=0, seed=cl_no * 10 + rseed)
                if rj is not None:
                    sub_opt = rj
                    _record_pool(pool, sub_opt)
        if (len(sub_opt), sum(x[1] for x in sub_opt)) < (len(sub), sum(x[1] for x in sub) - 0.1):
            best = hosts + sub_opt
            best = _squeeze_evict(ctx, P, best, pool, max_outer=3)
            _record_pool(pool, best)
    return best


def _solve_set_partitioning(
    n_trips: int,
    pool: dict[tuple[int, ...], ChainTuple],
    seed: int = 42,
    time_lim: float = 5.0,
    warm_tups: list[ChainTuple] | None = None,
) -> list[ChainTuple] | None:
    """Solve deterministic single-worker warm-started Set Partitioning CP-SAT over the column pool."""
    cols = [pool[k] for k in sorted(pool.keys())]
    if not cols:
        return None
    warm_keys = {tuple(t[0]) for t in warm_tups} if warm_tups else set()
    if warm_tups:
        for t in warm_tups:
            if tuple(t[0]) not in pool:
                cols.append(t)

    model = cp_model.CpModel()
    x = [model.NewBoolVar(f"c_{ci}") for ci in range(len(cols))]
    by_t: list[list[int]] = [[] for _ in range(n_trips)]
    for ci, (ids, _, _, _) in enumerate(cols):
        for ti in ids:
            by_t[ti].append(ci)
    for ti in range(n_trips):
        if not by_t[ti]:
            return None
        model.Add(sum(x[ci] for ci in by_t[ti]) == 1)

    if warm_tups:
        for ci, (ids, _, _, _) in enumerate(cols):
            model.AddHint(x[ci], 1 if tuple(ids) in warm_keys else 0)
        model.Add(sum(x) <= len(warm_tups))

    model.Minimize(sum((100_000 + int(round(dhk * 100.0))) * x[ci] for ci, (_, dhk, _, _) in enumerate(cols)))
    solver = cp_model.CpSolver()
    # In OR-Tools CP-SAT, 0.25 deterministic units ~ 1.0 CPU second deterministically
    det_lim = max(0.15, float(time_lim) * 0.22)
    solver.parameters.max_deterministic_time = det_lim
    # No wall-clock limit: only CP-SAT deterministic time bounds the search (machine-independent result).
    solver.parameters.num_search_workers = 1
    solver.parameters.random_seed = int(seed)
    status = solver.Solve(model)
    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return [cols[ci] for ci in range(len(cols)) if solver.Value(x[ci])]
    return None


def _tuples_to_built(ctx: NetworkContext, P: PlanParams, tups: list[ChainTuple], charge_frac: float) -> list[BuiltChain]:
    segs: list[BuiltChain] = []
    for ids, _, _, _ in tups:
        b = try_build(ctx, P, ids, charge_frac=charge_frac)
        segs.append(b)
    segs.sort(key=lambda s: (ctx.trips[s.ids[0]].start_s, ctx.trips[s.ids[0]].seq))
    return segs


def optimize_chains(
    ctx: NetworkContext,
    P: PlanParams,
    flow_chains: list[list[int]],
    cfg: dict[str, Any],
    *,
    budget_s: float | None = None,
    prebuilt_arcs: ArcSet | None = None,
) -> RepairResult:
    """Deterministic R1..R12 duty optimizer: multi-weight flow, DP splits, Ruin-K, Regret-2 squeeze, cluster LNS, 2-opt*/swap polish, and CP-SAT Set Partitioning."""
    m_cfg = cfg.get("model", {})
    policy = str(m_cfg.get("repair_policy", "split_first_break"))
    charge_frac = float(cfg.get("electric", {}).get("charge_start_fraction", 0.35))
    seed = int(cfg.get("sim", {}).get("seed", 42))
    n = len(ctx.trips)
    # Nominal work budget (historically "seconds"); it only scales integer pack/pass counts and CP-SAT
    # deterministic time. No wall-clock reads decide the plan.
    tot_budget = float(
        m_cfg.get("optimize_work_budget", m_cfg.get("optimize_time_budget_s", 16.0)) if budget_s is None else budget_s
    )

    # Large-feed or electric fast path (> 2500 trips or charging windows active): repair_all cleanup
    if n > 2500 or P.charge_s > 0:
        return repair_all(ctx, P, flow_chains, policy=policy, charge_frac=charge_frac, do_merge=True)

    break_bonus = float(m_cfg.get("break_bonus_s", 500.0))
    cross_peak_bonus = float(m_cfg.get("cross_peak_bonus_s", 220.0))
    same_stop_bonus = float(m_cfg.get("same_stop_flow_bonus_s", 140.0))
    depot_w = float(m_cfg.get("depot_saving_weight", 0.45))
    slack_w = float(m_cfg.get("slack_reg_weight", 0.10))
    slack_target = int(m_cfg.get("slack_target_s", 360))
    lns_rounds = int(m_cfg.get("cluster_lns_rounds", 3))
    polish_budget = int(m_cfg.get("polish_work_budget", 1_000_000))
    scale = max(0.55, min(1.35, tot_budget / 16.0))

    # Use Relate-retrieved candidate graph when provided, else build arcs explicitly
    arcs_inf = prebuilt_arcs if prebuilt_arcs is not None else build_arcs(ctx, max_wait_s=10**9)

    dp_t = [t for ch in flow_chains for t in dp_split_chain(ctx, P, ch, charge_frac)]
    rep_base = repair_all(ctx, P, flow_chains, policy=policy, charge_frac=charge_frac, do_merge=False)
    base_tups = [(s.ids, s.deadhead_km, s.drive_s, s.depot_idx) for s in rep_base.segments]

    seeds: list[tuple[str, list[ChainTuple]]] = [
        ("dp_merge", pass1_net_merge(ctx, P, dp_t)),
        ("split_policy", pass1_net_merge(ctx, P, base_tups)),
    ]
    flow_configs = (
        [(250.0, 2400, break_bonus), (450.0, 1500, break_bonus)]
        if tot_budget <= 8.0
        else [(250.0, 2400, break_bonus), (450.0, 1500, break_bonus), (140.0, 3600, max(break_bonus, 680.0))]
    )
    for mult, mdh, brk_b in flow_configs:
        wchs = solve_break_aware_flow(
            ctx,
            P,
            arcs_inf,
            dh_mult=mult,
            extra_wait_pen=12.0,
            max_dh_s=mdh,
            break_bonus_s=brk_b,
            cross_peak_bonus_s=cross_peak_bonus,
            same_stop_flow_bonus_s=same_stop_bonus,
            depot_weight=depot_w,
            slack_weight=slack_w,
            slack_target_s=slack_target,
        )
        dp_w = [t for ch in wchs for t in dp_split_chain(ctx, P, ch, charge_frac)]
        seeds.append((f"wf_{int(mult)}", pass1_net_merge(ctx, P, dp_w)))
    greedy_modes = (0,) if tot_budget <= 8.0 else (0, 1, 2)
    for gm in greedy_modes:
        seeds.append((f"gp_{gm}", pass1_net_merge(ctx, P, greedy_r4_pack(ctx, P, arcs_inf, mode=gm))))

    if P.max_spread_s > 0:
        bf = greedy_bestfit_pack(ctx, P)
        if all(b[3] is not None or not P.require_depot for b in bf):
            seeds.append(("spread_bestfit", pass1_net_merge(ctx, P, bf)))

    pool: dict[tuple[int, ...], ChainTuple] = {}
    for _, s0 in seeds:
        _record_pool(pool, s0)

    best_s = min((s for _, s in seeds), key=lambda x: (len(x), sum(t[1] for t in x)))
    best_key = (len(best_s), sum(x[1] for x in best_s))

    if tot_budget <= 8.0:
        seed_budget = max(0.8, tot_budget * 0.14)
        for nm, s0 in seeds:
            if nm in ("dp_merge", "wf_250", "split_policy", "spread_bestfit"):
                r1 = _ruin_and_repack(ctx, P, s0, max_sec=seed_budget, pool=pool, polish_work=200_000, max_stall=3)
                k = (len(r1), sum(x[1] for x in r1))
                if k < best_key:
                    best_key, best_s = k, r1
        sp_sol = _solve_set_partitioning(n, pool, seed=seed, time_lim=max(0.8, tot_budget * 0.16), warm_tups=best_s)
        if sp_sol is not None and (len(sp_sol), sum(x[1] for x in sp_sol)) <= best_key:
            best_s = sp_sol
        final_tups = _ruin_and_repack(
            ctx, P, best_s, max_sec=max(1.2, tot_budget * 0.30), pool=pool, polish_work=350_000, max_stall=5
        )
    else:
        for nm, s0 in seeds:
            if nm in ("dp_merge", "wf_250", "wf_140", "split_policy", "spread_bestfit"):
                r1 = _ruin_and_repack(ctx, P, s0, max_sec=1.0 * scale, pool=pool, polish_work=180_000, max_stall=3)
                k = (len(r1), sum(x[1] for x in r1))
                if k < best_key:
                    best_key, best_s = k, r1

        best_s = _squeeze_evict(ctx, P, best_s, pool, max_outer=5)
        best_s = _cluster_lns(ctx, P, best_s, pool, n_clusters=max(1, lns_rounds))
        best_s = _ruin_and_repack(ctx, P, best_s, max_sec=1.35 * scale, pool=pool, polish_work=150_000, max_stall=3)
        best_s = _polish_deadhead(
            ctx,
            P,
            best_s,
            pool_cb=lambda ts: _record_pool(pool, ts),
            max_work=polish_budget,
        )
        # Reclaim deadhead driving headroom freed by polish into further chain reductions
        best_s = _squeeze_evict(ctx, P, best_s, pool, max_outer=4)
        best_s = _ruin_and_repack(ctx, P, best_s, max_sec=1.05 * scale, pool=pool, polish_work=80_000, max_stall=3)

        sp1 = _solve_set_partitioning(n, pool, seed=seed, time_lim=2.3 * scale, warm_tups=best_s)
        if sp1 is not None and (len(sp1), sum(x[1] for x in sp1)) < (len(best_s), sum(x[1] for x in best_s) - 1e-4):
            best_s = sp1

        best_s = _polish_deadhead(
            ctx,
            P,
            best_s,
            pool_cb=lambda ts: _record_pool(pool, ts),
            max_work=int(round(polish_budget * 0.75)),
        )
        final_tups = best_s

    sp_final = _solve_set_partitioning(
        n,
        pool,
        seed=seed,
        time_lim=(0.8 if tot_budget <= 8.0 else 1.7 * scale),
        warm_tups=final_tups,
    )
    if sp_final is not None and (len(sp_final), sum(x[1] for x in sp_final)) < (
        len(final_tups),
        sum(x[1] for x in final_tups) - 1e-4,
    ):
        final_tups = sp_final

    built = _tuples_to_built(ctx, P, final_tups, charge_frac=charge_frac)
    last_trip_ids = {ctx.trips[s.ids[-1]].id for s in built}
    effective_splits = [sp for sp in rep_base.splits if sp["after_trip_id"] in last_trip_ids]
    merges = max(0, rep_base.splits_created + len(flow_chains) - len(built))
    return RepairResult(
        segments=built,
        splits=effective_splits,
        splits_created=rep_base.splits_created,
        merges_done=merges,
    )
