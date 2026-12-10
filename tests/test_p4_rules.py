"""Phase P4 tests: standalone check.py isolation, T02, T03, T11, T12, and all 3 repair policies."""

from __future__ import annotations

import ast
import copy
import json
from pathlib import Path

from fleetkit.check import check_plan, main as check_cli_main
from fleetkit.config import load_config
from fleetkit.flow import prepare_flow
from fleetkit.ingest import load_gtfs_zip
from fleetkit.model import build_context
from fleetkit.repair import make_plan_dict, params_from_cfg, repair_all

MADISON_ZIP = Path("data/feeds/madison.zip")


def test_check_py_does_not_import_solver():
    """Verify check.py has zero imports of solver/model/flow/repair/ingest modules."""
    tree = ast.parse(Path("fleetkit/check.py").read_text(encoding="utf-8"))
    forbidden = {"fleetkit.model", "fleetkit.flow", "fleetkit.repair", "fleetkit.ingest", "fleetkit.graph", "fleetkit.ilp"}
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    assert not (imported & forbidden), f"check.py must not import solver modules: {imported & forbidden}"


def test_p4_t02_t03_t11_t12_and_policies(tmp_path: Path):
    cfg = load_config()
    data = load_gtfs_zip(MADISON_ZIP, "2026-12-10", cfg=cfg)
    ctx = build_context(data.feed_id, data.service_date, data.day_type, data.trips, data.stops, data.depots, cfg)
    fs = prepare_flow(ctx, cfg, cross_check=False)
    P = params_from_cfg(cfg)

    for policy in ("split_first_break", "split_longest", "lp_guided"):
        rep = repair_all(ctx, P, fs.chains, policy=policy)
        plan = make_plan_dict(ctx, P, rep, run_id=f"p4_{policy}")
        chk = check_plan(plan)
        # T02 coverage
        assert chk["uncovered_trips"] == 0
        assert chk["duplicated_trips"] == 0
        # T03 legality
        assert chk["ok"] is True, f"Violations under {policy}: {chk['violations'][:5]}"
        # T11 depot rule
        for ch in plan["chains"]:
            assert ch["items"][0]["type"] == "pullout"
            assert ch["items"][-1]["type"] == "pullin"
            assert ch["depot_id"] is not None
        assert "R2" not in chk["per_rule"] and "R8" not in chk["per_rule"]
        # T12 break & day drive rules
        assert "R3" not in chk["per_rule"] and "R4" not in chk["per_rule"] and "R5" not in chk["per_rule"]
        print(f"[P4 {policy}] flow={fs.matching.chains} -> V={len(plan['chains'])}, splits={len(rep.splits)}, merges={rep.merges_done}")

    # T03 planted violation & CLI exit code 2
    rep0 = repair_all(ctx, P, fs.chains, policy="split_first_break")
    good_plan = make_plan_dict(ctx, P, rep0, run_id="good")
    bad_plan = copy.deepcopy(good_plan)
    for it in bad_plan["chains"][0]["items"]:
        if it["type"] == "trip":
            it["end_s"] += 40000
    good_json = tmp_path / "good.json"
    bad_json = tmp_path / "bad.json"
    good_json.write_text(json.dumps(good_plan), encoding="utf-8")
    bad_json.write_text(json.dumps(bad_plan), encoding="utf-8")

    assert check_cli_main(["--plan", str(good_json), "--out", str(tmp_path / "good_chk.json")]) == 0
    assert check_cli_main(["--plan", str(bad_json), "--out", str(tmp_path / "bad_chk.json")]) == 2
