"""Honest operator baseline auditing: GTFS block_id statistics, legal block chaining, and pair audits."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import networkx as nx
import numpy as np

from fleetkit.bound import concurrency_sweep
from fleetkit.config import load_config
from fleetkit.graph import load_day_from_store, open_store
from fleetkit.model import NetworkContext, build_arcs, build_context
from fleetkit.optimize import greedy_r4_pack
from fleetkit.repair import PlanParams, params_from_cfg, repair_all, try_build


def _load_ctx_for_store(
    store: str | Path,
    date_str: str,
    cfg: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], NetworkContext, PlanParams]:
    use_cfg = cfg or load_config()
    db = open_store(store)
    try:
        loaded = load_day_from_store(db, date_str)
    finally:
        db.close()
    ctx = build_context(
        loaded["feed"]["id"],
        loaded["day"]["date"],
        loaded["day"]["day_type"],
        loaded["trips"],
        loaded["stops"],
        loaded["depots"],
        use_cfg,
    )
    return use_cfg, ctx, params_from_cfg(use_cfg)


def _block_groups(ctx: NetworkContext) -> tuple[dict[str, list[int]], list[int]]:
    by_block: dict[str, list[int]] = {}
    unblocked: list[int] = []
    for idx, trip in enumerate(ctx.trips):
        bid = str(trip.block_id or "").strip()
        if bid:
            by_block.setdefault(bid, []).append(idx)
        else:
            unblocked.append(idx)
    for bid in by_block:
        by_block[bid].sort(key=lambda i: (ctx.trips[i].start_s, ctx.trips[i].end_s, i))
    return by_block, unblocked


def _feasible_block_joins(ctx: NetworkContext, P: PlanParams, by_block: dict[str, list[int]]) -> tuple[int, int]:
    """Return (unused_join_pairs, max_pairwise_block_merges) across published blocks under full R1..R12 rules."""
    if len(by_block) < 2:
        return 0, 0
    items = sorted(
        by_block.items(),
        key=lambda kv: (ctx.trips[kv[1][0]].start_s, ctx.trips[kv[1][-1]].end_s, kv[0]),
    )
    meta = [
        (
            bid,
            ids,
            ctx.trips[ids[0]].start_s,
            ctx.trips[ids[-1]].end_s,
            sum(ctx.trips[i].end_s - ctx.trips[i].start_s for i in ids),
        )
        for bid, ids in items
    ]
    g = nx.Graph()
    left = [f"L_{i}" for i in range(len(meta))]
    right = [f"R_{i}" for i in range(len(meta))]
    g.add_nodes_from(left, bipartite=0)
    g.add_nodes_from(right, bipartite=1)

    unused_pairs = 0
    for i, (_, ids_i, _, end_i, drv_i) in enumerate(meta):
        if drv_i > P.max_drive_day_s:
            continue
        last_b = int(ctx.trip_stop_b[ids_i[-1]])
        for j in range(i + 1, len(meta)):
            _, ids_j, start_j, _, drv_j = meta[j]
            if drv_i + drv_j > P.max_drive_day_s:
                continue
            dhs = int(ctx.dh_s[last_b, int(ctx.trip_stop_a[ids_j[0]])])
            if start_j - end_i < dhs + P.min_layover_s:
                continue
            built = try_build(ctx, P, ids_i + ids_j)
            if built.legal:
                unused_pairs += 1
                g.add_edge(f"L_{i}", f"R_{j}")

    matching = nx.bipartite.hopcroft_karp_matching(g, top_nodes=left) if unused_pairs > 0 else {}
    max_merges = sum(1 for k in left if k in matching)
    return unused_pairs, max_merges


def compute_block_stats_ctx(ctx: NetworkContext, P: PlanParams | None = None) -> dict[str, Any]:
    """Compute published block_id structural stats from NetworkContext."""
    by_block, unblocked = _block_groups(ctx)
    if not by_block:
        return {
            "blocks": 0,
            "unblocked_trips": len(unblocked),
            "block_median_span_min": 0.0,
            "block_p90_span_min": 0.0,
            "max_concurrent_blocks": 0,
            "sum_span_hours": 0.0,
            "feasible_block_pairs": 0,
        }
    spans_min: list[float] = []
    intervals: list[dict[str, int]] = []
    for ids in by_block.values():
        st = min(ctx.trips[i].start_s for i in ids)
        en = max(ctx.trips[i].end_s for i in ids)
        spans_min.append((en - st) / 60.0)
        intervals.append({"start_s": st, "end_s": en})
    arr = np.array(spans_min, dtype=float)
    max_conc = concurrency_sweep(intervals)
    pair_cnt = _feasible_block_joins(ctx, P, by_block)[0] if P is not None else 0
    return {
        "blocks": len(by_block),
        "unblocked_trips": len(unblocked),
        "block_median_span_min": round(float(np.median(arr)), 1),
        "block_p90_span_min": round(float(np.percentile(arr, 90)), 1),
        "max_concurrent_blocks": int(max_conc),
        "sum_span_hours": round(float(arr.sum()) / 60.0, 2),
        "feasible_block_pairs": int(pair_cnt),
    }


def compute_baseline_audit(
    ctx: NetworkContext,
    P: PlanParams,
    cfg: dict[str, Any],
    *,
    greedy_vehicles: int | None = None,
) -> dict[str, Any]:
    """Compute honest published block chaining baseline (`operator_vehicles`) + simple greedy reference."""
    by_block, unblocked = _block_groups(ctx)
    stats = compute_block_stats_ctx(ctx, P)
    policy = str(cfg["model"].get("repair_policy", "split_first_break"))
    charge_frac = float(cfg.get("electric", {}).get("charge_start_fraction", 0.35))

    if greedy_vehicles is None:
        arcs_g = build_arcs(ctx, max_wait_s=10**9)
        greedy_v = len(greedy_r4_pack(ctx, P, arcs_g, mode=0))
    else:
        greedy_v = int(greedy_vehicles)

    if not by_block:
        return {
            "blocks": None,
            "block_median_span_min": None,
            "block_p90_span_min": None,
            "max_concurrent_blocks": None,
            "sum_span_hours": None,
            "operator_vehicles": None,
            "unused_join_pairs": 0,
            "max_pairwise_block_merges": 0,
            "greedy_baseline_vehicles": greedy_v,
            "method": "no_block_id_in_feed",
        }

    unit_seqs = [by_block[bid] for bid in sorted(by_block)] + [[ti] for ti in unblocked]
    # Run the exact same rule limits + repair path treating each published block_id group as a unit
    rep = repair_all(ctx, P, unit_seqs, policy=policy, charge_frac=charge_frac, do_merge=True)
    op_v = len(rep.segments)
    unused_pairs, max_merges = _feasible_block_joins(ctx, P, by_block)

    return {
        "blocks": stats["blocks"],
        "block_median_span_min": stats["block_median_span_min"],
        "block_p90_span_min": stats["block_p90_span_min"],
        "max_concurrent_blocks": stats["max_concurrent_blocks"],
        "sum_span_hours": stats["sum_span_hours"],
        "operator_vehicles": op_v,
        "unused_join_pairs": unused_pairs,
        "max_pairwise_block_merges": max_merges,
        "greedy_baseline_vehicles": greedy_v,
        "method": "published_blocks_repaired_and_chained_under_active_rules",
    }


def block_stats(store: str | Path, date_str: str, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """Read Relate store on `date_str` and compute GTFS `block_id` run-group summary stats."""
    _, ctx, P = _load_ctx_for_store(store, date_str, cfg)
    return compute_block_stats_ctx(ctx, P)


def chain_blocks(store: str | Path, date_str: str, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """Chain published GTFS `block_id` units under the exact active rules and return `operator_vehicles`."""
    use_cfg, ctx, P = _load_ctx_for_store(store, date_str, cfg)
    return compute_baseline_audit(ctx, P, use_cfg)


def audit_pairs(store: str | Path, date_str: str, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """Count legal operator block pairs left unjoined in the GTFS timetable."""
    _, ctx, P = _load_ctx_for_store(store, date_str, cfg)
    by_block, _ = _block_groups(ctx)
    unused, max_merges = _feasible_block_joins(ctx, P, by_block)
    return {
        "blocks": len(by_block),
        "unused_join_pairs": unused,
        "max_pairwise_block_merges": max_merges,
    }
