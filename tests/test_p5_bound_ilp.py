"""Phase P5 tests: T04 (lower bound sweep vs brute force) and T06 (exact OR-Tools slice ILP gap <= 3%)."""

from __future__ import annotations

from pathlib import Path

from fleetkit.bound import brute_force_concurrency, concurrency_sweep, lower_bound
from fleetkit.config import load_config
from fleetkit.flow import prepare_flow
from fleetkit.ilp import exact_ilp_slice
from fleetkit.ingest import load_gtfs_zip
from fleetkit.model import build_context
from fleetkit.repair import make_plan_dict, params_from_cfg, repair_all

MADISON_ZIP = Path("data/feeds/madison.zip")


def test_p5_t04_lower_bound_and_t06_exact_ilp_slice():
    cfg = load_config()
    data = load_gtfs_zip(MADISON_ZIP, "2026-12-10", cfg=cfg)
    ctx = build_context(data.feed_id, data.service_date, data.day_type, data.trips, data.stops, data.depots, cfg)
    fs = prepare_flow(ctx, cfg, cross_check=False)
    P = params_from_cfg(cfg)
    rep = repair_all(ctx, P, fs.chains, policy=str(cfg["model"]["repair_policy"]))
    plan = make_plan_dict(ctx, P, rep, run_id="p5_test")

    # T04: independent sweep == brute force on 200 trips, and V >= LB
    b = lower_bound(plan)
    sub = plan["trips"][:200]
    sw = concurrency_sweep(sub)
    bf = brute_force_concurrency(sub)
    assert sw == bf
    assert b["valid"] is True
    assert len(plan["chains"]) >= b["lb"]
    print(f"\n[T04] V={len(plan['chains'])} >= LB={b['lb']} (conc={b['lb_concurrency']}, hours={b['lb_hours']}); 200-trip sweep={sw} == brute={bf}")

    # T06: exact OR-Tools CP-SAT slice with hard rules R1..R9
    sl = exact_ilp_slice(ctx, cfg)
    print(
        f"[T06] slice={sl.trips} trips (routes={sl.routes}), status={sl.status}, "
        f"flow_repaired={sl.flow_repaired_vehicles}, ilp_exact={sl.ilp_vehicles}, "
        f"ilp_bound={sl.ilp_bound}, gap={sl.ilp_gap_pct}%, time={sl.solve_seconds}s"
    )
    assert sl.trips <= cfg["model"]["ilp_trip_cap"]
    assert sl.flow_repaired_vehicles >= sl.ilp_bound
    assert sl.ilp_gap_pct <= 3.0
