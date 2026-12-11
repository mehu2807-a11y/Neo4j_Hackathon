"""Rule repair pass (spec §9.5) with 3 selectable policies and rule-ID split explanations."""

from __future__ import annotations

import bisect
from dataclasses import dataclass
from typing import Any

from fleetkit.model import NetworkContext, arc_cost_single, arc_feasible_single


@dataclass
class PlanParams:
    min_layover_s: int
    transfer_stop_s: int
    max_drive_before_break_s: int
    break_len_s: int
    max_drive_day_s: int
    require_depot: bool
    require_same_depot: bool
    range_km: float
    speed_kmh: float
    time_factor: float
    charge_s: int = 0
    recovery_s: int = 0
    max_spread_s: int = 0
    break_window_start_s: int = 0
    break_window_len_s: int = 0

    @property
    def turn_s(self) -> int:
        """R6 margin plus R11 recovery: minimum idle between a trip's arrival (plus deadhead) and the next departure."""
        return int(self.min_layover_s) + int(self.recovery_s)

    def to_dict(self) -> dict[str, Any]:
        return {
            "min_layover_s": self.min_layover_s,
            "transfer_stop_s": self.transfer_stop_s,
            "max_drive_before_break_s": self.max_drive_before_break_s,
            "break_len_s": self.break_len_s,
            "max_drive_day_s": self.max_drive_day_s,
            "require_depot": self.require_depot,
            "require_same_depot": self.require_same_depot,
            "range_km": self.range_km,
            "speed_kmh": self.speed_kmh,
            "time_factor": self.time_factor,
            "charge_s": self.charge_s,
            "recovery_s": self.recovery_s,
            "max_spread_s": self.max_spread_s,
            "break_window_start_s": self.break_window_start_s,
            "break_window_len_s": self.break_window_len_s,
        }


def params_from_cfg(cfg: dict[str, Any], **overrides: Any) -> PlanParams:
    r = cfg["rules"]
    m = cfg["model"]
    p = PlanParams(
        min_layover_s=int(r["min_layover_s"]),
        transfer_stop_s=int(r["transfer_stop_s"]),
        max_drive_before_break_s=int(r["max_drive_before_break_s"]),
        break_len_s=int(r["break_len_s"]),
        max_drive_day_s=int(r["max_drive_day_s"]),
        require_depot=bool(r["require_depot_start_end"]),
        require_same_depot=bool(r["require_same_depot"]),
        range_km=float(r["vehicle_range_km"]),
        speed_kmh=float(m["deadhead_speed_kmh"]),
        time_factor=float(m["time_factor"]),
        charge_s=0,
        recovery_s=int(r.get("recovery_s", 0)),
        max_spread_s=int(r.get("max_spread_s", 0)),
        break_window_start_s=int(r.get("break_window_start_s", 0)),
        break_window_len_s=int(r.get("break_window_len_s", 0)),
    )
    for k, v in overrides.items():
        setattr(p, k, v)
    return p


@dataclass
class BuiltChain:
    ids: list[int]
    depot_idx: int | None
    items: list[dict[str, Any]]
    violations: list[dict[str, str]]
    legal: bool
    drive_s: int
    break_s: int
    deadhead_km: float
    deadhead_s: int
    in_service_km: float
    total_km: float


def _stop_loc(ctx: NetworkContext, s_idx: int) -> list[float]:
    st = ctx.stops[s_idx]
    return [float(st.lat), float(st.lon)]


def _depot_loc(ctx: NetworkContext, d_idx: int) -> list[float]:
    dp = ctx.depots[d_idx]
    return [float(dp.lat), float(dp.lon)]


def build_chain_items(
    ctx: NetworkContext,
    P: PlanParams,
    ids: list[int],
    dep_idx: int | None,
    charge_frac: float = 0.35,
) -> list[dict[str, Any]]:
    """Construct concrete pullout/trip/deadhead/charge/pullin items for a trip sequence."""
    trips = ctx.trips
    items: list[dict[str, Any]] = []
    km_since = 0.0
    dep_id = ctx.depots[dep_idx].id if dep_idx is not None else None

    if P.require_depot and dep_idx is not None:
        s0 = int(ctx.trip_stop_a[ids[0]])
        ps = int(ctx.depot_s[dep_idx, s0])
        pkm = float(ctx.depot_km[dep_idx, s0])
        st = trips[ids[0]].start_s
        items.append(
            {
                "type": "pullout",
                "start_s": st - ps,
                "end_s": st,
                "km": pkm,
                "from": _depot_loc(ctx, dep_idx),
                "to": _stop_loc(ctx, s0),
                "to_stop": ctx.stops[s0].id,
                "depot_id": dep_id,
            }
        )
        km_since += pkm

    for q, ti in enumerate(ids):
        t = trips[ti]
        a = int(ctx.trip_stop_a[ti])
        b = int(ctx.trip_stop_b[ti])
        items.append(
            {
                "type": "trip",
                "trip_id": t.id,
                "route_id": t.route_id,
                "start_s": t.start_s,
                "end_s": t.end_s,
                "km": t.km,
                "from": _stop_loc(ctx, a),
                "to": _stop_loc(ctx, b),
                "from_stop": ctx.stops[a].id,
                "to_stop": ctx.stops[b].id,
            }
        )
        km_since += t.km

        if q + 1 < len(ids):
            nx = ids[q + 1]
            c = int(ctx.trip_stop_a[nx])
            gap = trips[nx].start_s - t.end_s
            charged = False
            if P.charge_s > 0 and P.require_depot and dep_idx is not None and km_since >= charge_frac * P.range_km:
                d1 = int(ctx.depot_s[dep_idx, b])
                d2 = int(ctx.depot_s[dep_idx, c])
                if gap >= d1 + P.charge_s + d2 + P.turn_s:
                    items.append(
                        {
                            "type": "deadhead",
                            "start_s": t.end_s,
                            "end_s": t.end_s + d1,
                            "km": float(ctx.depot_km[dep_idx, b]),
                            "from": _stop_loc(ctx, b),
                            "to": _depot_loc(ctx, dep_idx),
                            "from_stop": ctx.stops[b].id,
                            "depot_id": dep_id,
                        }
                    )
                    items.append(
                        {
                            "type": "charge",
                            "start_s": t.end_s + d1,
                            "end_s": t.end_s + d1 + P.charge_s,
                            "km": 0.0,
                            "from": _depot_loc(ctx, dep_idx),
                            "to": _depot_loc(ctx, dep_idx),
                            "depot_id": dep_id,
                        }
                    )
                    items.append(
                        {
                            "type": "deadhead",
                            "start_s": t.end_s + d1 + P.charge_s,
                            "end_s": t.end_s + d1 + P.charge_s + d2,
                            "km": float(ctx.depot_km[dep_idx, c]),
                            "from": _depot_loc(ctx, dep_idx),
                            "to": _stop_loc(ctx, c),
                            "to_stop": ctx.stops[c].id,
                            "depot_id": dep_id,
                        }
                    )
                    km_since = float(ctx.depot_km[dep_idx, c])
                    charged = True

            if not charged and (int(ctx.dh_s[b, c]) > 0 or float(ctx.dh_km[b, c]) > 0.0):
                items.append(
                    {
                        "type": "deadhead",
                        "start_s": t.end_s,
                        "end_s": t.end_s + int(ctx.dh_s[b, c]),
                        "km": float(ctx.dh_km[b, c]),
                        "from": _stop_loc(ctx, b),
                        "to": _stop_loc(ctx, c),
                        "from_stop": ctx.stops[b].id,
                        "to_stop": ctx.stops[c].id,
                        "same_name": bool(ctx.same_name[b, c]),
                    }
                )
                km_since += float(ctx.dh_km[b, c])

    if P.require_depot and dep_idx is not None:
        last_ti = ids[-1]
        lb = int(ctx.trip_stop_b[last_ti])
        d2 = dep_idx
        if not P.require_same_depot and len(ctx.depots) > 1:
            d2 = min(range(len(ctx.depots)), key=lambda di: (float(ctx.depot_km[di, lb]), di))
        items.append(
            {
                "type": "pullin",
                "start_s": trips[last_ti].end_s,
                "end_s": trips[last_ti].end_s + int(ctx.depot_s[d2, lb]),
                "km": float(ctx.depot_km[d2, lb]),
                "from": _stop_loc(ctx, lb),
                "to": _depot_loc(ctx, d2),
                "from_stop": ctx.stops[lb].id,
                "depot_id": ctx.depots[d2].id,
            }
        )
    return items


def break_window_ok(d_start: int, d_end: int, idle_spans: list[tuple[int, int]], P: PlanParams) -> bool:
    """R12: a duty that spans the whole meal window must hold a >= break_len_s idle period inside it."""
    wl = int(P.break_window_len_s)
    if wl <= 0:
        return True
    ws = int(P.break_window_start_s)
    we = ws + wl
    if d_start > ws or d_end < we:
        return True
    for a, b in idle_spans:
        if min(b, we) - max(a, ws) >= P.break_len_s:
            return True
    return False


def scan_items(items: list[dict[str, Any]], P: PlanParams) -> tuple[list[dict[str, str]], dict[str, Any]]:
    """Walk chain items in time order, enforcing R2, R3, R4, R5, R6, R7, R8."""
    viols: list[dict[str, str]] = []
    since = 0
    day = 0
    km_since = 0.0
    last_end: int | None = None
    max_short_idle = 0
    break_s = 0
    dh_km = 0.0
    dh_s = 0
    in_km = 0.0
    total_km = 0.0
    r3_done = False
    r7_done = False

    prev_end = -10**9
    last_trip_end: int | None = None
    between_end: int | None = None
    idle_spans: list[tuple[int, int]] = []

    for it in items:
        xs = int(it["start_s"])
        xe = int(it["end_s"])
        if xs < prev_end:
            viols.append({"rule": "R6", "detail": "item overlap"})
        prev_end = xe

        if it["type"] == "trip":
            if last_trip_end is not None:
                eff_end = between_end if between_end is not None else last_trip_end
                if xs - eff_end < P.min_layover_s:
                    viols.append({"rule": "R6", "detail": "insufficient layover"})
                elif xs - eff_end < P.turn_s:
                    viols.append({"rule": "R11", "detail": f"recovery {xs - eff_end - P.min_layover_s}s < {P.recovery_s}s"})
            last_trip_end = xe
            between_end = None
        elif last_trip_end is not None and it["type"] != "pullin":
            between_end = xe

        if it["type"] == "charge":
            km_since = 0.0
            continue

        if last_end is not None:
            idle = xs - last_end
            if idle > 0:
                idle_spans.append((last_end, xs))
            if idle >= P.break_len_s:
                since = 0
                max_short_idle = 0
                break_s += idle
            elif idle > max_short_idle:
                max_short_idle = idle

        dur = xe - xs
        since += dur
        day += dur
        km_since += float(it["km"])
        total_km += float(it["km"])
        if it["type"] == "trip":
            in_km += float(it["km"])
        else:
            dh_km += float(it["km"])
            dh_s += dur

        if since > P.max_drive_before_break_s and not r3_done:
            r3_done = True
            viols.append({"rule": "R4" if max_short_idle > 0 else "R3", "detail": f"drive_since_break={since}s"})
        if km_since > P.range_km + 1e-6 and not r7_done:
            r7_done = True
            viols.append({"rule": "R7", "detail": f"km_since={km_since:.2f}"})
        last_end = xe

    if day > P.max_drive_day_s:
        viols.append({"rule": "R5", "detail": f"day_drive={day}s"})

    if items:
        d_start = int(items[0]["start_s"])
        d_end = int(items[-1]["end_s"])
        if P.max_spread_s > 0 and d_end - d_start > P.max_spread_s:
            viols.append({"rule": "R10", "detail": f"spread={d_end - d_start}s"})
        if not break_window_ok(d_start, d_end, idle_spans, P):
            viols.append({"rule": "R12", "detail": "no break inside meal window"})

    if P.require_depot:
        if not items or items[0]["type"] != "pullout":
            viols.append({"rule": "R2", "detail": "missing pullout"})
        elif int(items[0]["start_s"]) < 0:
            viols.append({"rule": "R2", "detail": "pullout < 0"})
        if not items or items[-1]["type"] != "pullin":
            viols.append({"rule": "R2", "detail": "missing pullin"})
        elif P.require_same_depot and items[-1].get("depot_id") != items[0].get("depot_id"):
            viols.append({"rule": "R8", "detail": "different end depot"})

    stats = {
        "drive_s": day,
        "break_s": break_s,
        "deadhead_km": dh_km,
        "deadhead_s": dh_s,
        "in_service_km": in_km,
        "total_km": total_km,
    }
    return viols, stats


def try_build(
    ctx: NetworkContext,
    P: PlanParams,
    ids: list[int],
    charge_frac: float = 0.35,
) -> BuiltChain:
    """Build and evaluate a candidate chain across available depots (picking lowest deadhead legal depot)."""
    if not P.require_depot or not ctx.depots:
        items = build_chain_items(ctx, P, ids, None, charge_frac)
        viols, st = scan_items(items, P)
        return BuiltChain(
            ids=ids,
            depot_idx=None,
            items=items,
            violations=viols,
            legal=(len(viols) == 0),
            **st,
        )

    s0 = int(ctx.trip_stop_a[ids[0]])
    sN = int(ctx.trip_stop_b[ids[-1]])
    order = sorted(
        range(len(ctx.depots)),
        key=lambda d: (float(ctx.depot_km[d, s0]) + float(ctx.depot_km[d, sN]), d),
    )
    first: BuiltChain | None = None
    for d in order:
        items = build_chain_items(ctx, P, ids, d, charge_frac)
        viols, st = scan_items(items, P)
        cand = BuiltChain(
            ids=ids,
            depot_idx=d,
            items=items,
            violations=viols,
            legal=(len(viols) == 0),
            **st,
        )
        if cand.legal:
            return cand
        if first is None:
            first = cand
    assert first is not None
    return first


@dataclass
class RepairResult:
    segments: list[BuiltChain]
    splits: list[dict[str, Any]]
    splits_created: int
    merges_done: int


def repair_all(
    ctx: NetworkContext,
    P: PlanParams,
    flow_chains: list[list[int]],
    policy: str = "split_first_break",
    charge_frac: float = 0.35,
    do_merge: bool = True,
) -> RepairResult:
    """Split illegal flow chains, record rule-ID explanations, then merge/eliminate where legal."""
    trips = ctx.trips
    splits_raw: list[dict[str, Any]] = []
    segs: list[BuiltChain] = []

    relax_depot = PlanParams(**{**P.to_dict(), "require_depot": False})
    relax_same = PlanParams(**{**P.to_dict(), "require_same_depot": False})

    for ci, chain in enumerate(flow_chains):
        start = 0
        n_c = len(chain)
        while start < n_c:
            first_legal = try_build(ctx, P, [chain[start]], charge_frac)
            if not first_legal.legal:
                segs.append(first_legal)
                start += 1
                continue

            k = start
            last_legal = first_legal
            fail: BuiltChain | None = None
            fail_e = -1
            for e in range(start + 1, n_c):
                cand = try_build(ctx, P, chain[start : e + 1], charge_frac)
                if not cand.legal:
                    fail = cand
                    fail_e = e
                    break
                last_legal = cand
                k = e

            if fail is None:
                segs.append(last_legal)
                break

            # Select split point according to repair_policy
            cut = k + 1
            if policy != "split_first_break" and k > start:
                lo = start + max(1, (k + 1 - start) // 2)
                best_score = -1e18 if policy == "split_longest" else 1e18
                for x in range(lo, k + 2):
                    a = chain[x - 1]
                    b = chain[x]
                    sa = int(ctx.trip_stop_b[a])
                    sb = int(ctx.trip_stop_a[b])
                    if policy == "split_longest":
                        score = float(trips[b].start_s - trips[a].end_s - int(ctx.dh_s[sa, sb]))
                        if score >= best_score:
                            best_score = score
                            cut = x
                    else:  # lp_guided: cut where broken arc cost is highest (i.e. keep cheap flow arcs, break expensive ones)
                        score = -arc_cost_single(ctx, a, b)
                        if score <= best_score:
                            best_score = score
                            cut = x

            chosen = last_legal if cut == k + 1 else try_build(ctx, P, chain[start:cut], charge_frac)
            if not chosen.legal:
                cut = k + 1
                chosen = last_legal

            rules = sorted({v["rule"] for v in fail.violations})
            if P.require_depot and any(r in ("R3", "R5", "R7") for r in rules):
                if try_build(ctx, relax_depot, chain[start : fail_e + 1], charge_frac).legal:
                    rules = sorted(set(rules) | {"R2"})
                elif P.require_same_depot and try_build(ctx, relax_same, chain[start : fail_e + 1], charge_frac).legal:
                    rules = sorted(set(rules) | {"R8"})

            segs.append(chosen)
            splits_raw.append(
                {
                    "from_chain": ci + 1,
                    "at_trip_id": trips[chain[cut]].id,
                    "after_trip_id": trips[chain[cut - 1]].id,
                    "rules": rules,
                    "policy": policy,
                }
            )
            start = cut

    merges = 0
    if do_merge:
        # Pass 1: greedy merge of compatible segment pairs sorted by arc cost
        seg_ids = list(range(len(segs)))
        bad_pairs: set[tuple[int, int]] = set()
        next_key = len(segs)
        keyed: list[tuple[int, BuiltChain]] = list(zip(seg_ids, segs))

        while True:
            cands: list[tuple[float, int, int]] = []
            seg_by_key = {k: s for k, s in keyed}
            for kx, sx in keyed:
                lx = sx.ids[-1]
                lx_end = trips[lx].end_s
                for ky, sy in keyed:
                    if kx == ky:
                        continue
                    fy = sy.ids[0]
                    if trips[fy].start_s < lx_end:
                        continue
                    if sx.drive_s + sy.drive_s > P.max_drive_day_s + 7200:
                        continue
                    if (kx, ky) in bad_pairs or not arc_feasible_single(ctx, lx, fy):
                        continue
                    cands.append((arc_cost_single(ctx, lx, fy), kx, ky))
            if not cands:
                break
            cands.sort(key=lambda t: (t[0], t[1], t[2]))
            consumed: set[int] = set()
            merged_any = False
            for _, kx, ky in cands:
                if kx in consumed or ky in consumed:
                    continue
                sx = seg_by_key[kx]
                sy = seg_by_key[ky]
                joined = try_build(ctx, P, sx.ids + sy.ids, charge_frac)
                if not joined.legal:
                    bad_pairs.add((kx, ky))
                    continue
                consumed.add(kx)
                consumed.add(ky)
                keyed = [(k, s) for k, s in keyed if k not in (kx, ky)]
                keyed.append((next_key, joined))
                next_key += 1
                merges += 1
                merged_any = True
            if not merged_any:
                break

        # Pass 2: chain elimination (empty shortest chains by inserting trips into legal hosts, with 1-eviction fallback)
        def _try_insert(ids: list[int], t_idx: int) -> BuiltChain | None:
            pos = bisect.bisect_left(ids, t_idx)
            prev_t = ids[pos - 1] if pos > 0 else -1
            next_t = ids[pos] if pos < len(ids) else -1
            if (prev_t >= 0 and not arc_feasible_single(ctx, prev_t, t_idx)) or (
                next_t >= 0 and not arc_feasible_single(ctx, t_idx, next_t)
            ):
                return None
            cand = ids[:pos] + [t_idx] + ids[pos:]
            b = try_build(ctx, P, cand, charge_frac)
            return b if b.legal else None

        improved = True
        max_victim_len = 12 if len(keyed) <= 220 else 5
        max_eject_len = 12 if len(keyed) <= 50 else (8 if len(keyed) <= 220 else 0)
        while improved:
            improved = False
            keyed.sort(key=lambda kv: (len(kv[1].ids), kv[1].drive_s, kv[0]))
            order_keys = [k for k, _ in keyed]
            for v_key in order_keys:
                if len(keyed) < 2:
                    break
                v_pair = next(((i, s) for i, (k, s) in enumerate(keyed) if k == v_key), None)
                if v_pair is None:
                    continue
                _, v_seg = v_pair
                if len(v_seg.ids) > max_victim_len:
                    continue
                host_map: dict[int, BuiltChain] = {k: s for k, s in keyed if k != v_key}
                ok = True
                for t in v_seg.ids:
                    t_dur = trips[t].end_s - trips[t].start_s
                    t_km = trips[t].km
                    placed = False
                    # Best-deadhead insertion into a host with remaining daily driving & range capacity
                    best_ins_key: int | None = None
                    best_ins_seg: BuiltChain | None = None
                    best_ins_cost = (1e18, 1e18, 0)
                    for h_key, h_seg in host_map.items():
                        if h_seg.drive_s + t_dur > P.max_drive_day_s or h_seg.total_km + t_km > P.range_km:
                            continue
                        b_new = _try_insert(h_seg.ids, t)
                        if b_new is not None:
                            c = (b_new.deadhead_km - h_seg.deadhead_km, float(b_new.drive_s - h_seg.drive_s), h_key)
                            if c < best_ins_cost:
                                best_ins_cost = c
                                best_ins_key = h_key
                                best_ins_seg = b_new
                    if best_ins_key is not None and best_ins_seg is not None:
                        host_map[best_ins_key] = best_ins_seg
                        placed = True
                    if placed:
                        continue
                    # Depth-1 eviction: move 1 trip u from host h_key to another host h2 so t fits into h_key
                    if len(v_seg.ids) <= max_eject_len:
                        # Precompute candidate destinations h2 that could absorb trips cheaply
                        for h_key, h_seg in host_map.items():
                            h_ids = h_seg.ids
                            for ui, u in enumerate(h_ids):
                                u_dur = trips[u].end_s - trips[u].start_s
                                if h_seg.drive_s - u_dur + t_dur > P.max_drive_day_s:
                                    continue
                                if h_seg.total_km - trips[u].km + t_km > P.range_km:
                                    continue
                                if ui > 0 and ui < len(h_ids) - 1 and not arc_feasible_single(ctx, h_ids[ui - 1], h_ids[ui + 1]):
                                    continue
                                rem = h_ids[:ui] + h_ids[ui + 1 :]
                                b_host = _try_insert(rem, t)
                                if b_host is None:
                                    continue
                                best_h2_key: int | None = None
                                best_h2_seg: BuiltChain | None = None
                                best_h2_cost = (1e18, 1e18, 0)
                                for h2_key, h2_seg in host_map.items():
                                    if h2_key == h_key:
                                        continue
                                    if h2_seg.drive_s + u_dur > P.max_drive_day_s or h2_seg.total_km + trips[u].km > P.range_km:
                                        continue
                                    b_u = _try_insert(h2_seg.ids, u)
                                    if b_u is not None:
                                        c2 = (b_u.deadhead_km - h2_seg.deadhead_km, float(b_u.drive_s - h2_seg.drive_s), h2_key)
                                        if c2 < best_h2_cost:
                                            best_h2_cost = c2
                                            best_h2_key = h2_key
                                            best_h2_seg = b_u
                                if best_h2_key is not None and best_h2_seg is not None:
                                    host_map[h_key] = b_host
                                    host_map[best_h2_key] = best_h2_seg
                                    placed = True
                                    break
                                if placed:
                                    break
                            if placed:
                                break
                    if not placed:
                        ok = False
                        break
                if ok:
                    keyed = [(k, host_map[k]) for k, _ in keyed if k != v_key]
                    merges += 1
                    improved = True
                    break

        segs = [s for _, s in keyed]

    segs.sort(key=lambda s: (trips[s.ids[0]].start_s, trips[s.ids[0]].seq))
    last_trip_ids = {trips[s.ids[-1]].id for s in segs}
    effective_splits = [sp for sp in splits_raw if sp["after_trip_id"] in last_trip_ids]

    return RepairResult(
        segments=segs,
        splits=effective_splits,
        splits_created=len(splits_raw),
        merges_done=merges,
    )


def make_plan_dict(
    ctx: NetworkContext,
    P: PlanParams,
    rep: RepairResult,
    run_id: str = "run",
    scenario: str = "fleet_min",
    dropped_trip_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Assemble full plan.json dictionary consumed by standalone check.py, bound.py, robust.py, report.py."""
    trips = ctx.trips
    dropped = list(dropped_trip_ids or [])
    chains_out: list[dict[str, Any]] = []

    for cid, seg in enumerate(rep.segments, start=1):
        last_tid = trips[seg.ids[-1]].id
        binding = sorted({r for sp in rep.splits if sp["after_trip_id"] == last_tid for r in sp["rules"]})
        chains_out.append(
            {
                "id": cid,
                "depot_id": ctx.depots[seg.depot_idx].id if seg.depot_idx is not None else None,
                "trip_ids": [trips[ti].id for ti in seg.ids],
                "items": seg.items,
                "start_s": int(seg.items[0]["start_s"]),
                "end_s": int(seg.items[-1]["end_s"]),
                "drive_s": int(seg.drive_s),
                "deadhead_km": round(seg.deadhead_km, 4),
                "deadhead_s": int(seg.deadhead_s),
                "in_service_km": round(seg.in_service_km, 4),
                "break_s": int(seg.break_s),
                "legal": bool(seg.legal),
                "binding_rules": binding,
            }
        )

    return {
        "schema_version": "1.0",
        "run_id": run_id,
        "scenario": scenario,
        "feed": ctx.feed_id,
        "service_date": ctx.service_date,
        "day_type": ctx.day_type,
        "params": P.to_dict(),
        "depots": [
            {"id": d.id, "name": d.name, "lat": d.lat, "lon": d.lon}
            for d in ctx.depots
        ],
        "trips": [
            {
                "id": t.id,
                "route_id": t.route_id,
                "start_s": t.start_s,
                "end_s": t.end_s,
                "km": round(t.km, 6),
                "seq": t.seq,
                "start_lat": ctx.stops[int(ctx.trip_stop_a[i])].lat,
                "start_lon": ctx.stops[int(ctx.trip_stop_a[i])].lon,
                "end_lat": ctx.stops[int(ctx.trip_stop_b[i])].lat,
                "end_lon": ctx.stops[int(ctx.trip_stop_b[i])].lon,
                "start_stop": t.start_stop,
                "end_stop": t.end_stop,
                "start_stop_name": ctx.stops[int(ctx.trip_stop_a[i])].name,
                "end_stop_name": ctx.stops[int(ctx.trip_stop_b[i])].name,
                "block_id": t.block_id,
                "rider_weight": t.rider_weight,
            }
            for i, t in enumerate(trips)
        ],
        "dropped_trip_ids": dropped,
        "chains": chains_out,
        "splits": rep.splits,
    }
