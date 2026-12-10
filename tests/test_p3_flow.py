"""Phase P3 tests: F06 (CAN_FOLLOW obeys R6/S3), T05 (two solvers match), and Relate graph persistence."""

from __future__ import annotations

from pathlib import Path

from fleetkit.config import load_config
from fleetkit.flow import prepare_flow, solve_assignment, solve_min_cost_flow, solve_networkx_flow
from fleetkit.graph import load_day_from_store, open_store, persist_graph, persist_ingest
from fleetkit.ingest import load_gtfs_zip
from fleetkit.model import build_arcs, build_context

MADISON_ZIP = Path("data/feeds/madison.zip")


def test_f06_arcs_obey_r6_and_s3_and_t05_two_solvers(tmp_path: Path):
    cfg = load_config()
    data = load_gtfs_zip(MADISON_ZIP, "2026-12-10", cfg=cfg)
    ctx = build_context(data.feed_id, data.service_date, data.day_type, data.trips, data.stops, data.depots, cfg)

    fs = prepare_flow(ctx, cfg, cross_check=True)
    arcs = fs.arcs
    min_lay = cfg["rules"]["min_layover_s"]
    max_dh = cfg["model"]["max_deadhead_s"]

    # F06: every CAN_FOLLOW arc obeys R6 and S3
    for u, v, dhs in zip(arcs.from_idx.tolist(), arcs.to_idx.tolist(), arcs.dh_s.tolist()):
        assert dhs <= max_dh
        assert ctx.trips[v].start_s - ctx.trips[u].end_s >= dhs + min_lay

    # T05: min-cost flow and assignment give the exact same chain count and cost
    assert fs.cross_check is not None
    assert fs.matching.chains == fs.cross_check.chains
    assert fs.matching.cost_centi == fs.cross_check.cost_centi

    # Chain cover covers every trip once in time order
    flat = [ti for ch in fs.chains for ti in ch]
    assert len(flat) == len(ctx.trips)
    assert len(set(flat)) == len(ctx.trips)
    for ch in fs.chains:
        for a, b in zip(ch, ch[1:]):
            assert ctx.trips[a].end_s < ctx.trips[b].start_s

    # NetworkX min_cost_flow matches OR-Tools SimpleMinCostFlow and SciPy LSA on a 150-trip slice
    sub_arcs = build_arcs(ctx, trip_indices=list(range(150)))
    m1 = solve_min_cost_flow(sub_arcs)
    m2 = solve_assignment(sub_arcs)
    m3 = solve_networkx_flow(sub_arcs)
    assert m1.chains == m2.chains == m3.chains
    assert m1.cost_centi == m2.cost_centi == m3.cost_centi

    # Persist graph into Relate and check DEPOT_ACCESS + CAN_FOLLOW counts
    rl = tmp_path / "p3.rl"
    db = open_store(rl)
    try:
        persist_ingest(db, data, cfg=cfg)
        counts = persist_graph(db, ctx, arcs, top_k_store=30)
        cf = list(db.execute("MATCH (:Trip)-[r:CAN_FOLLOW]->(:Trip) RETURN count(r) AS n"))[0]["n"]
        da = list(db.execute("MATCH (:Depot)-[r:DEPOT_ACCESS]->(:Trip) RETURN count(r) AS n"))[0]["n"]
        assert cf == counts["can_follow"] > 0
        assert da == counts["depot_access"] == len(ctx.depots) * len(ctx.trips)
    finally:
        db.close()
