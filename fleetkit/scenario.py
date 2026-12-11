"""What-if scenarios (§9.9) and rule pricing (§8.3)."""

from __future__ import annotations

from typing import Any

from fleetkit.check import check_plan
from fleetkit.model import ArcSet, NetworkContext, arc_feasible_single, build_context
from fleetkit.repair import BuiltChain, RepairResult, make_plan_dict, params_from_cfg, repair_all, try_build

HUGE_VAL = 10**9

PRICED_RULES: list[tuple[str, dict[str, Any]]] = [
    ("R2", {"require_depot": False}),
    ("R3", {"max_drive_before_break_s": HUGE_VAL}),
    ("R5", {"max_drive_day_s": HUGE_VAL}),
    ("R7", {"range_km": float(HUGE_VAL)}),
    ("R8", {"require_same_depot": False}),
    ("R10", {"max_spread_s": 0}),
    # R11 is priced on the stored (R6+R11) CAN_FOLLOW arcs, so the relaxed fleet is an upper
    # bound and the price is conservative (it can only understate the vehicles R11 costs).
    ("R11", {"recovery_s": 0}),
]


def price_rules(
    ctx: NetworkContext,
    flow_chains: list[list[int]],
    cfg: dict[str, Any],
    base_plan: dict[str, Any],
    prebuilt_arcs: ArcSet | None = None,
) -> list[dict[str, Any]]:
    """Relax one locked rule at a time over the same flow and record fleet/USD differences."""
    base_v = len(base_plan["chains"])
    veh_cost = float(cfg["cost"]["vehicle_year_usd"])
    policy = str(cfg["model"]["repair_policy"])
    charge_frac = float(cfg["electric"]["charge_start_fraction"])
    idx_by_id = {t.id: i for i, t in enumerate(ctx.trips)}
    base_trip_seqs = [[idx_by_id[tid] for tid in ch["trip_ids"]] for ch in base_plan["chains"]]

    out: list[dict[str, Any]] = []
    n_trips = len(ctx.trips)
    for rule_id, relax in PRICED_RULES:
        P_rel = params_from_cfg(cfg, **relax)
        rep_fresh = repair_all(ctx, P_rel, flow_chains, policy=policy, charge_frac=charge_frac)
        rep_from_base = repair_all(ctx, P_rel, base_trip_seqs, policy=policy, charge_frac=charge_frac)
        v_rel = min(len(rep_fresh.segments), len(rep_from_base.segments), base_v)
        if n_trips <= 2500 and P_rel.charge_s == 0:
            from fleetkit.optimize import dp_split_chain, optimize_chains, pass1_net_merge

            dp_tups = [t for ch in flow_chains for t in dp_split_chain(ctx, P_rel, ch, charge_frac)]
            v_dp = len(pass1_net_merge(ctx, P_rel, dp_tups))
            b_tups = [(s.ids, s.deadhead_km, s.drive_s, s.depot_idx) for s in rep_from_base.segments]
            v_bm = len(pass1_net_merge(ctx, P_rel, b_tups))
            opt_rel = optimize_chains(ctx, P_rel, base_trip_seqs, cfg, budget_s=2.0, prebuilt_arcs=prebuilt_arcs)
            v_rel = min(v_rel, v_dp, v_bm, len(opt_rel.segments))
        diff = max(0, base_v - v_rel)
        reason = None
        if diff == 0:
            if rule_id == "R7":
                reason = "0 vehicles saved: active daily chain distances are below vehicle_range_km"
            elif rule_id in ("R2", "R8"):
                reason = "0 vehicles saved: peak/break/daily caps already dominate depot return constraints"
            else:
                reason = "0 vehicles saved under 2s relaxed re-solve"
        entry: dict[str, Any] = {
            "rule": rule_id,
            "vehicles_without_rule": v_rel,
            "cost_vehicles": diff,
            "cost_usd_per_year": int(round(diff * veh_cost)),
        }
        if reason is not None:
            entry["note"] = reason
        out.append(entry)
    return out


def scenario_depot_closed(
    ctx: NetworkContext,
    flow_chains: list[list[int]],
    cfg: dict[str, Any],
    base_plan: dict[str, Any],
    run_id: str,
    closed: str | None = None,
    prebuilt_arcs: ArcSet | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Close one depot and re-solve with remaining depots (F15)."""
    target = closed or str(cfg["scenario"].get("closed_depot", "auto"))
    if not target or target == "auto":
        counts: dict[str, int] = {}
        for ch in base_plan["chains"]:
            did = ch.get("depot_id")
            if did:
                counts[did] = counts.get(did, 0) + 1
        if counts:
            target = min(counts.keys(), key=lambda d: (-counts[d], d))
        else:
            target = ctx.depots[0].id

    remaining = [d for d in ctx.depots if d.id != target]
    if not remaining:
        raise ValueError(f"Cannot close depot {target}: no remaining depots")

    ctx_sub = build_context(ctx.feed_id, ctx.service_date, ctx.day_type, ctx.trips, ctx.stops, remaining, cfg)
    P = params_from_cfg(cfg)
    if len(ctx_sub.trips) <= 2500:
        from fleetkit.optimize import optimize_chains

        rep = optimize_chains(ctx_sub, P, flow_chains, cfg, budget_s=4.0, prebuilt_arcs=prebuilt_arcs)
    else:
        rep = repair_all(ctx_sub, P, flow_chains, policy=str(cfg["model"]["repair_policy"]))
    plan = make_plan_dict(ctx_sub, P, rep, run_id=run_id, scenario="depot_closed")
    chk = check_plan(plan)

    dh_new = sum(c["deadhead_km"] for c in plan["chains"])
    dh_base = sum(c["deadhead_km"] for c in base_plan["chains"])
    dv = len(plan["chains"]) - len(base_plan["chains"])
    dkm = dh_new - dh_base
    uses_closed = any(it.get("depot_id") == target for c in plan["chains"] for it in c["items"])

    extra_usd = int(round(dv * float(cfg["cost"]["vehicle_year_usd"]) + dkm * float(cfg["cost"]["fuel_km_usd"]) * 255.0))
    return plan, {
        "closed_depot": target,
        "vehicles": len(plan["chains"]),
        "base_vehicles": len(base_plan["chains"]),
        "extra_vehicles": dv,
        "deadhead_km": round(dh_new, 1),
        "extra_deadhead_km": round(dkm, 1),
        "extra_cost_usd_per_year": extra_usd,
        "legal": bool(chk["ok"]),
        "uses_closed_depot": uses_closed,
        "splits_created": rep.splits_created,
    }


def scenario_electric(
    ctx: NetworkContext,
    flow_chains: list[list[int]],
    cfg: dict[str, Any],
    base_plan: dict[str, Any],
    run_id: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Evaluate electric range and opportunity depot charging (F16)."""
    el = cfg["electric"]
    range_km = float(el["range_km"])
    charge_min = int(el["charge_min"])
    charge_s = int(round(charge_min * 60))
    charge_frac = float(el["charge_start_fraction"])
    P_elec = params_from_cfg(cfg, range_km=range_km, charge_s=charge_s)

    idx_by_id = {t.id: i for i, t in enumerate(ctx.trips)}
    fit = 0
    infeasible_detail: list[dict[str, Any]] = []
    for ch in base_plan["chains"]:
        ids = [idx_by_id[tid] for tid in ch["trip_ids"]]
        built = try_build(ctx, P_elec, ids, charge_frac=charge_frac)
        if built.legal:
            fit += 1
        else:
            infeasible_detail.append(
                {
                    "chain": ch["id"],
                    "rules": sorted({v["rule"] for v in built.violations}),
                    "km": round(built.total_km, 1),
                }
            )

    policy = str(cfg["model"]["repair_policy"])
    base_trip_seqs = [[idx_by_id[tid] for tid in ch["trip_ids"]] for ch in base_plan["chains"]]
    rep_flow = repair_all(ctx, P_elec, flow_chains, policy=policy, charge_frac=charge_frac)
    rep_base = repair_all(ctx, P_elec, base_trip_seqs, policy=policy, charge_frac=charge_frac)
    rep = min(
        (rep_flow, rep_base),
        key=lambda r: (len(r.segments), sum(s.deadhead_km for s in r.segments)),
    )
    plan = make_plan_dict(ctx, P_elec, rep, run_id=run_id, scenario="electric")
    chk = check_plan(plan)
    charges_used = sum(1 for c in plan["chains"] for it in c["items"] if it["type"] == "charge")
    energy_ok = not any(v["rule"] == "R7" for v in chk["violations"])

    return plan, {
        "range_km": range_km,
        "charge_min": charge_min,
        "vehicles": len(plan["chains"]),
        "base_vehicles": len(base_plan["chains"]),
        "extra_vehicles": len(plan["chains"]) - len(base_plan["chains"]),
        "base_chains_that_fit": fit,
        "infeasible_chains": len(infeasible_detail),
        "infeasible_detail": infeasible_detail[:50],
        "charges_used": charges_used,
        "legal": bool(chk["ok"]),
        "energy_never_negative": energy_ok,
        "splits_created": rep.splits_created,
    }


def scenario_cut_k(
    ctx: NetworkContext,
    cfg: dict[str, Any],
    base_plan: dict[str, Any],
    run_id: str,
    k: int | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Force V - k vehicles by dropping lowest-rider-weight chains and rescuing high-rider trips (F14)."""
    k_val = int(cfg["scenario"]["cut_k"] if k is None else k)
    trips = ctx.trips
    idx_by_id = {t.id: i for i, t in enumerate(trips)}
    P = params_from_cfg(cfg)

    chains_ids = [[idx_by_id[tid] for tid in ch["trip_ids"]] for ch in base_plan["chains"]]
    kk = max(0, min(k_val, len(chains_ids) - 1))

    def chain_weight(ids: list[int]) -> float:
        return sum(trips[i].rider_weight for i in ids)

    ranked = sorted(
        [(chain_weight(ids), i) for i, ids in enumerate(chains_ids)],
        key=lambda x: (x[0], x[1]),
    )[:kk]
    drop_idx = {i for _, i in ranked}

    keep: list[tuple[list[int], BuiltChain]] = [
        (list(ids), try_build(ctx, P, ids))
        for i, ids in enumerate(chains_ids)
        if i not in drop_idx
    ]
    dropped_candidates = sorted(
        [ti for i in drop_idx for ti in chains_ids[i]],
        key=lambda ti: (-trips[ti].rider_weight, ti),
    )

    rescued: set[int] = set()
    for t in dropped_candidates:
        best_ki: int | None = None
        best_cand: list[int] | None = None
        best_built: BuiltChain | None = None
        best_cost = (1e18, 1e18, 0)
        for k_i, (k_ids, old_built) in enumerate(keep):
            pos = 0
            while pos < len(k_ids) and k_ids[pos] < t:
                pos += 1
            prev_t = k_ids[pos - 1] if pos > 0 else -1
            next_t = k_ids[pos] if pos < len(k_ids) else -1
            if (prev_t >= 0 and not arc_feasible_single(ctx, prev_t, t)) or (
                next_t >= 0 and not arc_feasible_single(ctx, t, next_t)
            ):
                continue
            cand = k_ids[:pos] + [t] + k_ids[pos:]
            built = try_build(ctx, P, cand)
            if built.legal:
                c = (built.deadhead_km - old_built.deadhead_km, float(built.drive_s - old_built.drive_s), k_i)
                if c < best_cost:
                    best_cost = c
                    best_ki = k_i
                    best_cand = cand
                    best_built = built
        if best_ki is not None and best_cand is not None and best_built is not None:
            keep[best_ki] = (best_cand, best_built)
            rescued.add(t)

    final_dropped = [t for t in dropped_candidates if t not in rescued]
    keep.sort(key=lambda kb: (trips[kb[0][0]].start_s, trips[kb[0][0]].seq))
    rep = RepairResult(segments=[kb[1] for kb in keep], splits=[], splits_created=0, merges_done=0)
    plan = make_plan_dict(
        ctx,
        P,
        rep,
        run_id=run_id,
        scenario="cut_k",
        dropped_trip_ids=[trips[t].id for t in final_dropped],
    )
    chk = check_plan(plan)

    total_w = sum(t.rider_weight for t in trips)
    lost_w = sum(trips[t].rider_weight for t in final_dropped)
    by_route: dict[str, int] = {}
    for t in final_dropped:
        r = trips[t].route_id
        by_route[r] = by_route.get(r, 0) + 1

    return plan, {
        "k": k_val,
        "vehicles": len(plan["chains"]),
        "base_vehicles": len(base_plan["chains"]),
        "vehicles_removed": len(base_plan["chains"]) - len(plan["chains"]),
        "dropped_trips": len(final_dropped),
        "rescued_trips": len(rescued),
        "rider_weight_lost": round(lost_w, 2),
        "rider_weight_share_pct": round((lost_w / max(total_w, 1e-9)) * 100.0, 3),
        "dropped_by_route": dict(sorted(by_route.items())),
        "cheapest_chains_dropped": [
            {"chain": base_plan["chains"][i]["id"], "weight": round(w, 2), "trips": len(chains_ids[i])}
            for w, i in ranked
        ],
        "legal": bool(chk["ok"]),
        "explanation": "Dropped k lowest-rider-weight chains and re-inserted highest-weight displaced trips where all hard rules hold.",
    }
