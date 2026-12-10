"""End-to-end single-date solve pipeline and multi-feed/multi-date experiment runner."""

from __future__ import annotations

import json
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fleetkit.baseline import compute_baseline_audit
from fleetkit.bound import lower_bound
from fleetkit.check import check_plan
from fleetkit.config import config_hash, locked_rule_diffs
from fleetkit.coverage import compute_coverage
from fleetkit.flow import max_bipartite_matching, prepare_flow
from fleetkit.graph import load_day_from_store, open_store, persist_graph, persist_ingest, persist_solution
from fleetkit.ilp import exact_ilp_slice
from fleetkit.ingest import load_gtfs_zip
from fleetkit.metrics import build_metrics, plan_hash
from fleetkit.model import build_arcs, build_context, deadhead_evidence_pairs
from fleetkit.optimize import optimize_chains
from fleetkit.repair import make_plan_dict, params_from_cfg
from fleetkit.report import duty_sheet_csv, report_markdown
from fleetkit.robust import simulate
from fleetkit.scenario import price_rules, scenario_cut_k, scenario_depot_closed, scenario_electric


def run_single_date(
    *,
    store_path: str | Path,
    date_str: str,
    cfg: dict[str, Any],
    out_dir: str | Path,
    run_id: str | None = None,
    ingest_info: dict[str, Any] | None = None,
    persist_to_store: bool = True,
    feed_path: str | Path | None = None,
    coverage_params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run full pipeline for one store and service date, writing plan/check/bound/robust/metrics/report/csv."""
    out_p = Path(out_dir)
    out_p.mkdir(parents=True, exist_ok=True)
    rid = run_id or out_p.name

    db = open_store(store_path)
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
        cfg,
    )

    fs = prepare_flow(ctx, cfg, cross_check=True)
    t_rep = time.perf_counter()
    P = params_from_cfg(cfg)
    rep = optimize_chains(ctx, P, fs.chains, cfg)
    repair_s = time.perf_counter() - t_rep

    plan = make_plan_dict(ctx, P, rep, run_id=rid, scenario="fleet_min")
    chk = check_plan(plan, expected_rules=cfg.get("rules"))

    # Full-day uncapped path cover bound
    arcs_uncapped = build_arcs(ctx, max_wait_s=10**9)
    lb_cover = arcs_uncapped.n - max_bipartite_matching(arcs_uncapped)
    bound = lower_bound(plan, lb_cover=lb_cover)

    rob = simulate(plan, cfg)
    p_hash = plan_hash(plan)

    deterministic = True
    if cfg.get("experiment", {}).get("determinism_recheck", True):
        fs2 = prepare_flow(ctx, cfg, cross_check=False)
        rep2 = optimize_chains(ctx, P, fs2.chains, cfg)
        p2 = make_plan_dict(ctx, P, rep2, run_id=rid, scenario="fleet_min")
        deterministic = (plan_hash(p2) == p_hash)

    sl = exact_ilp_slice(ctx, cfg, warm_segments=rep.segments)
    prices = price_rules(ctx, fs.chains, cfg, plan)
    _, dc_res = scenario_depot_closed(ctx, fs.chains, cfg, plan, rid)
    _, el_res = scenario_electric(ctx, fs.chains, cfg, plan, rid)
    _, ck_res = scenario_cut_k(ctx, cfg, plan, rid)

    cov_p = dict(coverage_params or {})
    zip_guess = feed_path
    if not zip_guess:
        cand_zip = Path("data/feeds") / f"{loaded['feed']['id']}.zip"
        if cand_zip.exists():
            zip_guess = cand_zip
    cov_bundle = compute_coverage(
        loaded["stops"],
        loaded["trips"],
        demand_spec=cov_p.get("demand_spec"),
        feed_path=zip_guess,
        service_date=date_str,
        walk_radius_m=float(cov_p.get("walk_radius_m", 400.0)),
        stop_spacing_m=float(cov_p.get("stop_spacing_m", 400.0)),
        budget_vehicles=int(cov_p.get("budget_vehicles", 5)),
        max_routes=int(cov_p.get("max_routes", 3)),
        headway_min=float(cov_p.get("headway_min", 15.0)),
        speed_kmh=float(cov_p.get("speed_kmh", 20.0)),
        cfg=cfg,
    )
    cov_bundle["meta"] = {
        "store_path": str(store_path),
        "service_date": date_str,
        "demand_spec": cov_p.get("demand_spec"),
        "feed_path": str(zip_guess) if zip_guess else None,
    }

    solve_s = fs.solve_seconds + repair_s
    span = sum(int(c["end_s"]) - int(c["start_s"]) for c in plan["chains"])
    drive_tot = sum(int(c["drive_s"]) for c in plan["chains"])
    break_tot = sum(int(c["break_s"]) for c in plan["chains"])
    gap_tot = max(0, span - drive_tot - break_tot)
    splits_by_rule: dict[str, int] = {}
    for sp in plan["splits"]:
        for r in sp["rules"]:
            splits_by_rule[r] = splits_by_rule.get(r, 0) + 1

    info = ingest_info or {}
    evidence = {
        "arcs": {
            "trips": len(ctx.trips),
            "pairs_examined": fs.arcs.pairs_examined,
            "arcs_kept": len(fs.arcs.from_idx),
            "build_seconds": fs.arcs.build_seconds,
        },
        "deadhead_pairs": deadhead_evidence_pairs(ctx, count=20),
        "geometry": info.get("geometry_check", {}),
        "frequencies": {
            "templates": info.get("frequency_templates", 0),
            "expanded": info.get("expanded_from_frequencies", 0),
            "expected": info.get("expected_from_frequencies", 0),
        },
        "flow": {
            "ssp_chains": fs.matching.chains,
            "ssp_cost": fs.matching.cost_centi,
            "ssp_seconds": fs.matching.seconds,
            "assignment_chains": fs.cross_check.chains if fs.cross_check else None,
            "assignment_cost": fs.cross_check.cost_centi if fs.cross_check else None,
            "assignment_seconds": fs.cross_check.seconds if fs.cross_check else None,
        },
        "repair": {
            "policy": str(cfg["model"]["repair_policy"]),
            "splits_created": rep.splits_created,
            "merges": rep.merges_done,
            "effective_splits": len(plan["splits"]),
            "splits_by_rule": dict(sorted(splits_by_rule.items())),
        },
        "slice": asdict(sl),
        "utilisation": (
            lambda dp, bp: {"drive_pct": dp, "break_pct": bp, "gap_pct": round(100.0 - dp - bp, 2)}
        )(round(drive_tot / max(span, 1) * 100.0, 2), round(break_tot / max(span, 1) * 100.0, 2)),
        "robust": rob,
        "bound": bound,
    }

    baseline_res = compute_baseline_audit(ctx, P, cfg)
    run_warnings: list[str] = []
    run_warnings.extend(bound.get("warnings") or [])
    if sl.warning:
        run_warnings.append(sl.warning)
    run_warnings.extend(cov_bundle.get("warnings") or [])
    metrics = build_metrics(
        run_id=rid,
        feed_name=loaded["feed"]["id"],
        service_date=date_str,
        day_type=loaded["day"]["day_type"],
        cfg=cfg,
        trips_total=info.get("raw_active_trips", len(ctx.trips)),
        trips_expanded=len(ctx.trips),
        plan=plan,
        chk=chk,
        bound=bound,
        robust=rob,
        slice_res=asdict(sl),
        prices=prices,
        dc_res=dc_res,
        el_res=el_res,
        ck_res=ck_res,
        graph_s=fs.graph_seconds,
        solve_s=solve_s,
        deterministic=deterministic,
        flow_ssp_chains=fs.matching.chains,
        flow_assign_chains=fs.cross_check.chains if fs.cross_check else None,
        evidence=evidence,
        coverage_res=cov_bundle["coverage"],
        routes_res=cov_bundle["routes"],
        baseline_res=baseline_res,
        warnings_list=run_warnings,
    )

    if persist_to_store:
        db = open_store(store_path)
        try:
            persist_solution(
                db,
                plan,
                prices=prices,
                scenarios_data=[
                    {
                        "name": "depot_closed",
                        "changes": dc_res["closed_depot"],
                        "result_vehicles": dc_res["vehicles"],
                        "result_deadhead_km": dc_res["deadhead_km"],
                    },
                    {
                        "name": "electric",
                        "changes": f"range={el_res['range_km']}",
                        "result_vehicles": el_res["vehicles"],
                        "result_deadhead_km": None,
                    },
                    {
                        "name": "cut_k",
                        "changes": f"k={ck_res['k']}",
                        "result_vehicles": ck_res["vehicles"],
                        "result_deadhead_km": None,
                    },
                    {
                        "name": "rule_price",
                        "changes": ",".join(p["rule"] for p in prices),
                        "result_vehicles": len(plan["chains"]),
                        "result_deadhead_km": round(sum(c["deadhead_km"] for c in plan["chains"]), 2),
                    },
                ],
            )
        finally:
            db.close()

    (out_p / "plan.json").write_text(json.dumps(plan, indent=2), encoding="utf-8")
    (out_p / "check.json").write_text(json.dumps(chk, indent=2), encoding="utf-8")
    (out_p / "bound.json").write_text(json.dumps(bound, indent=2), encoding="utf-8")
    (out_p / "robust.json").write_text(json.dumps(rob, indent=2), encoding="utf-8")
    (out_p / "coverage.json").write_text(json.dumps(cov_bundle, indent=2), encoding="utf-8")
    (out_p / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    (out_p / "report.md").write_text(report_markdown(metrics), encoding="utf-8")
    (out_p / "duty_sheets.csv").write_text(duty_sheet_csv(plan), encoding="utf-8")
    return {"run_id": rid, "metrics": metrics, "plan": plan, "check": chk, "coverage": cov_bundle}


def resolve_feed_zip(feed_spec: str) -> Path:
    p = Path(feed_spec)
    if p.exists():
        return p
    cand = Path("data/feeds") / (feed_spec if feed_spec.endswith(".zip") else f"{feed_spec}.zip")
    if cand.exists():
        return cand
    raise FileNotFoundError(f"Feed zip not found for {feed_spec!r}")


def run_experiment(
    *,
    feeds: list[str],
    dates: list[str],
    cfg: dict[str, Any],
    out_dir: str | Path,
) -> dict[str, Any]:
    """Run experiment across feeds x dates; always writes <out_dir>/metrics.json even on failure."""
    out_p = Path(out_dir)
    out_p.mkdir(parents=True, exist_ok=True)
    locked_diffs = locked_rule_diffs(cfg)

    runs_metrics: list[dict[str, Any]] = []
    failures: list[dict[str, str]] = []

    for f_spec in feeds:
        try:
            zip_path = resolve_feed_zip(f_spec)
            store_path = Path("stores") / f"{zip_path.stem}.rl"
        except Exception as exc:
            failures.append({"feed": f_spec, "date": "*", "error": str(exc)})
            continue

        for date_str in dates:
            rid = f"{zip_path.stem}-{date_str}"
            try:
                data = load_gtfs_zip(zip_path, date_str, cfg=cfg)
                ctx = build_context(
                    data.feed_id,
                    data.service_date,
                    data.day_type,
                    data.trips,
                    data.stops,
                    data.depots,
                    cfg,
                )
                arcs = build_arcs(ctx)
                db = open_store(store_path)
                try:
                    persist_ingest(db, data, cfg=cfg)
                    persist_graph(db, ctx, arcs)
                finally:
                    db.close()

                run_dir = Path("results") / rid
                bundle = run_single_date(
                    store_path=store_path,
                    date_str=date_str,
                    cfg=cfg,
                    out_dir=run_dir,
                    run_id=rid,
                    ingest_info={
                        "raw_active_trips": data.raw_active_trips,
                        "frequency_templates": data.frequency_templates,
                        "expanded_from_frequencies": data.expanded_from_frequencies,
                        "expected_from_frequencies": data.expected_from_frequencies,
                        "geometry_check": data.geometry_check,
                    },
                    persist_to_store=True,
                    feed_path=zip_path,
                )
                runs_metrics.append(bundle["metrics"])
            except Exception as exc:
                failures.append({"feed": f_spec, "date": date_str, "error": str(exc)})

    all_legal = (
        len(failures) == 0
        and len(locked_diffs) == 0
        and len(runs_metrics) > 0
        and all(bool(m.get("legal")) and int(m.get("uncovered_trips", 1)) == 0 for m in runs_metrics)
    )
    payload: dict[str, Any] = {
        "schema_version": "1.0",
        "score_version": "score_v1",
        "experiment": out_p.name,
        "feeds": feeds,
        "dates": dates,
        "config_hash": config_hash(cfg),
        "locked_rule_changes": locked_diffs,
        "all_legal": all_legal,
        "failures": failures,
        "runs": runs_metrics,
    }
    if len(runs_metrics) == 1:
        # Also surface primary run keys at top level when single run
        for k, v in runs_metrics[0].items():
            if k not in payload:
                payload[k] = v
    elif runs_metrics:
        payload["coverage"] = runs_metrics[0].get("coverage")
        payload["routes"] = runs_metrics[0].get("routes")

    (out_p / "metrics.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload
