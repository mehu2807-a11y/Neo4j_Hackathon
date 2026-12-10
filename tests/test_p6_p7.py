"""Phase P6 & P7 tests: scenarios (F14-F16), rule pricing (T14), Relate (:Scenario)/[:BINDS], and robustness (T07)."""

from __future__ import annotations

from pathlib import Path

from fleetkit.check import check_plan
from fleetkit.config import load_config
from fleetkit.flow import prepare_flow
from fleetkit.graph import open_store, persist_ingest, persist_solution
from fleetkit.ingest import load_gtfs_zip
from fleetkit.model import build_context
from fleetkit.repair import make_plan_dict, params_from_cfg, repair_all
from fleetkit.robust import simulate
from fleetkit.scenario import price_rules, scenario_cut_k, scenario_depot_closed, scenario_electric

MADISON_ZIP = Path("data/feeds/madison.zip")


def test_p6_scenarios_rule_pricing_and_p7_robustness(tmp_path: Path):
    cfg = load_config()
    data = load_gtfs_zip(MADISON_ZIP, "2026-12-10", cfg=cfg)
    ctx = build_context(data.feed_id, data.service_date, data.day_type, data.trips, data.stops, data.depots, cfg)
    fs = prepare_flow(ctx, cfg, cross_check=False)
    P = params_from_cfg(cfg)
    rep = repair_all(ctx, P, fs.chains, policy=str(cfg["model"]["repair_policy"]))
    base_plan = make_plan_dict(ctx, P, rep, run_id="p6_run", scenario="fleet_min")

    # T14: rule prices identical on 3 runs & >= 0
    p1 = price_rules(ctx, fs.chains, cfg, base_plan)
    p2 = price_rules(ctx, fs.chains, cfg, base_plan)
    p3 = price_rules(ctx, fs.chains, cfg, base_plan)
    assert p1 == p2 == p3
    assert all(r["cost_vehicles"] >= 0 for r in p1)
    print("\n[T14] rule prices:", p1)

    # F14: cut_k
    ck_plan, ck_res = scenario_cut_k(ctx, cfg, base_plan, "p6_run")
    assert ck_res["legal"] is True
    assert ck_res["vehicles"] == len(base_plan["chains"]) - cfg["scenario"]["cut_k"]
    assert check_plan(ck_plan)["ok"] is True

    # F15: depot_closed
    dc_plan, dc_res = scenario_depot_closed(ctx, fs.chains, cfg, base_plan, "p6_run")
    assert dc_res["legal"] is True
    assert dc_res["uses_closed_depot"] is False
    assert check_plan(dc_plan)["ok"] is True

    # F16: electric
    el_plan, el_res = scenario_electric(ctx, fs.chains, cfg, base_plan, "p6_run")
    assert el_res["legal"] is True
    assert el_res["energy_never_negative"] is True
    assert check_plan(el_plan)["ok"] is True

    # Persist into Relate .rl and verify (:Scenario) + (:Rule)-[:BINDS]->(:Chain)
    rl = tmp_path / "p6.rl"
    db = open_store(rl)
    try:
        persist_ingest(db, data, cfg=cfg)
        persist_solution(
            db,
            base_plan,
            prices=p1,
            scenarios_data=[
                {"name": "depot_closed", "changes": dc_res["closed_depot"], "result_vehicles": dc_res["vehicles"], "result_deadhead_km": dc_res["deadhead_km"]},
                {"name": "electric", "changes": "range=220", "result_vehicles": el_res["vehicles"], "result_deadhead_km": None},
                {"name": "cut_k", "changes": "k=5", "result_vehicles": ck_res["vehicles"], "result_deadhead_km": None},
            ],
        )
        sc_rows = list(db.execute("MATCH (s:Scenario) RETURN s.name AS name, s.result_vehicles AS v"))
        binds = list(db.execute("MATCH (:Rule)-[b:BINDS]->(:Chain) RETURN count(b) AS n"))[0]["n"]
        assert len(sc_rows) >= 4
        assert binds > 0
    finally:
        db.close()

    # P7 / T07: fixed-seed robustness determinism
    rob1 = simulate(base_plan, cfg)
    rob2 = simulate(base_plan, cfg)
    assert rob1 == rob2
    assert rob1["seed"] == 42
    print("[T07 robust]", rob1)
