"""Phase 8: determinism on any machine and the R10-R12 rules (model_version 2).

- R10 duty spread, R11 recovery, R12 meal-break window are enforced by the solver path
  (scan_items / fast_eval) AND independently by check.py.
- The optimizer reads no wall clock: a 3x slower clock and a different PYTHONHASHSEED give
  the same plan_hash.
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path

import pytest

from fleetkit.check import check_plan
from fleetkit.config import load_config, turn_margin_s
from fleetkit.flow import prepare_flow
from fleetkit.ingest import load_gtfs_zip
from fleetkit.metrics import plan_hash
from fleetkit.model import build_context
from fleetkit.optimize import fast_eval, optimize_chains
from fleetkit.repair import make_plan_dict, params_from_cfg, scan_items

ROOT = Path(__file__).resolve().parent.parent
SLICE_ROUTES = 3
SLICE_SCRIPT = r'''
import sys, json
sys.path.insert(0, {root!r})
from tests.test_determinism_rules import solve_slice
print(json.dumps(solve_slice(budget=3.0)[0]))
'''


def _slice_ctx(cfg):
    data = load_gtfs_zip(ROOT / "data/feeds/madison.zip", "2026-12-10", cfg=cfg)
    by_route: dict[str, list] = {}
    for t in data.trips:
        by_route.setdefault(t.route_id, []).append(t)
    routes = sorted(by_route, key=lambda r: (-len(by_route[r]), r))[:SLICE_ROUTES]
    sub = sorted((t for r in routes for t in by_route[r]), key=lambda t: (t.start_s, t.id))
    sub = [replace(t, seq=i) for i, t in enumerate(sub)]
    return build_context(data.feed_id, data.service_date, data.day_type, sub, data.stops, data.depots, cfg)


def solve_slice(budget: float = 3.0, overrides: dict | None = None):
    cfg = load_config(ROOT / "config.yaml", overrides=overrides)
    ctx = _slice_ctx(cfg)
    fs = prepare_flow(ctx, cfg, allow_in_memory=True)
    P = params_from_cfg(cfg)
    rep = optimize_chains(ctx, P, fs.chains, cfg, budget_s=budget, prebuilt_arcs=fs.arcs)
    plan = make_plan_dict(ctx, P, rep, run_id="det", scenario="fleet_min")
    return plan_hash(plan), plan, cfg


def _items(spans):
    """Build a minimal chain item list: pullout, trips/deadheads as (type, start, end)."""
    out = []
    for typ, a, b in spans:
        out.append({"type": typ, "start_s": a, "end_s": b, "km": 1.0, "depot_id": "D1" if typ in ("pullout", "pullin") else None})
    return out


def test_optimizer_reads_no_wall_clock():
    src = (ROOT / "fleetkit/optimize.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert "perf_counter" not in names and "time" not in {
        a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names
    }
    assert "max_time_in_seconds" not in src


def test_rules_r10_r11_r12_in_scan_items():
    cfg = load_config(ROOT / "config.yaml")
    P = params_from_cfg(cfg)
    assert P.turn_s == turn_margin_s(cfg["rules"]) == cfg["rules"]["min_layover_s"] + cfg["rules"]["recovery_s"]
    # R11: 400 s idle between trips passes R6 (300) but fails R6+R11 (600)
    items = _items([("pullout", 20000, 20100), ("trip", 20100, 21000), ("trip", 21400, 22000), ("pullin", 22000, 22100)])
    rules = {v["rule"] for v in scan_items(items, P)[0]}
    assert "R11" in rules and "R6" not in rules
    # R10: spread 14 h with tiny driving
    items = _items([("pullout", 18000, 18100), ("trip", 18100, 19000), ("trip", 60000, 68000), ("pullin", 68400, 68500)])
    assert "R10" in {v["rule"] for v in scan_items(items, P)[0]}
    # R12 off by default; on with a 11:00-14:00 window, a duty driving through it fails
    items = _items([("pullout", 36000, 36100), ("trip", 36100, 41000), ("trip", 41700, 46000), ("trip", 46700, 52000), ("pullin", 52000, 52100)])
    assert "R12" not in {v["rule"] for v in scan_items(items, P)[0]}
    P_on = params_from_cfg(cfg, break_window_len_s=10800)
    assert "R12" in {v["rule"] for v in scan_items(items, P_on)[0]}


def test_checker_enforces_r10_r11_r12_independently():
    cfg = load_config(ROOT / "config.yaml")
    r = cfg["rules"]
    loc = [43.07, -89.40]

    def plan_with(items, **pover):
        params = {
            "min_layover_s": r["min_layover_s"], "transfer_stop_s": r["transfer_stop_s"],
            "max_drive_before_break_s": r["max_drive_before_break_s"], "break_len_s": r["break_len_s"],
            "max_drive_day_s": r["max_drive_day_s"], "require_depot": True, "require_same_depot": True,
            "range_km": float(r["vehicle_range_km"]), "speed_kmh": 24.0, "time_factor": 1.2, "charge_s": 0,
            "recovery_s": r["recovery_s"], "max_spread_s": r["max_spread_s"],
            "break_window_start_s": r["break_window_start_s"], "break_window_len_s": r["break_window_len_s"],
        }
        params.update(pover)
        trips = [x for x in items if x["type"] == "trip"]
        for x in items:
            x.setdefault("from", loc)
            x.setdefault("to", loc)
        return {
            "params": params,
            "depots": [{"id": "D1", "lat": loc[0], "lon": loc[1]}],
            "trips": [{"id": x["trip_id"], "start_s": x["start_s"], "end_s": x["end_s"]} for x in trips],
            "chains": [{"id": 1, "trip_ids": [x["trip_id"] for x in trips], "items": items}],
        }

    def t(tid, a, b):
        return {"type": "trip", "trip_id": tid, "start_s": a, "end_s": b, "km": 1.0}

    def dep(kind, a, b):
        return {"type": kind, "depot_id": "D1", "start_s": a, "end_s": b, "km": 0.0}

    ok = plan_with([dep("pullout", 20000, 20000), t("A", 20000, 21000), t("B", 21600, 22000), dep("pullin", 22000, 22000)])
    assert check_plan(ok)["ok"]
    r11 = plan_with([dep("pullout", 20000, 20000), t("A", 20000, 21000), t("B", 21400, 22000), dep("pullin", 22000, 22000)])
    assert "R11" in check_plan(r11)["per_rule"]
    r10 = plan_with([dep("pullout", 18000, 18000), t("A", 18000, 19000), t("B", 64000, 66000), dep("pullin", 66000, 66000)])
    assert "R10" in check_plan(r10)["per_rule"]
    r12 = plan_with(
        [dep("pullout", 36000, 36000), t("A", 36000, 41000), t("B", 41700, 46000), t("C", 46700, 52000), dep("pullin", 52000, 52000)],
        break_window_len_s=10800,
    )
    assert "R12" in check_plan(r12)["per_rule"]


@pytest.mark.slow
def test_r12_window_changes_at_least_one_chain_and_stays_legal():
    h_off, plan_off, cfg_off = solve_slice(budget=3.0)
    h_on, plan_on, cfg_on = solve_slice(budget=3.0, overrides={"rules": {"break_window_len_s": 10800}})
    assert check_plan(plan_off, expected_rules=cfg_off["rules"])["ok"]
    chk_on = check_plan(plan_on, expected_rules=cfg_on["rules"])
    assert chk_on["ok"], chk_on["per_rule"]
    off = {tuple(c["trip_ids"]) for c in plan_off["chains"]}
    on = {tuple(c["trip_ids"]) for c in plan_on["chains"]}
    assert off != on


@pytest.mark.slow
def test_determinism_slow_machine(monkeypatch):
    h1, plan1, cfg = solve_slice(budget=3.0)
    real = time.perf_counter
    base = real()
    # Every unit of work now "costs" 3x the wall time: any wall-clock exit would cut search earlier.
    monkeypatch.setattr(time, "perf_counter", lambda: base + 3.0 * (real() - base))
    h2, _, _ = solve_slice(budget=3.0)
    assert h1 == h2
    assert check_plan(plan1, expected_rules=cfg["rules"])["ok"]


@pytest.mark.slow
def test_determinism_under_two_hash_seeds():
    hashes = []
    for seed in ("1", "987654"):
        env = dict(os.environ, PYTHONHASHSEED=seed)
        out = subprocess.run(
            [sys.executable, "-c", SLICE_SCRIPT.format(root=str(ROOT))],
            cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=900,
        )
        assert out.returncode == 0, out.stderr[-2000:]
        hashes.append(json.loads(out.stdout.strip().splitlines()[-1]))
    assert hashes[0] == hashes[1]


def test_fast_eval_rejects_spread_violation():
    cfg = load_config(ROOT / "config.yaml")
    ctx = _slice_ctx(cfg)
    P = params_from_cfg(cfg)
    # earliest and latest trip of the slice on one duty: spread far beyond 13 h
    first = min(range(len(ctx.trips)), key=lambda i: ctx.trips[i].start_s)
    last = max(range(len(ctx.trips)), key=lambda i: ctx.trips[i].end_s)
    assert ctx.trips[last].end_s - ctx.trips[first].start_s > P.max_spread_s
    loose = params_from_cfg(cfg, max_spread_s=0, max_drive_day_s=10**6, max_drive_before_break_s=10**6, range_km=1e9)
    tight = params_from_cfg(cfg, max_drive_day_s=10**6, max_drive_before_break_s=10**6, range_km=1e9)
    assert fast_eval(ctx, loose, [first, last]) is not None
    assert fast_eval(ctx, tight, [first, last]) is None
