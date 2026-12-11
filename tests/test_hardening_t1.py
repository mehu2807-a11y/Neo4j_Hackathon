"""Tier 1 hardening tests (Phase 2): logged fallbacks, forced unreachable trip, and tampered config lock."""

from __future__ import annotations

import copy
import json
import logging
import zipfile
from pathlib import Path

import pytest

from fleetkit.check import check_plan, main as check_cli_main
from fleetkit.config import load_config
from fleetkit.coverage import compute_coverage
from fleetkit.ingest import Depot, Stop, Trip, inspect_gtfs_zip, load_gtfs_zip
from fleetkit.model import build_context
from fleetkit.optimize import dp_split_chain
from fleetkit.repair import params_from_cfg


def test_forced_bad_zip_and_coverage_logged_warning(tmp_path: Path, caplog: pytest.LogCaptureFixture):
    """Bad GTFS zips fail loudly with ValueError, and _served_stop_ids logs traceable fallback warnings."""
    bad_zip = tmp_path / "bad.zip"
    bad_zip.write_bytes(b"not a zip archive")

    with pytest.raises(ValueError, match="valid zip"):
        inspect_gtfs_zip(bad_zip)
    with pytest.raises(ValueError, match="valid zip"):
        load_gtfs_zip(bad_zip, "2026-12-10")

    stops = [
        Stop(id="S1", name="Stop 1", lat=43.070, lon=-89.400),
        Stop(id="S2", name="Stop 2", lat=43.075, lon=-89.390),
        Stop(id="S3", name="Stop 3", lat=43.080, lon=-89.380),
        Stop(id="S4", name="Stop 4", lat=43.095, lon=-89.365),
    ]
    trips = [
        Trip(
            id="T1",
            route_id="R1",
            dir=0,
            start_s=28800,
            end_s=29700,
            start_stop="S1",
            end_stop="S2",
            km=1.5,
            block_id=None,
            service_id="WK",
            seq=0,
            rider_weight=10.0,
        )
    ]
    with caplog.at_level(logging.WARNING, logger="fleetkit.coverage"):
        cov = compute_coverage(
            stops,
            trips,
            demand_spec="none",
            feed_path=bad_zip,
            service_date="2026-12-10",
            budget_vehicles=2,
            max_routes=1,
        )
    warns = cov.get("warnings") or []
    assert any("intermediate-stop lookup failed" in w for w in warns)
    assert any("intermediate-stop lookup failed" in r.message for r in caplog.records)
    assert cov["routes"]["selection"]["method"] == "exact_cpsat"
    assert cov["routes"]["selection"]["solver_status"] == "OPTIMAL"


def test_forced_unreachable_trip_raises_with_trip_id_and_reason():
    """dp_split_chain must assert b0.legal and raise ValueError naming the trip ID and violation."""
    cfg = load_config("config.yaml")
    stops = [
        Stop(id="S_FAR_A", name="Far A", lat=43.0731, lon=-89.4012),
        Stop(id="S_FAR_B", name="Far B", lat=44.5000, lon=-89.4012),
    ]
    depots = [Depot(id="D1", name="Central", lat=43.0731, lon=-89.4012)]
    # Trip lasting 10 hours alone -> violates max_drive_before_break_s and max_drive_day_s as singleton
    trips = [
        Trip(
            id="UNREACHABLE_TRIP_99",
            route_id="R99",
            dir=0,
            start_s=100,
            end_s=36100,
            start_stop="S_FAR_A",
            end_stop="S_FAR_B",
            km=500.0,
            block_id=None,
            service_id="WK",
            seq=0,
            rider_weight=1.0,
        )
    ]
    ctx = build_context("synthetic", "2026-12-10", "weekday", trips, stops, depots, cfg)
    P = params_from_cfg(cfg)
    with pytest.raises(ValueError) as exc_info:
        dp_split_chain(ctx, P, [0], charge_frac=0.35)
    msg = str(exc_info.value)
    assert "UNREACHABLE_TRIP_99" in msg
    assert ("R3" in msg) or ("R5" in msg) or ("R7" in msg) or ("R2" in msg)


def test_check_py_detects_tampered_plan_params_against_config(tmp_path: Path):
    """A plan must not widen its own limits; check.py --config catches tampered params with rule R0 and exit 2."""
    cfg = load_config("config.yaml")
    r = cfg["rules"]
    plan = {
        "schema_version": "1.0",
        "run_id": "tamper_test",
        "scenario": "fleet_min",
        "params": {
            "min_layover_s": int(r["min_layover_s"]),
            "transfer_stop_s": int(r["transfer_stop_s"]),
            "max_drive_before_break_s": int(r["max_drive_before_break_s"]),
            "break_len_s": int(r["break_len_s"]),
            "max_drive_day_s": int(r["max_drive_day_s"]),
            "require_depot": bool(r["require_depot_start_end"]),
            "require_same_depot": bool(r["require_same_depot"]),
            "range_km": float(r["vehicle_range_km"]),
            "speed_kmh": float(cfg["model"]["deadhead_speed_kmh"]),
            "time_factor": float(cfg["model"]["time_factor"]),
            "charge_s": 0,
            "recovery_s": int(r["recovery_s"]),
            "max_spread_s": int(r["max_spread_s"]),
            "break_window_start_s": int(r["break_window_start_s"]),
            "break_window_len_s": int(r["break_window_len_s"]),
        },
        "depots": [{"id": "D1", "name": "D1", "lat": 43.07, "lon": -89.40}],
        "trips": [
            {
                "id": "T1",
                "route_id": "R1",
                "dir": 0,
                "start_s": 28800,
                "end_s": 29700,
                "start_stop": "S1",
                "end_stop": "S2",
                "km": 2.0,
                "seq": 0,
                "start_lat": 43.07,
                "start_lon": -89.40,
                "end_lat": 43.07,
                "end_lon": -89.40,
            }
        ],
        "dropped_trip_ids": [],
        "chains": [
            {
                "id": 1,
                "depot_id": "D1",
                "trip_ids": ["T1"],
                "items": [
                    {"type": "pullout", "depot_id": "D1", "start_s": 28700, "end_s": 28800, "km": 0.0, "from": [43.07, -89.40], "to": [43.07, -89.40]},
                    {"type": "trip", "trip_id": "T1", "start_s": 28800, "end_s": 29700, "km": 2.0, "from_stop": "S1", "to_stop": "S2", "from": [43.07, -89.40], "to": [43.07, -89.40]},
                    {"type": "pullin", "depot_id": "D1", "start_s": 29700, "end_s": 29800, "km": 0.0, "from": [43.07, -89.40], "to": [43.07, -89.40]},
                ],
            }
        ],
    }

    ok_res = check_plan(plan, expected_rules=r)
    assert ok_res["ok"] is True

    tampered = copy.deepcopy(plan)
    tampered["params"]["max_drive_day_s"] = 99999
    bad_path = tmp_path / "tampered_plan.json"
    out_path = tmp_path / "tampered_chk.json"
    bad_path.write_text(json.dumps(tampered), encoding="utf-8")

    rc = check_cli_main(["--plan", str(bad_path), "--config", "config.yaml", "--out", str(out_path)])
    assert rc == 2
    chk_out = json.loads(out_path.read_text(encoding="utf-8"))
    assert not chk_out["ok"]
    assert "R0" in chk_out["per_rule"]

    # A plan that silently drops the new R10 key must also be refused against the locked config.
    no_spread = copy.deepcopy(plan)
    del no_spread["params"]["max_spread_s"]
    res_ns = check_plan(no_spread, expected_rules=r)
    assert not res_ns["ok"] and "R0" in res_ns["per_rule"]


def test_documented_scenario_cypher_runs_on_clean_store_copy(tmp_path: Path):
    """Copy-paste $scenario Cypher query runs cleanly against a copied Relate store."""
    import shutil
    import relate

    src = Path("stores/madison.rl")
    if not src.exists():
        pytest.skip("stores/madison.rl not present")
    cp = tmp_path / "madison.rl"
    shutil.copy2(src, cp)
    db = relate.connect(str(cp))
    try:
        rows = db.execute(
            Path("cypher/fleet_size.cypher").read_text(encoding="utf-8"),
            {"scenario": "fleet_min"},
        ).fetchall()
        assert len(rows) >= 1
        assert rows[0]["scenario"] == "fleet_min"
        assert int(rows[0]["vehicles"]) > 0
    finally:
        db.close()
