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
from fleetkit.ilp import exact_ilp_slice, ilp_slice_table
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
    use_relate_graph: bool = True,
) -> dict[str, Any]:
    """Run full pipeline for one store and service date, writing plan/check/bound/robust/metrics/report/csv."""
    t_pipe0 = time.perf_counter()
    out_p = Path(out_dir)
    out_p.mkdir(parents=True, exist_ok=True)
    rid = run_id or out_p.name

    db = open_store(store_path)
    try:
        loaded = load_day_from_store(db, date_str)
        from fleetkit.graphrepo import get_service_day_context

        sd_ctx, _ = get_service_day_context(db, date_str)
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

    fs = prepare_flow(
        ctx,
        cfg,
        cross_check=True,
        store_path=store_path if use_relate_graph else None,
        allow_in_memory=not use_relate_graph,
    )
    t_rep = time.perf_counter()
    P = params_from_cfg(cfg)
    rep = optimize_chains(ctx, P, fs.chains, cfg, prebuilt_arcs=fs.arcs)
    repair_s = time.perf_counter() - t_rep

    plan = make_plan_dict(ctx, P, rep, run_id=rid, scenario="fleet_min")
    chk = check_plan(plan, expected_rules=cfg.get("rules"))

    # Standalone independent lower bound (never calls solver build_arcs)
    bound = lower_bound(plan)

    rob = simulate(plan, cfg)
    p_hash = plan_hash(plan)

    deterministic = True
    if cfg.get("experiment", {}).get("determinism_recheck", True):
        fs2 = prepare_flow(
            ctx,
            cfg,
            cross_check=False,
            store_path=store_path if use_relate_graph else None,
            allow_in_memory=not use_relate_graph,
        )
        rep2 = optimize_chains(ctx, P, fs2.chains, cfg, prebuilt_arcs=fs2.arcs)
        p2 = make_plan_dict(ctx, P, rep2, run_id=rid, scenario="fleet_min")
        deterministic = (plan_hash(p2) == p_hash)

    arcs_complete = (ingest_info or {}).get("graph_pruning", "none") == "none"
    sl = exact_ilp_slice(ctx, cfg, warm_segments=rep.segments, prebuilt_arcs=fs.arcs, arcs_complete=arcs_complete)
    ilp_rows = ilp_slice_table(
        ctx, cfg, warm_segments=rep.segments, prebuilt_arcs=fs.arcs, dense=sl, arcs_complete=arcs_complete
    )
    prices = price_rules(ctx, fs.chains, cfg, plan, prebuilt_arcs=fs.arcs)
    _, dc_res = scenario_depot_closed(ctx, fs.chains, cfg, plan, rid, prebuilt_arcs=fs.arcs)
    _, el_res = scenario_electric(ctx, fs.chains, cfg, plan, rid)
    _, ck_res = scenario_cut_k(ctx, cfg, plan, rid)

    cov_p = dict(coverage_params or {})
    zip_guess = feed_path
    if not zip_guess:
        cand_zip = Path("data/feeds") / f"{loaded['feed']['id']}.zip"
        if cand_zip.exists():
            zip_guess = cand_zip
    demand_spec = cov_p.get("demand_spec")
    if demand_spec is None:
        demand_spec = ((cfg.get("coverage") or {}).get("demand_files") or {}).get(loaded["feed"]["id"])
    cov_bundle = compute_coverage(
        loaded["stops"],
        loaded["trips"],
        demand_spec=demand_spec,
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
        "demand_spec": demand_spec,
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
    gm = dict(fs.graph_meta or {})
    total_pipe_s = round(time.perf_counter() - t_pipe0, 3)
    arcs_solver_n = (info.get("arcs_solver") if "arcs_solver" in info else gm.get("arcs_store")) or len(fs.arcs.from_idx)
    arcs_store_n = gm.get("arcs_store", len(fs.arcs.from_idx))
    pruning_desc = info.get("graph_pruning") or ("none" if arcs_store_n == arcs_solver_n else f"pruned_to_{arcs_store_n}")
    graph_info = {
        "source": gm.get("source", "relate" if use_relate_graph else "in_memory_explicit"),
        "arcs_solver": int(arcs_solver_n),
        "arcs_store": int(arcs_store_n),
        "arcs_used": int(len(fs.arcs.from_idx)),
        "arcs_full_legal": int(arcs_solver_n),
        "pruning": pruning_desc,
        "depot_access_edges": int(gm.get("depot_access_edges", 0)),
        "depot_feasible_roundtrips": int(gm.get("depot_feasible_roundtrips", 0)),
        "nodes_queried": int(gm.get("nodes_queried", 0)),
        "rels_queried": int(gm.get("rels_queried", 0)),
        "query_s": float(gm.get("query_s", fs.graph_seconds)),
    }
    evidence["graph"] = graph_info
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
        graph_info=graph_info,
        total_pipeline_s=total_pipe_s,
    )
    exact_trips = sum(int(r["trips"]) for r in ilp_rows)
    metrics["ilp_slices"] = ilp_rows
    metrics["exactness_statement"] = (
        f"Exact CP-SAT checks cover {len(ilp_rows)} slices ({exact_trips} trip-slots, up to "
        f"{max(r['share_of_day_pct'] for r in ilp_rows)}% of the day each); the whole-day statement rests on the "
        f"lower bound: the plan uses {metrics['chains']} vehicles, at most {metrics['gap_pct']}% above LB "
        f"{metrics['vehicles_lb']} under R1-R12."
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
    store_dir: str | Path = "stores",
    results_root: str | Path = "results",
) -> dict[str, Any]:
    """Run experiment across feeds x dates; always writes <out_dir>/metrics.json even on failure.

    Stores are rebuilt under store_dir and per-run outputs go to results_root/<feed>-<date>;
    `make verify` points both at a temp directory so committed artifacts are never touched.
    """
    out_p = Path(out_dir)
    out_p.mkdir(parents=True, exist_ok=True)
    locked_diffs = locked_rule_diffs(cfg)

    runs_metrics: list[dict[str, Any]] = []
    failures: list[dict[str, str]] = []

    for f_spec in feeds:
        try:
            zip_path = resolve_feed_zip(f_spec)
            Path(store_dir).mkdir(parents=True, exist_ok=True)
            store_path = Path(store_dir) / f"{zip_path.stem}.rl"
        except Exception as exc:
            failures.append({"feed": f_spec, "date": "*", "error": str(exc)})
            continue

        if store_path.exists():
            # Rebuild cleanly during full experiment runs so deleted edge pages never bloat .rl > 100MB
            store_path.unlink()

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
                # Persist 100% unpruned arcs for demo weekday / single-date stores; explicit top-30 for secondary multi-date archives (<100MB GitHub limit)
                top_k = None if (len(dates) == 1 or date_str == "2026-12-10" or date_str == dates[0]) else 30
                db = open_store(store_path)
                try:
                    persist_ingest(db, data, cfg=cfg)
                    gr_counts = persist_graph(db, ctx, arcs, top_k_store=top_k)
                finally:
                    db.close()

                run_dir = Path(results_root) / rid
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
                        "arcs_solver": gr_counts["arcs_solver"],
                        "graph_pruning": gr_counts["pruning"],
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
