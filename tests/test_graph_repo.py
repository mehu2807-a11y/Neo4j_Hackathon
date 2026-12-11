"""Phase 3 Relate graph repository, parity, transaction, trace, and anti-bypass tests."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from fleetkit import flow as flow_mod
from fleetkit import graph as graph_mod
from fleetkit import ilp as ilp_mod
from fleetkit import model as model_mod
from fleetkit import optimize as opt_mod
from fleetkit import pipeline as pipe_mod
from fleetkit.check import check_plan
from fleetkit.config import load_config
from fleetkit.flow import prepare_flow
from fleetkit.graph import open_store, persist_graph, persist_ingest, persist_solution
from fleetkit.graphrepo import (
    compare_scenarios,
    get_candidate_arcs_as_arcset,
    get_chain_decision_trace,
    get_chains_for_scenario,
    get_depot_closure_impact,
    get_graph_stats,
    get_rules_bound,
    get_service_day_context,
    get_trip_connectivity_gaps,
    get_trip_depot_access,
    get_trips_with_relations,
    verify_graph_invariants,
)
from fleetkit.ingest import Depot, Route, Stop, Trip, IngestData, load_gtfs_zip
from fleetkit.model import build_arcs, build_context
from fleetkit.pipeline import run_single_date
from fleetkit.repair import make_plan_dict, params_from_cfg, repair_all


def _synthetic_day(tmp_path: Path):
    cfg = load_config("config.yaml")
    cfg["scenario"]["closed_depot"] = "D2"
    stops = [
        Stop(id="S1", name="Stop 1", lat=43.0731, lon=-89.4012),
        Stop(id="S2", name="Stop 2", lat=43.0831, lon=-89.3812),
        Stop(id="S3", name="Stop 3", lat=43.1100, lon=-89.3200),
    ]
    routes = [Route(id="R1", short_name="1", mode="3")]
    depots = [
        Depot(id="D1", name="Central", lat=43.0731, lon=-89.4012),
        Depot(id="D2", name="Far East", lat=43.1500, lon=-89.2000),
    ]
    trips = [
        Trip(id="T1", route_id="R1", dir=0, start_s=28800, end_s=30600, start_stop="S1", end_stop="S2", km=3.0, block_id=None, service_id="WK", seq=0, rider_weight=10.0),
        Trip(id="T2", route_id="R1", dir=1, start_s=31500, end_s=33300, start_stop="S2", end_stop="S1", km=3.0, block_id=None, service_id="WK", seq=1, rider_weight=12.0),
        Trip(id="T3", route_id="R1", dir=0, start_s=34200, end_s=36000, start_stop="S1", end_stop="S3", km=8.0, block_id=None, service_id="WK", seq=2, rider_weight=8.0),
        # Very early trip starting at t=600s where co-located D1 can reach in 0s (legal), while Far East depot D2 cannot pull out in time (pullout_ok=False)
        Trip(id="T0_EARLY", route_id="R1", dir=0, start_s=600, end_s=2400, start_stop="S1", end_stop="S2", km=3.0, block_id=None, service_id="WK", seq=3, rider_weight=5.0),
    ]
    trips.sort(key=lambda t: (t.start_s, t.end_s, t.id))
    for i, t in enumerate(trips):
        t.seq = i
    data = IngestData(
        feed_id="syn",
        feed_name="Synthetic Transit",
        version="2026-12-10",
        licence="Test",
        tz="UTC",
        service_date="2026-12-10",
        day_type="weekday",
        stops=stops,
        routes=routes,
        depots=depots,
        trips=trips,
        raw_active_trips=len(trips),
        frequency_templates=0,
        expanded_from_frequencies=0,
        expected_from_frequencies=0,
        geometry_check={"sample": 0},
        has_block_id=False,
    )
    return cfg, data


def test_graph_persistence_idempotence_depot_feasibility_and_invariants(tmp_path: Path):
    """Verify node/edge properties, DEPOT_ACCESS feasibility, idempotent re-ingest, traces, and graph invariants."""
    cfg, data = _synthetic_day(tmp_path)
    rl = tmp_path / "syn.rl"
    ctx = build_context(data.feed_id, data.service_date, data.day_type, data.trips, data.stops, data.depots, cfg)
    arcs = build_arcs(ctx)

    db = open_store(rl)
    try:
        persist_ingest(db, data, cfg=cfg)
        c1 = persist_graph(db, ctx, arcs)
        # Re-ingest and re-persist identically -> zero duplicates
        persist_ingest(db, data, cfg=cfg)
        c2 = persist_graph(db, ctx, arcs)
        assert c1["can_follow"] == c2["can_follow"] == len(arcs.from_idx)
        assert c1["depot_access"] == c2["depot_access"] == len(ctx.depots) * len(ctx.trips)
        assert c1["pruning"] == "none"

        # Verify T0_EARLY from D2 has pullout_ok == False (since D2 is far from S1 at start_s=10)
        da_rows, _ = get_trip_depot_access(db, "T0_EARLY", "2026-12-10")
        by_dep = {r["depot_id"]: r for r in da_rows}
        assert by_dep["D1"]["pullout_ok"] is True
        assert by_dep["D2"]["pullout_ok"] is False
        assert by_dep["D2"]["feasible_roundtrip"] is False

        # Solve from Relate and persist solution
        fs = prepare_flow(ctx, cfg, db=db, allow_in_memory=False)
        P = params_from_cfg(cfg)
        rep = repair_all(ctx, P, fs.chains, policy=str(cfg["model"]["repair_policy"]))
        plan = make_plan_dict(ctx, P, rep, run_id="syn_r1", scenario="fleet_min")
        persist_solution(db, plan, prices=[{"rule": "R2", "cost_vehicles": 1, "cost_usd_per_year": 300000}])

        # Verify graph statistics and graph-only invariants
        stats = get_graph_stats(db)
        assert stats["relationship_counts"]["CAN_FOLLOW"] == len(arcs.from_idx)
        assert stats["relationship_counts"]["DEPOT_ACCESS"] == len(ctx.depots) * len(ctx.trips)
        inv = verify_graph_invariants(db, "2026-12-10", scenario="fleet_min")
        assert inv["ok"] is True
        assert all(chk["pass"] for chk in inv["checks"])

        # Decision traces & graph-native queries
        trace = get_chain_decision_trace(db, int(plan["chains"][0]["id"]), "2026-12-10", scenario="fleet_min")
        assert trace["found"] is True
        assert trace["steps"]
        assert trace["accessible_depots"]
        gaps, _ = get_trip_connectivity_gaps(db, "2026-12-10")
        assert isinstance(gaps, list)
        imp, _ = get_depot_closure_impact(db, "D1", "2026-12-10", scenario="fleet_min")
        assert len(imp) >= 1
    finally:
        db.close()

    # Reopen store fresh: service day isolation & persisted chains survive
    db2 = open_store(rl)
    try:
        sd, _ = get_service_day_context(db2, "2026-12-10")
        assert sd is not None and sd["trip_count"] == 4
        trips_rel, _ = get_trips_with_relations(db2, "2026-12-10")
        assert len(trips_rel) == 4
        chains_rel, _ = get_chains_for_scenario(db2, "2026-12-10", scenario="fleet_min")
        assert len(chains_rel) == len(plan["chains"])
    finally:
        db2.close()


def test_scenario_transaction_isolation_and_rollback(tmp_path: Path):
    """Multiple scenarios do not clobber each other, and failed writes roll back atomically."""
    cfg, data = _synthetic_day(tmp_path)
    rl = tmp_path / "tx.rl"
    ctx = build_context(data.feed_id, data.service_date, data.day_type, data.trips, data.stops, data.depots, cfg)
    arcs = build_arcs(ctx)
    db = open_store(rl)
    try:
        persist_ingest(db, data, cfg=cfg)
        persist_graph(db, ctx, arcs)
        P = params_from_cfg(cfg)
        fs = prepare_flow(ctx, cfg, db=db, allow_in_memory=False)
        rep = repair_all(ctx, P, fs.chains, policy=str(cfg["model"]["repair_policy"]))
        p_base = make_plan_dict(ctx, P, rep, run_id="tx_run", scenario="fleet_min")
        p_cut = make_plan_dict(ctx, P, rep, run_id="tx_run", scenario="cut_k")
        persist_solution(db, p_base)
        persist_solution(db, p_cut)

        c_base, _ = get_chains_for_scenario(db, "2026-12-10", "fleet_min")
        c_cut, _ = get_chains_for_scenario(db, "2026-12-10", "cut_k")
        assert len(c_base) == len(p_base["chains"])
        assert len(c_cut) == len(p_cut["chains"])

        # Force an error mid-transaction during Scenario 'electric' write -> must roll back cleanly
        p_bad = json.loads(json.dumps(p_base))
        p_bad["scenario"] = "electric"
        # Inject invalid trip reference so inner CREATE/MATCH fails or raises mid-way? Force KeyError via malformed item
        p_bad["chains"][0]["trip_ids"] = ["NON_EXISTENT_TRIP"]
        orig_impl = graph_mod._persist_solution_impl

        def _boom(*args, **kwargs):
            orig_impl(*args, **kwargs)
            raise RuntimeError("Simulated crash before commit")

        old_fn = graph_mod._persist_solution_impl
        graph_mod._persist_solution_impl = _boom
        try:
            with pytest.raises(RuntimeError, match="Simulated crash"):
                persist_solution(db, p_bad)
        finally:
            graph_mod._persist_solution_impl = old_fn

        c_el, _ = get_chains_for_scenario(db, "2026-12-10", "electric")
        assert len(c_el) == 0  # Rolled back completely!
        c_base_after, _ = get_chains_for_scenario(db, "2026-12-10", "fleet_min")
        assert len(c_base_after) == len(c_base)  # Prior scenario untouched!
    finally:
        db.close()


def test_parity_and_anti_bypass_pipeline_uses_relate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Compare Relate-backed vs explicit in-memory path on parity AND prove main pipeline succeeds if build_arcs raises."""
    cfg, data = _synthetic_day(tmp_path)
    rl = tmp_path / "parity.rl"
    ctx = build_context(data.feed_id, data.service_date, data.day_type, data.trips, data.stops, data.depots, cfg)
    arcs_mem = build_arcs(ctx)

    db = open_store(rl)
    try:
        persist_ingest(db, data, cfg=cfg)
        persist_graph(db, ctx, arcs_mem, top_k_store=None)
    finally:
        db.close()

    # 1. Explicit no-silent-fallback error check
    with pytest.raises(RuntimeError, match="Relate store/db required"):
        prepare_flow(ctx, cfg, store_path=None, allow_in_memory=False)

    # 2. Parity comparison: Relate vs explicit in-memory
    out_mem = tmp_path / "out_mem"
    out_rel = tmp_path / "out_rel"
    res_mem = run_single_date(
        store_path=rl, date_str="2026-12-10", cfg=cfg, out_dir=out_mem, run_id="p_mem", persist_to_store=False, use_relate_graph=False
    )

    # 3. Anti-bypass test: poison in-memory arc builder across EVERY solver module before running Relate pipeline
    def _forbid(*args, **kwargs):
        raise AssertionError("In-memory build_arcs bypassed Relate!")

    monkeypatch.setattr(model_mod, "build_arcs", _forbid)
    monkeypatch.setattr(flow_mod, "build_arcs", _forbid)
    monkeypatch.setattr(opt_mod, "build_arcs", _forbid)
    monkeypatch.setattr(pipe_mod, "build_arcs", _forbid)

    # The exact-check slices (fleetkit/ilp.py) deliberately rebuild ALL legal transitions inside each
    # small slice so their CP-SAT bound describes the rules, not a pruned network. That is the one allowed
    # in-memory build, and only for an explicit trip subset; a whole-day build still fails the test.
    _real_build = build_arcs  # the real builder, imported before patching
    slice_builds: list[int] = []

    def _slice_only(ctx_, *args, trip_indices=None, **kwargs):
        if trip_indices is None:
            raise AssertionError("In-memory build_arcs bypassed Relate (whole-day build)!")
        slice_builds.append(len(trip_indices))
        return _real_build(ctx_, *args, trip_indices=trip_indices, **kwargs)

    monkeypatch.setattr(ilp_mod, "build_arcs", _slice_only)

    res_rel = run_single_date(
        store_path=rl, date_str="2026-12-10", cfg=cfg, out_dir=out_rel, run_id="p_rel", persist_to_store=True, use_relate_graph=True
    )

    m_mem = res_mem["metrics"]
    m_rel = res_rel["metrics"]
    assert m_rel["legal"] is True
    assert m_rel["graph"]["source"] == "relate"
    assert m_mem["graph"]["source"] == "in_memory_explicit"
    assert m_rel["graph"]["arcs_store"] == m_mem["graph"]["arcs_solver"]
    assert m_rel["flow_chains_ssp"] == m_mem["flow_chains_ssp"]
    assert m_rel["chains"] == m_mem["chains"]
    assert m_rel["trips_covered"] == m_mem["trips_covered"] == len(data.trips)
    assert abs(float(m_rel["deadhead_km"]) - float(m_mem["deadhead_km"])) < 1e-6
    assert m_rel["plan_hash"] == m_mem["plan_hash"]
    assert check_plan(res_rel["plan"])["ok"] is True
    assert slice_builds, "exactness slices should have run"


def test_madison_store_copy_parity_and_anti_bypass(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """On Madison weekday with full persisted CAN_FOLLOW, Relate retrieval succeeds even when build_arcs raises."""
    src_zip = Path("data/feeds/madison.zip")
    if not src_zip.exists():
        pytest.skip("madison.zip missing")
    cfg = load_config("config.yaml")
    data = load_gtfs_zip(src_zip, "2026-12-10", cfg=cfg)
    ctx = build_context(data.feed_id, data.service_date, data.day_type, data.trips, data.stops, data.depots, cfg)
    rl = tmp_path / "mad_p3.rl"
    arcs = build_arcs(ctx)
    db = open_store(rl)
    try:
        persist_ingest(db, data, cfg=cfg)
        cnt = persist_graph(db, ctx, arcs, top_k_store=None)
        assert cnt["can_follow"] == len(arcs.from_idx)
        assert cnt["pruning"] == "none"
    finally:
        db.close()

    def _forbid(*args, **kwargs):
        raise AssertionError("build_arcs forbidden in Relate path")

    monkeypatch.setattr(model_mod, "build_arcs", _forbid)
    monkeypatch.setattr(flow_mod, "build_arcs", _forbid)
    fs_rel = prepare_flow(ctx, cfg, cross_check=True, store_path=rl, allow_in_memory=False)
    assert fs_rel.graph_meta is not None
    assert fs_rel.graph_meta["source"] == "relate"
    assert fs_rel.graph_meta["arcs_store"] == len(arcs.from_idx)
    # Parity: the Relate path gives the same minimum path cover as the in-memory arcs it stored.
    from fleetkit.flow import chains_from_matching, solve_min_cost_flow

    assert fs_rel.matching.chains == solve_min_cost_flow(arcs).chains
    assert len(chains_from_matching(fs_rel.matching.next_idx)) == fs_rel.matching.chains


def test_stale_can_follow_edges_are_refused(tmp_path: Path):
    """Edges stored under a different turn margin (R6 + R11) must not feed the solver silently."""
    from fleetkit.config import turn_margin_s

    cfg = load_config("config.yaml")
    store_copy = tmp_path / "kingston_stale.rl"
    shutil.copy2("stores/kingston.rl", store_copy)
    data = load_gtfs_zip(Path("data/feeds/kingston.zip"), "2026-12-10", cfg=cfg)
    ctx = build_context(data.feed_id, data.service_date, data.day_type, data.trips, data.stops, data.depots, cfg)
    db = open_store(store_copy)
    try:
        sd, _ = get_service_day_context(db, "2026-12-10")
        assert int(sd["turn_margin_s"]) == turn_margin_s(cfg["rules"])
        arcs, _, meta = get_candidate_arcs_as_arcset(db, ctx, "2026-12-10")
        assert meta["arcs_store"] == len(arcs.from_idx)
        db.execute("MATCH (sd:ServiceDay {date: $d}) SET sd.turn_margin_s = 300", {"d": "2026-12-10"})
        with pytest.raises(RuntimeError, match="Stale CAN_FOLLOW"):
            get_candidate_arcs_as_arcset(db, ctx, "2026-12-10")
    finally:
        db.close()
