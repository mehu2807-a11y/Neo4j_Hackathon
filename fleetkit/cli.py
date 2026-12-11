"""FleetKit CLI matching docs/MODEL-SPEC.md section 15 command contract."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from fleetkit.bound import lower_bound
from fleetkit.check import check_plan
from fleetkit.config import load_config
from fleetkit.coverage import compute_coverage
from fleetkit.flow import prepare_flow
from fleetkit.graph import load_day_from_store, open_store, persist_graph, persist_ingest, persist_solution
from fleetkit.ingest import load_gtfs_zip
from fleetkit.model import build_arcs, build_context, deadhead_evidence_pairs, format_deadhead_table
from fleetkit.pipeline import run_experiment, run_single_date
from fleetkit.repair import make_plan_dict, params_from_cfg
from fleetkit.report import duty_sheet_csv, report_markdown
from fleetkit.robust import simulate
from fleetkit.routes import run_routes_cli
from fleetkit.scenario import price_rules, scenario_cut_k, scenario_depot_closed, scenario_electric


def _cmd_ingest(args: argparse.Namespace) -> int:
    cfg = load_config(args.config) if args.config else load_config()
    data = load_gtfs_zip(args.feed, args.date, cfg=cfg)
    db = open_store(args.out)
    try:
        persist_ingest(db, data, cfg=cfg)
    finally:
        db.close()
    print(
        f"[ingest] {data.feed_id} ({data.day_type} {data.service_date}): "
        f"active_rows={data.raw_active_trips}, expanded_trips={len(data.trips)}, "
        f"stops={len(data.stops)}, routes={len(data.routes)}, depots={len(data.depots)} -> {args.out}"
    )
    g = data.geometry_check
    if g.get("sample"):
        print(
            f"[geometry] 50-trip check (sample={g['sample']}): "
            f"shape_vs_stops mean={g['mean_abs_diff_vs_stops_pct']}% max={g['max_abs_diff_vs_stops_pct']}%; "
            f"shape_vs_shape_hav mean={g['mean_abs_diff_vs_shape_haversine_pct']}% max={g['max_abs_diff_vs_shape_haversine_pct']}%"
        )
    return 0


def _cmd_graph(args: argparse.Namespace) -> int:
    cfg = load_config(args.config) if args.config else load_config()
    db = open_store(args.store)
    try:
        loaded = load_day_from_store(db, args.date)
        ctx = build_context(
            loaded["feed"]["id"],
            loaded["day"]["date"],
            loaded["day"]["day_type"],
            loaded["trips"],
            loaded["stops"],
            loaded["depots"],
            cfg,
        )
        arcs = build_arcs(ctx)
        counts = persist_graph(db, ctx, arcs)
    finally:
        db.close()
    print(
        f"[graph] trips={arcs.n}, pairs_examined={arcs.pairs_examined}, "
        f"arcs_kept={len(arcs.from_idx)}, persisted_can_follow={counts['can_follow']}, "
        f"depot_access={counts['depot_access']}, pruning={counts['pruning']}, build_s={arcs.build_seconds:.3f}"
    )
    pairs = deadhead_evidence_pairs(ctx, count=20)
    print(format_deadhead_table(pairs))
    return 0


def _cmd_solve(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    db = open_store(args.store)
    try:
        loaded = load_day_from_store(db, args.date)
        ctx = build_context(
            loaded["feed"]["id"],
            loaded["day"]["date"],
            loaded["day"]["day_type"],
            loaded["trips"],
            loaded["stops"],
            loaded["depots"],
            cfg,
        )
        fs = prepare_flow(ctx, cfg, cross_check=True, db=db, allow_in_memory=False)
        P = params_from_cfg(cfg)
        from fleetkit.optimize import optimize_chains

        rep = optimize_chains(ctx, P, fs.chains, cfg, prebuilt_arcs=fs.arcs)
        out_dir = Path(args.out)
        out_dir.mkdir(parents=True, exist_ok=True)
        plan = make_plan_dict(ctx, P, rep, run_id=out_dir.name, scenario="fleet_min")
        persist_solution(db, plan)
    finally:
        db.close()

    (out_dir / "plan.json").write_text(json.dumps(plan, indent=2), encoding="utf-8")
    (out_dir / "duty_sheets.csv").write_text(duty_sheet_csv(plan), encoding="utf-8")
    chk = check_plan(plan)
    print(
        f"[solve] flow_chains={fs.matching.chains}, repaired_vehicles={len(plan['chains'])}, "
        f"legal={chk['ok']}, violations={len(chk['violations'])} -> {out_dir / 'plan.json'}"
    )
    return 0 if chk["ok"] else 2


def _cmd_check(args: argparse.Namespace) -> int:
    plan_path = Path(args.plan)
    if not plan_path.exists():
        raise FileNotFoundError(f"Plan file not found: {plan_path}")
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    res = check_plan(plan)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(res, indent=2), encoding="utf-8")
    print(f"[check] ok={res['ok']} chains={res['chains']} violations={len(res['violations'])} uncovered={res['uncovered_trips']}")
    return 0 if res["ok"] else 2


def _cmd_bound(args: argparse.Namespace) -> int:
    plan_path = Path(args.plan)
    if not plan_path.exists():
        raise FileNotFoundError(f"Plan file not found: {plan_path}")
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    res = lower_bound(plan)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(res, indent=2), encoding="utf-8")
    print(f"[bound] V={res['vehicles']} >= LB={res['lb']} (conc={res['lb_concurrency']}, hours={res['lb_hours']}), gap={res['gap_pct']}%")
    return 0 if res["valid"] else 2


def _cmd_robust(args: argparse.Namespace) -> int:
    plan_path = Path(args.plan)
    if not plan_path.exists():
        raise FileNotFoundError(f"Plan file not found: {plan_path}")
    cfg = load_config(args.config)
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    res = simulate(plan, cfg)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(res, indent=2), encoding="utf-8")
    print(f"[robust] spares_p95={res['spares_p95']}, broken_chain_pct={res['broken_chain_pct']}% (seed={res['seed']}, n_sim={res['n_sim']})")
    return 0


def _cmd_scenario(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    db = open_store(args.store)
    try:
        loaded = load_day_from_store(db, args.date)
        ctx = build_context(
            loaded["feed"]["id"],
            loaded["day"]["date"],
            loaded["day"]["day_type"],
            loaded["trips"],
            loaded["stops"],
            loaded["depots"],
            cfg,
        )
        fs = prepare_flow(ctx, cfg, cross_check=False, db=db, allow_in_memory=False)
        P = params_from_cfg(cfg)
        from fleetkit.optimize import optimize_chains

        rep = optimize_chains(ctx, P, fs.chains, cfg, prebuilt_arcs=fs.arcs)
        out_dir = Path(args.out)
        out_dir.mkdir(parents=True, exist_ok=True)
        run_id = out_dir.name
        base_plan = make_plan_dict(ctx, P, rep, run_id=run_id, scenario="fleet_min")

        name = str(args.name)
        if name == "fleet_min":
            persist_solution(db, base_plan)
            (out_dir / "scenario_fleet_min.json").write_text(json.dumps({"vehicles": len(base_plan["chains"])}, indent=2), encoding="utf-8")
        elif name == "rule_price":
            prices = price_rules(ctx, fs.chains, cfg, base_plan, prebuilt_arcs=fs.arcs)
            persist_solution(db, base_plan, prices=prices)
            (out_dir / "scenario_rule_price.json").write_text(json.dumps(prices, indent=2), encoding="utf-8")
            print("[scenario rule_price]", prices)
        elif name == "cut_k":
            sc_plan, sc_res = scenario_cut_k(ctx, cfg, base_plan, run_id)
            persist_solution(db, sc_plan, scenarios_data=[{"name": "cut_k", "changes": f"k={sc_res['k']}", "result_vehicles": sc_res["vehicles"], "result_deadhead_km": None}])
            (out_dir / "scenario_cut_k.json").write_text(json.dumps(sc_res, indent=2), encoding="utf-8")
            print("[scenario cut_k]", sc_res["vehicles"], "dropped=", sc_res["dropped_trips"])
        elif name == "depot_closed":
            sc_plan, sc_res = scenario_depot_closed(ctx, fs.chains, cfg, base_plan, run_id, prebuilt_arcs=fs.arcs)
            persist_solution(db, sc_plan, scenarios_data=[{"name": "depot_closed", "changes": sc_res["closed_depot"], "result_vehicles": sc_res["vehicles"], "result_deadhead_km": sc_res["deadhead_km"]}])
            (out_dir / "scenario_depot_closed.json").write_text(json.dumps(sc_res, indent=2), encoding="utf-8")
            print("[scenario depot_closed]", sc_res)
        elif name == "electric":
            sc_plan, sc_res = scenario_electric(ctx, fs.chains, cfg, base_plan, run_id)
            persist_solution(db, sc_plan, scenarios_data=[{"name": "electric", "changes": f"range={sc_res['range_km']}", "result_vehicles": sc_res["vehicles"], "result_deadhead_km": None}])
            (out_dir / "scenario_electric.json").write_text(json.dumps(sc_res, indent=2), encoding="utf-8")
            print("[scenario electric]", sc_res["vehicles"], "infeasible=", sc_res["infeasible_chains"])
        else:
            raise ValueError(f"Unknown scenario: {name}")
    finally:
        db.close()
    return 0


def _cmd_report(args: argparse.Namespace) -> int:
    run_dir = Path(args.run)
    metrics_path = run_dir / "metrics.json"
    plan_path = run_dir / "plan.json"
    if metrics_path.exists():
        metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
        if "runs" in metrics and isinstance(metrics["runs"], list) and metrics["runs"]:
            metrics = metrics["runs"][0]
    elif plan_path.exists():
        # Synthesize full report if run directory only had solve/plan.json without metrics.json yet
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
        store_guess = Path("stores") / f"{plan['feed']}.rl"
        if not store_guess.exists():
            raise FileNotFoundError(f"metrics.json not found in {run_dir} and store {store_guess} not found")
        bundle = run_single_date(store_path=store_guess, date_str=plan["service_date"], cfg=load_config(), out_dir=run_dir, run_id=run_dir.name)
        metrics = bundle["metrics"]
    else:
        raise FileNotFoundError(f"Neither metrics.json nor plan.json found in {run_dir}")

    md = report_markdown(metrics)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(md, encoding="utf-8")
    if plan_path.exists():
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
        (out_path.parent / "duty_sheets.csv").write_text(duty_sheet_csv(plan), encoding="utf-8")
    print(f"[report] wrote {out_path} ({len(md)} chars)")
    return 0


def _cmd_experiment(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    feeds = [x.strip() for x in args.feeds.split(",") if x.strip()]
    dates = [x.strip() for x in args.dates.split(",") if x.strip()]
    res = run_experiment(
        feeds=feeds,
        dates=dates,
        cfg=cfg,
        out_dir=args.out,
        store_dir=args.store_dir,
        results_root=args.results_root,
    )
    for m in res["runs"]:
        print(
            f"[experiment] {m['run_id']}: V={m['chains']} LB={m['vehicles_lb']} gap={m['gap_pct']}% "
            f"band={m['band']} J={m['objective_J']} legal={m['legal']}"
        )
    if res["failures"]:
        print("[experiment] failures:", res["failures"], file=sys.stderr)
    return 0 if res["all_legal"] else 4


def _cmd_coverage(args: argparse.Namespace) -> int:
    cfg = load_config(args.config) if args.config else load_config()
    db = open_store(args.store)
    try:
        loaded = load_day_from_store(db, args.date)
    finally:
        db.close()

    feed_id = loaded["feed"]["id"]
    feed_zip = Path("data/feeds") / f"{feed_id}.zip"
    res = compute_coverage(
        loaded["stops"],
        loaded["trips"],
        demand_spec=args.demand,
        feed_path=feed_zip if feed_zip.exists() else None,
        service_date=loaded["day"]["date"],
        walk_radius_m=float(args.walk_radius_m),
        stop_spacing_m=float(args.stop_spacing_m),
        budget_vehicles=int(args.budget),
        max_routes=int(args.k),
        headway_min=float(args.headway_min),
        speed_kmh=float(args.speed_kmh),
        cfg=cfg,
    )
    res["meta"] = {
        "store_path": str(args.store),
        "service_date": str(loaded["day"]["date"]),
        "demand_spec": args.demand,
        "feed_path": str(feed_zip) if feed_zip.exists() else None,
    }
    out_p = Path(args.out)
    out_p.mkdir(parents=True, exist_ok=True)
    (out_p / "coverage.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    cov = res["coverage"]
    rts = res["routes"]
    print(
        f"[coverage] source={cov['demand_source']} covered_before={cov['covered_share']*100:.1f}% "
        f"-> after={rts['coverage_share_after']*100:.1f}% candidates={rts['candidates']} chosen={rts['chosen']} "
        f"vehicles_added={rts['vehicles_added']} -> {out_p / 'coverage.json'}"
    )
    return 0


def _cmd_routes(args: argparse.Namespace) -> int:
    res = run_routes_cli(
        args.coverage,
        budget_vehicles=int(args.budget),
        max_routes=int(args.k),
        headway_min=float(args.headway_min),
        speed_kmh=float(args.speed_kmh),
        cfg_path=args.config,
        out_dir=args.out,
    )
    rts = res["routes"]
    print(
        f"[routes] chosen={rts['chosen']} vehicles_added={rts['vehicles_added']} "
        f"generated_trips={res['generated_trips']} after={rts['coverage_share_after']*100:.1f}% "
        f"-> {Path(args.out) / 'routes.json'}"
    )
    return 0


def _cmd_ask(args: argparse.Namespace) -> int:
    from fleetkit.agent import ask_store, execute_readonly_cypher

    db = open_store(args.store)
    try:
        if getattr(args, "cypher", None):
            payload = execute_readonly_cypher(db, str(args.cypher), question=str(args.question))
        else:
            payload = ask_store(
                db,
                str(args.question),
                date_str=getattr(args, "date", None),
                scenario=str(getattr(args, "scenario", "fleet_min")),
            )
    finally:
        db.close()
    print(json.dumps(payload, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="fleetkit", description="FleetKit vehicle scheduling CLI")
    sub = p.add_subparsers(dest="command", required=True)

    p_ing = sub.add_parser("ingest", help="Ingest a GTFS zip into a Relate .rl store")
    p_ing.add_argument("--feed", required=True, help="Path to GTFS .zip")
    p_ing.add_argument("--out", required=True, help="Output .rl store path")
    p_ing.add_argument("--date", required=True, help="Service date YYYY-MM-DD")
    p_ing.add_argument("--config", default=None, help="Optional config.yaml")
    p_ing.set_defaults(func=_cmd_ingest)

    p_gr = sub.add_parser("graph", help="Build CAN_FOLLOW and DEPOT_ACCESS arcs in .rl store")
    p_gr.add_argument("--store", required=True, help="Path to .rl store")
    p_gr.add_argument("--date", required=True, help="Service date YYYY-MM-DD")
    p_gr.add_argument("--config", default=None, help="Optional config.yaml")
    p_gr.set_defaults(func=_cmd_graph)

    p_sv = sub.add_parser("solve", help="Solve vehicle chains and write plan.json")
    p_sv.add_argument("--store", required=True, help="Path to .rl store")
    p_sv.add_argument("--date", required=True, help="Service date YYYY-MM-DD")
    p_sv.add_argument("--config", default="config.yaml", help="Path to config.yaml")
    p_sv.add_argument("--out", required=True, help="Output run directory")
    p_sv.set_defaults(func=_cmd_solve)

    p_ck = sub.add_parser("check", help="Run standalone legality checker on plan.json")
    p_ck.add_argument("--plan", required=True, help="Path to plan.json")
    p_ck.add_argument("--out", required=True, help="Path to check.json")
    p_ck.set_defaults(func=_cmd_check)

    p_bd = sub.add_parser("bound", help="Compute independent lower bound on plan.json")
    p_bd.add_argument("--plan", required=True, help="Path to plan.json")
    p_bd.add_argument("--out", required=True, help="Path to bound.json")
    p_bd.set_defaults(func=_cmd_bound)

    p_rb = sub.add_parser("robust", help="Run fixed-seed delay robustness simulation")
    p_rb.add_argument("--plan", required=True, help="Path to plan.json")
    p_rb.add_argument("--config", default="config.yaml", help="Path to config.yaml")
    p_rb.add_argument("--out", required=True, help="Path to robust.json")
    p_rb.set_defaults(func=_cmd_robust)

    p_sc = sub.add_parser("scenario", help="Run a what-if scenario and persist (:Scenario) in .rl")
    p_sc.add_argument("--name", required=True, help="fleet_min | rule_price | cut_k | depot_closed | electric")
    p_sc.add_argument("--store", required=True, help="Path to .rl store")
    p_sc.add_argument("--config", default="config.yaml", help="Path to config.yaml")
    p_sc.add_argument("--out", required=True, help="Output directory")
    p_sc.add_argument("--date", default=None, help="Optional service date YYYY-MM-DD")
    p_sc.set_defaults(func=_cmd_scenario)

    p_rp = sub.add_parser("report", help="Generate report.md and CSV export for a run directory")
    p_rp.add_argument("--run", required=True, help="Run directory containing metrics.json")
    p_rp.add_argument("--out", required=True, help="Output Markdown path")
    p_rp.set_defaults(func=_cmd_report)

    p_ex = sub.add_parser("experiment", help="Run experiment across feeds and dates")
    p_ex.add_argument("--feeds", required=True, help="Comma-separated feed names or zip paths")
    p_ex.add_argument("--dates", required=True, help="Comma-separated service dates")
    p_ex.add_argument("--config", default="config.yaml", help="Path to config.yaml")
    p_ex.add_argument("--out", required=True, help="Output experiment directory")
    p_ex.add_argument("--store-dir", default="stores", help="Directory for rebuilt .rl stores (default: stores)")
    p_ex.add_argument("--results-root", default="results", help="Directory for per-run outputs (default: results)")
    p_ex.set_defaults(func=_cmd_experiment)

    p_cv = sub.add_parser("coverage", help="Analyze demand coverage and generate candidate corridors")
    p_cv.add_argument("--store", required=True, help="Path to .rl store")
    p_cv.add_argument("--date", required=True, help="Service date YYYY-MM-DD")
    p_cv.add_argument("--demand", default="none", help="Demand CSV path, ghsl, or none")
    p_cv.add_argument("--walk-radius-m", type=float, default=400.0, help="Walk radius in meters")
    p_cv.add_argument("--stop-spacing-m", type=float, default=400.0, help="Stop spacing in meters")
    p_cv.add_argument("--budget", type=int, default=5, help="Vehicle budget")
    p_cv.add_argument("--k", type=int, default=3, help="Max routes to suggest")
    p_cv.add_argument("--headway-min", type=float, default=15.0, help="Headway in minutes")
    p_cv.add_argument("--speed-kmh", type=float, default=20.0, help="Corridor speed in km/h")
    p_cv.add_argument("--config", default="config.yaml", help="Path to config.yaml")
    p_cv.add_argument("--out", required=True, help="Output directory")
    p_cv.set_defaults(func=_cmd_coverage)

    p_rt = sub.add_parser("routes", help="Select top corridors under budget and convert to trips")
    p_rt.add_argument("--coverage", required=True, help="Directory containing coverage.json")
    p_rt.add_argument("--budget", type=int, default=5, help="Maximum extra vehicles")
    p_rt.add_argument("--k", type=int, default=3, help="Maximum routes to suggest")
    p_rt.add_argument("--headway-min", type=float, default=15.0, help="Headway in minutes")
    p_rt.add_argument("--speed-kmh", type=float, default=20.0, help="Corridor speed in km/h")
    p_rt.add_argument("--config", default="config.yaml", help="Path to config.yaml")
    p_rt.add_argument("--out", required=True, help="Output directory")
    p_rt.set_defaults(func=_cmd_routes)

    p_ask = sub.add_parser("ask", help="Answer a planner question via read-only Cypher over Relate")
    p_ask.add_argument("question", help="Natural-language planner question")
    p_ask.add_argument("--store", default="stores/madison.rl", help="Path to Relate .rl store (default: stores/madison.rl)")
    p_ask.add_argument("--date", default=None, help="Optional service date YYYY-MM-DD")
    p_ask.add_argument("--scenario", default="fleet_min", help="Scenario name (default: fleet_min)")
    p_ask.add_argument("--cypher", default=None, help="Optional explicit read-only Cypher statement (write clauses rejected)")
    p_ask.set_defaults(func=_cmd_ask)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (FileNotFoundError, ValueError, KeyError, AssertionError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
