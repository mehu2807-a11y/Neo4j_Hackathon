"""Run persistence, cached artifact readers, and non-blocking pipeline adapters for FleetKit UI."""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import shutil
import traceback
from pathlib import Path
from typing import Any, Callable

import streamlit as st

from fleetkit.bound import lower_bound
from fleetkit.check import check_plan
from fleetkit.config import DEFAULT_CONFIG, load_config
from fleetkit.coverage import compute_coverage
from fleetkit.flow import prepare_flow
from fleetkit.graph import load_day_from_store, open_store, persist_graph, persist_ingest
from fleetkit.ingest import (
    city_centre_depot,
    count_trips_for_date,
    inspect_gtfs_zip,
    load_gtfs_zip,
    propose_depots_for_date,
)
from fleetkit.model import build_arcs, build_context
from fleetkit.pipeline import run_single_date
from fleetkit.repair import make_plan_dict, params_from_cfg, repair_all
from fleetkit.routes import add_corridors_to_plan
from fleetkit.scenario import (
    scenario_cut_k,
    scenario_depot_closed,
    scenario_electric,
)

ROOT_DIR = Path(__file__).resolve().parent.parent
RUNS_DIR = ROOT_DIR / "runs"
RESULTS_DIR = ROOT_DIR / "results"
FEEDS_DIR = ROOT_DIR / "data" / "feeds"
DEMO_RUN_ID = "demo-madison-weekday"


def list_available_feeds() -> list[Path]:
    """List bundled GTFS zip feeds in data/feeds/."""
    if not FEEDS_DIR.exists():
        return []
    return sorted(FEEDS_DIR.glob("*.zip"), key=lambda p: p.name.lower())


def list_saved_runs() -> list[str]:
    """List saved run_ids under runs/ sorted newest-first by modified time."""
    if not RUNS_DIR.exists():
        return []
    dirs = [
        d for d in RUNS_DIR.iterdir()
        if d.is_dir() and (d / "metrics.json").exists() and (d / "plan.json").exists()
    ]
    dirs.sort(key=lambda d: d.stat().st_mtime, reverse=True)
    return [d.name for d in dirs]


def ensure_demo_run() -> str | None:
    """Seed runs/demo-madison-weekday from bundled precomputed results if missing."""
    demo_dir = RUNS_DIR / DEMO_RUN_ID
    if (demo_dir / "metrics.json").exists() and (demo_dir / "plan.json").exists():
        return DEMO_RUN_ID

    src_candidates = [
        RESULTS_DIR / "madison-2026-12-10",
        RESULTS_DIR / "exp1",
    ]
    for src in src_candidates:
        if (src / "metrics.json").exists() and (src / "plan.json").exists():
            demo_dir.mkdir(parents=True, exist_ok=True)
            for fname in (
                "metrics.json",
                "plan.json",
                "duty_sheets.csv",
                "report.md",
                "check.json",
                "bound.json",
                "robust.json",
                "coverage.json",
            ):
                sp = src / fname
                if sp.exists():
                    shutil.copy2(sp, demo_dir / fname)
            return DEMO_RUN_ID
    return None


def resolve_run_dir(run_id: str) -> Path:
    """Resolve run directory under runs/<run_id> or results/<run_id>."""
    p = RUNS_DIR / run_id
    if p.exists():
        return p
    p2 = RESULTS_DIR / run_id
    if p2.exists():
        return p2
    return p


@st.cache_data(show_spinner=False)
def cached_inspect_gtfs_zip(feed_path_str: str, mtime: float) -> dict[str, Any]:
    """Validate and summarize a GTFS zip without reloading unnecessarily."""
    _ = mtime
    return inspect_gtfs_zip(feed_path_str)


@st.cache_data(show_spinner=False)
def cached_trip_count_for_date(feed_path_str: str, date_str: str, mtime: float) -> int:
    """Count active trips for a chosen date before solving."""
    _ = mtime
    return count_trips_for_date(feed_path_str, date_str)


@st.cache_data(show_spinner=False)
def cached_propose_depots(feed_path_str: str, date_str: str, mtime: float) -> list[dict[str, Any]]:
    """Propose D1/D2 proxy depots from earliest/latest active trips."""
    _ = mtime
    return propose_depots_for_date(feed_path_str, date_str)


@st.cache_data(show_spinner=False)
def cached_city_centre_depot(feed_path_str: str, mtime: float) -> list[dict[str, Any]]:
    """Compute a single city-centre fallback depot from stops mean."""
    _ = mtime
    return city_centre_depot(feed_path_str)


@st.cache_data(show_spinner=False)
def load_run_metrics(run_id: str, run_dir_str: str, mtime: float = 0.0) -> dict[str, Any]:
    """Cached disk reader for metrics.json keyed by run_id."""
    _ = (run_id, mtime)
    p = Path(run_dir_str) / "metrics.json"
    if not p.exists():
        raise FileNotFoundError(f"metrics.json not found in {run_dir_str}")
    return json.loads(p.read_text(encoding="utf-8"))


@st.cache_data(show_spinner=False)
def load_run_plan(run_id: str, run_dir_str: str, mtime: float = 0.0) -> dict[str, Any]:
    """Cached disk reader for plan.json keyed by run_id."""
    _ = (run_id, mtime)
    p = Path(run_dir_str) / "plan.json"
    if not p.exists():
        raise FileNotFoundError(f"plan.json not found in {run_dir_str}")
    return json.loads(p.read_text(encoding="utf-8"))


@st.cache_data(show_spinner=False)
def load_run_duty_csv(run_id: str, run_dir_str: str, mtime: float = 0.0) -> str:
    """Cached disk reader for duty_sheets.csv keyed by run_id."""
    _ = (run_id, mtime)
    p = Path(run_dir_str) / "duty_sheets.csv"
    return p.read_text(encoding="utf-8") if p.exists() else ""


@st.cache_data(show_spinner=False)
def load_run_report(run_id: str, run_dir_str: str, mtime: float = 0.0) -> str:
    """Cached disk reader for report.md keyed by run_id."""
    _ = (run_id, mtime)
    p = Path(run_dir_str) / "report.md"
    return p.read_text(encoding="utf-8") if p.exists() else ""


@st.cache_data(show_spinner=False)
def load_run_coverage(run_id: str, run_dir_str: str, mtime: float = 0.0) -> dict[str, Any] | None:
    """Cached disk reader for coverage.json keyed by run_id."""
    _ = (run_id, mtime)
    p = Path(run_dir_str) / "coverage.json"
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def resolve_store_path(bundle: dict[str, Any]) -> Path | None:
    """Resolve the Relate .rl store path for an active run bundle."""
    meta = bundle.get("meta") or {}
    cand = meta.get("store_path")
    if cand and Path(cand).exists():
        return Path(cand)
    feed = str((bundle.get("metrics") or {}).get("feed") or "")
    for p in (ROOT_DIR / "stores" / f"ui_{feed}.rl", ROOT_DIR / "stores" / f"{feed}.rl"):
        if p.exists():
            return p
    return None


@st.cache_data(show_spinner=False)
def load_relate_stats_cached(run_id: str, store_path_str: str, store_mtime: float, date_str: str) -> dict[str, Any]:
    """Cached live Relate graph statistics and Cypher-only invariant checks."""
    _ = (run_id, store_mtime)
    from fleetkit.graphrepo import get_graph_stats, verify_graph_invariants

    db = open_store(store_path_str)
    try:
        stats = get_graph_stats(db)
        invariants = verify_graph_invariants(db, date_str, scenario="fleet_min")
        return {"stats": stats, "invariants": invariants}
    finally:
        db.close()


@st.cache_data(show_spinner=False)
def query_relate_neighborhood_cached(
    run_id: str,
    store_path_str: str,
    store_mtime: float,
    entity_type: str,
    entity_id: str,
    date_str: str,
    scenario: str,
) -> dict[str, Any]:
    """Cached Relate neighborhood subgraph & Cypher trace query."""
    _ = (run_id, store_mtime)
    from fleetkit.graphrepo import get_entity_neighborhood

    db = open_store(store_path_str)
    try:
        return get_entity_neighborhood(db, entity_type, entity_id, date_str, scenario=scenario)
    finally:
        db.close()


@st.cache_data(show_spinner=False)
def query_relate_chain_trace_cached(
    run_id: str,
    store_path_str: str,
    store_mtime: float,
    chain_id: int,
    date_str: str,
    scenario: str,
) -> dict[str, Any]:
    """Cached Relate decision trace for a vehicle chain."""
    _ = (run_id, store_mtime)
    from fleetkit.graphrepo import get_chain_decision_trace

    db = open_store(store_path_str)
    try:
        return get_chain_decision_trace(db, int(chain_id), date_str, scenario=scenario)
    finally:
        db.close()


@st.cache_data(show_spinner=False)
def query_relate_depot_impact_cached(
    run_id: str,
    store_path_str: str,
    store_mtime: float,
    depot_id: str,
    date_str: str,
    scenario: str,
) -> dict[str, Any]:
    """Cached Relate depot-closure impact traversal."""
    _ = (run_id, store_mtime)
    from fleetkit.graphrepo import get_depot_closure_impact

    db = open_store(store_path_str)
    try:
        rows, meta = get_depot_closure_impact(db, depot_id, date_str, scenario=scenario)
        return {"rows": rows, "meta": meta}
    finally:
        db.close()


@st.cache_data(show_spinner=False)
def query_relate_connectivity_gaps_cached(
    run_id: str,
    store_path_str: str,
    store_mtime: float,
    date_str: str,
) -> dict[str, Any]:
    """Cached Relate query for trips with zero predecessors or successors."""
    _ = (run_id, store_mtime)
    from fleetkit.graphrepo import get_trip_connectivity_gaps

    db = open_store(store_path_str)
    try:
        rows, meta = get_trip_connectivity_gaps(db, date_str)
        return {"rows": rows, "meta": meta}
    finally:
        db.close()


def load_run_bundle(run_id: str) -> dict[str, Any]:
    """Load complete saved run artifacts from disk using cached file readers."""
    rdir = resolve_run_dir(run_id)
    if not rdir.exists():
        raise FileNotFoundError(f"Saved run directory not found: {rdir}")
    rdir_s = str(rdir)
    mt_m = (rdir / "metrics.json").stat().st_mtime if (rdir / "metrics.json").exists() else 0.0
    mt_p = (rdir / "plan.json").stat().st_mtime if (rdir / "plan.json").exists() else 0.0
    mt_c = (rdir / "coverage.json").stat().st_mtime if (rdir / "coverage.json").exists() else 0.0
    mt_r = (rdir / "report.md").stat().st_mtime if (rdir / "report.md").exists() else 0.0
    mt_d = (rdir / "duty_sheets.csv").stat().st_mtime if (rdir / "duty_sheets.csv").exists() else 0.0

    metrics = load_run_metrics(run_id, rdir_s, mt_m)
    plan = load_run_plan(run_id, rdir_s, mt_p)
    coverage = load_run_coverage(run_id, rdir_s, mt_c)
    if coverage is None and ("coverage" in metrics or "routes" in metrics):
        coverage = {
            "coverage": metrics.get("coverage") or {},
            "routes": metrics.get("routes") or {},
            "corridors": [],
            "uncovered_cells": [],
            "served_stops": [],
            "existing_routes": [],
        }
    return {
        "run_id": run_id,
        "run_dir": rdir_s,
        "metrics": metrics,
        "plan": plan,
        "duty_csv": load_run_duty_csv(run_id, rdir_s, mt_d),
        "report_md": load_run_report(run_id, rdir_s, mt_r),
        "coverage": coverage,
        "meta": _load_json_opt(rdir / "run_meta.json"),
        "rule_relaxations": _load_json_opt(rdir / "rule_relaxations.json") or {},
        "with_routes": _load_json_opt(rdir / "scenario_with_routes.json"),
    }


def _load_json_opt(path: Path) -> Any:
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            logging.getLogger(__name__).warning("Failed to parse optional JSON %s: %s", path, exc)
            return None
    return None


def make_run_id(feed_id: str, date_str: str) -> str:
    ts = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    safe_feed = "".join(ch for ch in feed_id if ch.isalnum() or ch in ("-", "_")) or "feed"
    return f"{safe_feed}-{date_str}-{ts}"


def build_ui_config(
    *,
    rules_ui: dict[str, Any],
    costs_ui: dict[str, Any],
    advanced_ui: dict[str, Any],
    scenario_ui: dict[str, Any],
    depots_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    """Assemble validated config dictionary from UI controls matching config.yaml keys."""
    overrides: dict[str, Any] = {
        "rules": {
            "min_layover_s": int(rules_ui.get("min_layover_s", 300)),
            "max_drive_before_break_s": int(round(float(rules_ui.get("max_drive_before_break_h", 4.5)) * 3600)),
            "break_len_s": int(round(float(rules_ui.get("break_len_min", 45)) * 60)),
            "max_drive_day_s": int(round(float(rules_ui.get("max_drive_day_h", 9.0)) * 3600)),
            "vehicle_range_km": float(rules_ui.get("vehicle_range_km", 400)),
        },
        "cost": {
            "vehicle_year_usd": float(costs_ui.get("vehicle_year_usd", 300000)),
            "driver_hour_usd": float(costs_ui.get("driver_hour_usd", 35.0)),
            "fuel_km_usd": float(costs_ui.get("fuel_km_usd", 0.45)),
        },
        "model": {
            "deadhead_speed_kmh": float(advanced_ui.get("deadhead_speed_kmh", 24.0)),
            "time_factor": float(advanced_ui.get("deadhead_time_factor", 1.20)),
            "max_deadhead_s": int(round(float(advanced_ui.get("max_deadhead_min", 60)) * 60)),
            "repair_policy": str(advanced_ui.get("repair_policy", "split_first_break")),
            "ilp_slice_routes": int(advanced_ui.get("ilp_slice_routes", 4)),
            "ilp_time_limit_s": int(advanced_ui.get("ilp_time_limit_s", 60)),
        },
        "sim": {
            "n_sim": int(advanced_ui.get("n_sim", 200)),
            "seed": int(advanced_ui.get("seed", 42)),
        },
        "scenario": {
            "cut_k": int(scenario_ui.get("cut_k_vehicles", 5)),
            "closed_depot": str(scenario_ui.get("closed_depot", "auto")),
        },
        "electric": {
            "range_km": float(scenario_ui.get("electric_range_km", 220)),
            "charge_min": int(scenario_ui.get("electric_charge_min", 60)),
        },
    }
    cfg = load_config(ROOT_DIR / "config.yaml", overrides=overrides)
    clean_depots = []
    for idx, row in enumerate(depots_rows or []):
        did = str(row.get("id") or f"D{idx+1}").strip()
        name = str(row.get("name") or did).strip()
        try:
            lat = float(row["lat"])
            lon = float(row["lon"])
        except (KeyError, TypeError, ValueError):
            continue
        clean_depots.append({"id": did, "name": name, "lat": lat, "lon": lon})
    if clean_depots:
        cfg["depots"] = clean_depots
    return cfg


def save_uploaded_zip(uploaded_bytes: bytes, filename: str) -> Path:
    """Persist uploaded GTFS zip cleanly inside runs/_uploads for inspection & ingest."""
    up_dir = RUNS_DIR / "_uploads"
    up_dir.mkdir(parents=True, exist_ok=True)
    safe_name = Path(filename).name
    out = up_dir / safe_name
    out.write_bytes(uploaded_bytes)
    return out


def save_uploaded_demand(uploaded_bytes: bytes, filename: str) -> Path:
    """Persist uploaded demand CSV inside runs/_uploads."""
    up_dir = RUNS_DIR / "_uploads"
    up_dir.mkdir(parents=True, exist_ok=True)
    out = up_dir / f"demand_{Path(filename).name}"
    out.write_bytes(uploaded_bytes)
    return out


def execute_fleetkit_run(
    *,
    feed_path: Path,
    date_str: str,
    cfg: dict[str, Any],
    coverage_params: dict[str, Any],
    question: str,
    progress_cb: Callable[[str, str], None] | None = None,
) -> dict[str, Any]:
    """Run full CLI pipeline for UI, capturing step boundary failures without UI tracebacks."""
    step = "init"
    run_id = make_run_id(feed_path.stem, date_str)
    run_dir = RUNS_DIR / run_id
    store_path = ROOT_DIR / "stores" / f"ui_{feed_path.stem}.rl"

    def _tick(step_name: str, msg: str) -> None:
        nonlocal step
        step = step_name
        if progress_cb:
            progress_cb(step_name, msg)

    try:
        _tick("ingest", f"Ingesting {feed_path.name} for {date_str}...")
        data = load_gtfs_zip(feed_path, date_str, cfg=cfg)
        ctx = build_context(
            data.feed_id,
            data.service_date,
            data.day_type,
            data.trips,
            data.stops,
            data.depots,
            cfg,
        )

        _tick("graph", f"Building compatibility graph ({len(data.trips)} trips) and persisting to Relate store...")
        arcs = build_arcs(ctx)
        db = open_store(store_path)
        try:
            persist_ingest(db, data, cfg=cfg)
            gr_counts = persist_graph(db, ctx, arcs, top_k_store=None)
        finally:
            db.close()

        _tick("flow", "Querying Relate graph, solving min-cost flow, repairing duty rules, computing bounds, and screening coverage...")
        run_dir.mkdir(parents=True, exist_ok=True)
        bundle = run_single_date(
            store_path=store_path,
            date_str=date_str,
            cfg=cfg,
            out_dir=run_dir,
            run_id=run_id,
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
            feed_path=feed_path,
            coverage_params=coverage_params,
        )

        _tick("scenarios", "Recording run metadata and finalizing artifacts...")
        meta = {
            "run_id": run_id,
            "feed_path": str(feed_path),
            "store_path": str(store_path),
            "service_date": date_str,
            "question": question,
            "depots": cfg.get("depots") or [{"id": d.id, "name": d.name, "lat": d.lat, "lon": d.lon} for d in data.depots],
            "cfg": cfg,
            "coverage_params": coverage_params,
        }
        (run_dir / "run_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

        return {"ok": True, "run_id": run_id, "bundle": bundle}

    except Exception as exc:
        tb = traceback.format_exc(limit=12)
        rule_ids = []
        txt = str(exc)
        for rid in ("R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8", "R9"):
            if rid in txt:
                rule_ids.append(rid)
        return {
            "ok": False,
            "step": step,
            "error": txt,
            "rule_ids": rule_ids,
            "log_tail": tb,
        }


def _load_context_for_run(bundle: dict[str, Any], cfg_override: dict[str, Any] | None = None):
    """Reconstruct NetworkContext for interactive rule relaxation / scenario re-solves."""
    meta = bundle.get("meta") or {}
    store_path = Path(meta.get("store_path") or (ROOT_DIR / "stores" / f"{bundle['metrics']['feed']}.rl"))
    service_date = bundle["metrics"]["service_date"]
    cfg = cfg_override or meta.get("cfg") or load_config(ROOT_DIR / "config.yaml")

    if store_path.exists():
        db = open_store(store_path)
        try:
            loaded = load_day_from_store(db, service_date)
        finally:
            db.close()
    else:
        feed_path = Path(meta.get("feed_path") or (FEEDS_DIR / f"{bundle['metrics']['feed']}.zip"))
        if not feed_path.exists():
            raise FileNotFoundError(f"Neither store {store_path} nor feed {feed_path} found.")
        data = load_gtfs_zip(feed_path, service_date, cfg=cfg)
        loaded = {
            "feed": {"id": data.feed_id},
            "day": {"date": data.service_date, "day_type": data.day_type},
            "stops": data.stops,
            "routes": data.routes,
            "depots": data.depots,
            "trips": data.trips,
        }
    ctx = build_context(
        loaded["feed"]["id"],
        loaded["day"]["date"],
        loaded["day"]["day_type"],
        loaded["trips"],
        loaded["stops"],
        loaded["depots"],
        cfg,
    )
    return loaded, ctx, cfg


def relax_rule_and_resolve(bundle: dict[str, Any], rule_id: str) -> dict[str, Any]:
    """Relax one locked rule over the run's model and return delta metrics."""
    from fleetkit.scenario import HUGE_VAL, PRICED_RULES

    rule_map = dict(PRICED_RULES)
    if rule_id not in rule_map:
        raise ValueError(f"Unsupported rule for relaxation: {rule_id}")

    loaded, ctx, cfg = _load_context_for_run(bundle)
    meta = bundle.get("meta") or {}
    st_path = Path(meta.get("store_path") or (ROOT_DIR / "stores" / f"{bundle['metrics']['feed']}.rl"))
    fs = prepare_flow(
        ctx,
        cfg,
        cross_check=False,
        store_path=st_path if st_path.exists() else None,
        allow_in_memory=not st_path.exists(),
    )
    base_plan = bundle["plan"]
    base_v = len(base_plan["chains"])
    veh_cost = float(cfg["cost"]["vehicle_year_usd"])

    relax_kwargs = rule_map[rule_id]
    P_rel = params_from_cfg(cfg, **relax_kwargs)
    policy = str(cfg["model"]["repair_policy"])
    charge_frac = float(cfg["electric"]["charge_start_fraction"])
    rep_fresh = repair_all(ctx, P_rel, fs.chains, policy=policy, charge_frac=charge_frac)
    idx_by_id = {t.id: i for i, t in enumerate(ctx.trips)}
    base_seqs = [[idx_by_id[tid] for tid in ch["trip_ids"]] for ch in base_plan["chains"]]
    rep_from_base = repair_all(ctx, P_rel, base_seqs, policy=policy, charge_frac=charge_frac)
    cand_tups = None
    best_segs = rep_from_base if len(rep_from_base.segments) <= len(rep_fresh.segments) else rep_fresh
    v_rel = min(len(best_segs.segments), base_v)
    if len(ctx.trips) <= 2500 and P_rel.charge_s == 0:
        from fleetkit.optimize import dp_split_chain, pass1_net_merge, try_build

        dp_tups = [t for ch in fs.chains for t in dp_split_chain(ctx, P_rel, ch, charge_frac)]
        m_dp = pass1_net_merge(ctx, P_rel, dp_tups)
        b_tups = [(s.ids, s.deadhead_km, s.drive_s, s.depot_idx) for s in rep_from_base.segments]
        m_bm = pass1_net_merge(ctx, P_rel, b_tups)
        best_tups = min((m_dp, m_bm), key=lambda x: (len(x), sum(t[1] for t in x)))
        if len(best_tups) < v_rel:
            v_rel = len(best_tups)
            cand_tups = [try_build(ctx, P_rel, t[0], charge_frac=charge_frac) for t in best_tups]
    rep = best_segs
    if cand_tups is not None:
        from fleetkit.repair import RepairResult

        rep = RepairResult(segments=cand_tups, splits=[], splits_created=0, merges_done=0)

    sc_plan = make_plan_dict(ctx, P_rel, rep, run_id=f"{bundle['run_id']}_relax_{rule_id}", scenario=f"relax_{rule_id}")
    diff = base_v - v_rel
    res = {
        "rule": rule_id,
        "base_vehicles": base_v,
        "relaxed_vehicles": v_rel,
        "delta_vehicles": -diff,
        "savings_usd_year": int(round(diff * veh_cost)),
        "deadhead_km": round(sum(c["deadhead_km"] for c in sc_plan["chains"]), 1),
    }

    rdir = Path(bundle["run_dir"])
    rel_file = rdir / "rule_relaxations.json"
    existing = _load_json_opt(rel_file) or {}
    existing[rule_id] = res
    rel_file.write_text(json.dumps(existing, indent=2), encoding="utf-8")
    return res


def run_interactive_scenario(
    bundle: dict[str, Any],
    *,
    cut_k: int,
    closed_depot: str,
    electric_range_km: float,
    electric_charge_min: int,
) -> dict[str, Any]:
    """Run cut_k, depot_closed (with per-chain growth), and electric scenario for the active run."""
    loaded, ctx, cfg = _load_context_for_run(bundle)
    meta = bundle.get("meta") or {}
    st_path = Path(meta.get("store_path") or (ROOT_DIR / "stores" / f"{bundle['metrics']['feed']}.rl"))
    cfg_sc = json.loads(json.dumps(cfg))
    cfg_sc["scenario"]["cut_k"] = int(cut_k)
    cfg_sc["scenario"]["closed_depot"] = str(closed_depot)
    cfg_sc["electric"]["range_km"] = float(electric_range_km)
    cfg_sc["electric"]["charge_min"] = int(electric_charge_min)

    fs = prepare_flow(
        ctx,
        cfg_sc,
        cross_check=False,
        store_path=st_path if st_path.exists() else None,
        allow_in_memory=not st_path.exists(),
    )
    base_plan = bundle["plan"]
    rid = bundle["run_id"]

    _, ck_res = scenario_cut_k(ctx, cfg_sc, base_plan, rid)
    el_plan, el_res = scenario_electric(ctx, fs.chains, cfg_sc, base_plan, rid)

    depot_ids = [d.id for d in ctx.depots]
    dc_plan = None
    dc_res: dict[str, Any] = {}
    chain_growth_map: list[dict[str, Any]] = []
    if len(depot_ids) >= 2:
        target_depot = closed_depot if closed_depot in depot_ids else depot_ids[0]
        dc_plan, dc_res = scenario_depot_closed(ctx, fs.chains, cfg_sc, base_plan, rid, closed=target_depot, prebuilt_arcs=fs.arcs)
        # Map first trip id -> base chain deadhead_km to detect which chains grew on depot close
        base_dh_by_trip: dict[str, float] = {}
        for ch in base_plan["chains"]:
            if ch["trip_ids"]:
                base_dh_by_trip[ch["trip_ids"][0]] = float(ch["deadhead_km"])
        stop_ll = {s.id: (s.lat, s.lon) for s in ctx.stops}
        for ch in dc_plan["chains"]:
            if not ch["trip_ids"]:
                continue
            first_tid = ch["trip_ids"][0]
            base_dh = base_dh_by_trip.get(first_tid, 0.0)
            new_dh = float(ch["deadhead_km"])
            delta_dh = round(new_dh - base_dh, 2)
            # Build polyline through trip start/end stops
            pts = []
            for it in ch["items"]:
                fs_id = it.get("from_stop")
                ts_id = it.get("to_stop")
                if fs_id in stop_ll:
                    pts.append([stop_ll[fs_id][1], stop_ll[fs_id][0]])
                if ts_id in stop_ll:
                    pts.append([stop_ll[ts_id][1], stop_ll[ts_id][0]])
            if len(pts) >= 2:
                chain_growth_map.append(
                    {
                        "chain_id": ch["id"],
                        "depot_id": ch.get("depot_id", ""),
                        "deadhead_km": new_dh,
                        "delta_deadhead_km": delta_dh,
                        "grew": delta_dh > 0.2,
                        "path": pts,
                    }
                )
    else:
        dc_res = {
            "closed_depot": "N/A (only 1 depot configured)",
            "vehicles": len(base_plan["chains"]),
            "extra_vehicles": 0,
            "deadhead_km": round(sum(c["deadhead_km"] for c in base_plan["chains"]), 1),
            "extra_deadhead_km": 0.0,
            "extra_cost_usd_per_year": 0,
            "legal": True,
        }

    out = {
        "cut_k": ck_res,
        "depot_closed": dc_res,
        "electric": el_res,
        "chain_growth_map": chain_growth_map,
        "depots": [{"id": d.id, "name": d.name, "lat": d.lat, "lon": d.lon} for d in ctx.depots],
    }
    rdir = Path(bundle["run_dir"])
    (rdir / "scenario_interactive.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out


def update_coverage_for_run(bundle: dict[str, Any], cov_params: dict[str, Any]) -> dict[str, Any]:
    """Recompute coverage & corridor suggestions on the active run and persist to coverage.json."""
    loaded, ctx, cfg = _load_context_for_run(bundle)
    meta = bundle.get("meta") or {}
    feed_path = meta.get("feed_path")
    if not feed_path:
        cand = FEEDS_DIR / f"{bundle['metrics']['feed']}.zip"
        if cand.exists():
            feed_path = str(cand)

    cov_res = compute_coverage(
        loaded["stops"],
        loaded["trips"],
        demand_spec=cov_params.get("demand_spec"),
        feed_path=feed_path,
        service_date=loaded["day"]["date"],
        walk_radius_m=float(cov_params.get("walk_radius_m", 400.0)),
        stop_spacing_m=float(cov_params.get("stop_spacing_m", 400.0)),
        budget_vehicles=int(cov_params.get("budget_vehicles", 5)),
        max_routes=int(cov_params.get("max_routes", 3)),
        headway_min=float(cov_params.get("headway_min", 15.0)),
        speed_kmh=float(cov_params.get("speed_kmh", 20.0)),
        cfg=cfg,
    )
    rdir = Path(bundle["run_dir"])
    (rdir / "coverage.json").write_text(json.dumps(cov_res, indent=2), encoding="utf-8")

    metrics = dict(bundle["metrics"])
    metrics["coverage"] = cov_res["coverage"]
    metrics["routes"] = cov_res["routes"]
    (rdir / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    st.cache_data.clear()
    return cov_res


def run_add_routes_guarded(bundle: dict[str, Any], cov_res: dict[str, Any]) -> dict[str, Any]:
    """Run guarded add-to-plan without overwriting the base plan."""
    loaded, _, cfg = _load_context_for_run(bundle)
    res = add_corridors_to_plan(
        loaded=loaded,
        base_plan=bundle["plan"],
        coverage_res=cov_res,
        cfg=cfg,
        out_dir=bundle["run_dir"],
        run_id=bundle["run_id"],
    )
    st.cache_data.clear()
    return res
