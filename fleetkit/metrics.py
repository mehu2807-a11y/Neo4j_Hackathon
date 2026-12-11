"""Metrics computation, plan hashing, and score_v1 objective (spec §12, §17)."""

from __future__ import annotations

import datetime as dt
import hashlib
import logging
import math
import subprocess
import sys
from typing import Any

from fleetkit.config import MODEL_VERSION, config_hash, locked_rule_diffs, locked_rules_hash

_LOGGER = logging.getLogger(__name__)


def plan_hash(plan: dict[str, Any]) -> str:
    """Deterministic SHA-256 over sorted chain trip lists (M16)."""
    seq_map = {t["id"]: int(t["seq"]) for t in plan["trips"]}
    rows = []
    for ch in plan["chains"]:
        first_seq = seq_map.get(ch["trip_ids"][0], 0) if ch["trip_ids"] else 0
        key = f"{ch.get('depot_id') or '-'}:{','.join(ch['trip_ids'])}"
        rows.append((first_seq, key))
    rows.sort(key=lambda r: (r[0], r[1]))
    payload = "\n".join(r[1] for r in rows)
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def current_git_state() -> tuple[str, bool]:
    """Return (short HEAD SHA, dirty flag) with logged fallback.

    dirty = uncommitted changes in files that decide results (fleetkit/, cypher/, config.yaml, data/);
    run outputs being written (results/, runs/, stores/) and docs do not count.
    """
    try:
        sha = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        porcelain = subprocess.check_output(
            ["git", "status", "--porcelain", "--", "fleetkit", "cypher", "config.yaml", "data", "pyproject.toml", "requirements.txt"],
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        return (sha or "no-git-head"), bool(porcelain)
    except Exception as exc:
        import warnings

        warnings.warn(f"git state lookup failed: {exc}", RuntimeWarning, stacklevel=2)
        return "no-git-head", True


def current_git_sha() -> str:
    sha, _ = current_git_state()
    return sha


def peak_memory_mb() -> float:
    """Return process peak/current RSS in MB across Windows and POSIX."""
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD),
                    ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            pmc = PROCESS_MEMORY_COUNTERS()
            pmc.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
            k32 = ctypes.windll.kernel32
            psapi = ctypes.windll.psapi
            k32.GetCurrentProcess.restype = wintypes.HANDLE
            psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESS_MEMORY_COUNTERS), wintypes.DWORD]
            psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
            handle = k32.GetCurrentProcess()
            if psapi.GetProcessMemoryInfo(handle, ctypes.byref(pmc), pmc.cb):
                return round(pmc.PeakWorkingSetSize / 1048576.0, 1)
        except Exception as exc:
            _LOGGER.warning("peak_memory_mb (win32) failed: %s", exc)
    else:
        try:
            import resource

            rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            return round((rss / 1024.0) if sys.platform.startswith("linux") else (rss / 1048576.0), 1)
        except Exception as exc:
            _LOGGER.warning("peak_memory_mb (posix) failed: %s", exc)
    return 0.0


def loss_breakdown(
    vehicles: int,
    lb: int,
    deadhead_km: float,
    in_service_km: float,
    spares_p95: int,
    solve_s: float,
    legal: bool,
) -> dict[str, float]:
    """Exact decomposition of §12.6 objective J (score_v1)."""
    fleet_term = 40.0 * (vehicles - lb) / max(lb, 1)
    dead_term = 10.0 * (deadhead_km / max(in_service_km, 1.0))
    rob_term = 8.0 * (spares_p95 / max(vehicles, 1))
    time_term = 2.0 * math.log10(1.0 + max(solve_s - 30.0, 0.0))
    gate_pen = 0.0 if legal else 200.0
    total_j = round(fleet_term + dead_term + rob_term + time_term + gate_pen, 3)
    return {
        "fleet_term": round(fleet_term, 3),
        "deadhead_term": round(dead_term, 3),
        "robustness_term": round(rob_term, 3),
        "time_term": round(time_term, 3),
        "gate_penalty": round(gate_pen, 3),
        "total_J": total_j,
    }


def score_v1(
    vehicles: int,
    lb: int,
    deadhead_km: float,
    in_service_km: float,
    spares_p95: int,
    solve_s: float,
    legal: bool,
) -> float:
    """Exact section 12.6 tuning objective J (score_v1)."""
    return loss_breakdown(vehicles, lb, deadhead_km, in_service_km, spares_p95, solve_s, legal)["total_J"]


def compute_band(
    legal: bool,
    gap_pct: float,
    deadhead_ratio_pct: float,
    solve_s: float,
    deterministic: bool,
    ilp_gap_pct: float,
) -> str:
    """Section 12.4 model grading bands."""
    if not legal:
        return "Fail"
    if gap_pct <= 5.0 and deadhead_ratio_pct <= 10.0 and solve_s <= 120.0 and deterministic and ilp_gap_pct <= 3.0:
        return "A"
    if gap_pct <= 8.0 and deadhead_ratio_pct <= 14.0 and solve_s <= 300.0:
        return "B"
    if gap_pct <= 15.0 and solve_s <= 600.0:
        return "C"
    return "Fail"


def build_metrics(
    *,
    run_id: str,
    feed_name: str,
    service_date: str,
    day_type: str,
    cfg: dict[str, Any],
    trips_total: int,
    trips_expanded: int,
    plan: dict[str, Any],
    chk: dict[str, Any],
    bound: dict[str, Any],
    robust: dict[str, Any],
    slice_res: dict[str, Any],
    prices: list[dict[str, Any]],
    dc_res: dict[str, Any],
    el_res: dict[str, Any],
    ck_res: dict[str, Any],
    graph_s: float,
    solve_s: float,
    deterministic: bool,
    flow_ssp_chains: int,
    flow_assign_chains: int | None,
    evidence: dict[str, Any],
    coverage_res: dict[str, Any] | None = None,
    routes_res: dict[str, Any] | None = None,
    baseline_res: dict[str, Any] | None = None,
    warnings_list: list[str] | None = None,
    graph_info: dict[str, Any] | None = None,
    total_pipeline_s: float | None = None,
) -> dict[str, Any]:
    """Assemble metrics.json matching spec §17 schema exactly plus supporting evidence."""
    chains = plan["chains"]
    V = len(chains)
    blocks = {t.get("block_id") for t in plan["trips"] if t.get("block_id")}
    has_baseline = len(blocks) > 0
    m2 = len(blocks) if has_baseline else None
    base_data = dict(baseline_res or {})
    if has_baseline and "blocks" not in base_data:
        base_data["blocks"] = m2
    op_vehicles = base_data.get("operator_vehicles")
    if has_baseline and op_vehicles is not None:
        m3 = int(op_vehicles) - V
    else:
        m3 = None

    in_km = sum(float(c["in_service_km"]) for c in chains)
    dh_km = sum(float(c["deadhead_km"]) for c in chains)
    dh_s = sum(int(c["deadhead_s"]) for c in chains)
    drives = [int(c["drive_s"]) for c in chains]
    mean_d = sum(drives) / max(1, len(drives))
    stdev_d = math.sqrt(sum((d - mean_d) ** 2 for d in drives) / max(1, len(drives)))
    ratio = dh_km / max(in_km, 1.0)

    lb = int(bound["lb"])
    gap_pct = round(((V - lb) / max(lb, 1)) * 100.0, 2)
    locked_diffs = locked_rule_diffs(cfg)
    p_hash = plan_hash(plan)

    legal = (
        bool(chk["ok"])
        and int(chk["uncovered_trips"]) == 0
        and int(chk["duplicated_trips"]) == 0
        and V >= lb
        and deterministic
        and len(locked_diffs) == 0
    )

    loss_dec = loss_breakdown(V, lb, dh_km, in_km, int(robust["spares_p95"]), solve_s, legal)
    J = loss_dec["total_J"]
    ilp_gap = float(slice_res["ilp_gap_pct"])
    band = compute_band(legal, gap_pct, ratio * 100.0, solve_s, deterministic, ilp_gap)
    price_map = {p["rule"]: int(p["cost_vehicles"]) for p in prices}

    cost_cfg = cfg.get("cost", {})
    veh_yr_usd = float(cost_cfg.get("vehicle_year_usd", 300000.0))
    drv_hr_usd = float(cost_cfg.get("driver_hour_usd", 35.0))
    fuel_km_usd = float(cost_cfg.get("fuel_km_usd", 0.45))
    total_km = in_km + dh_km
    total_drive_h = sum(drives) / 3600.0
    annual_vehicle_usd = round(V * veh_yr_usd, 0)
    annual_driver_usd = round(total_drive_h * drv_hr_usd * 365.0, 0)
    annual_fuel_usd = round(total_km * fuel_km_usd * 365.0, 0)
    annual_operating_usd = round(annual_vehicle_usd + annual_driver_usd + annual_fuel_usd, 0)
    ref_v = int(op_vehicles) if op_vehicles is not None else V
    baseline_annual_veh_usd = round(ref_v * veh_yr_usd, 0)
    annual_vehicle_savings_usd = round(baseline_annual_veh_usd - annual_vehicle_usd, 0) if op_vehicles is not None else 0.0

    sorted_d = sorted(drives)
    nd = len(sorted_d)
    median_d = sorted_d[nd // 2] if nd else 0
    q25_d = sorted_d[nd // 4] if nd else 0
    q75_d = sorted_d[(3 * nd) // 4] if nd else 0
    max_day_s = max(1, int(cfg.get("rules", {}).get("max_drive_day_s", 32400)))
    eval_matrix = {
        "deadhead_ratio_pct": round(ratio * 100.0, 2),
        "total_km_day": round(total_km, 1),
        "total_drive_hours_day": round(total_drive_h, 2),
        "mean_chain_drive_hours": round(mean_d / 3600.0, 2),
        "median_chain_drive_hours": round(median_d / 3600.0, 2),
        "drive_hours_iqr": round((q75_d - q25_d) / 3600.0, 2),
        "driving_cap_use_pct": round((mean_d / max_day_s) * 100.0, 1),
        "spread_utilisation_pct": (
            round(
                sum(int(c["end_s"]) - int(c["start_s"]) for c in plan["chains"])
                / max(1, len(plan["chains"]) * int(cfg.get("rules", {}).get("max_spread_s", 0) or 1))
                * 100.0,
                1,
            )
            if int(cfg.get("rules", {}).get("max_spread_s", 0) or 0) > 0
            else None
        ),
        "annual_vehicle_usd": annual_vehicle_usd,
        "annual_driver_usd": annual_driver_usd,
        "annual_fuel_usd": annual_fuel_usd,
        "annual_operating_usd": annual_operating_usd,
        "annual_vehicle_savings_usd": annual_vehicle_savings_usd,
        "co2_proxy_kg_day": round(total_km * 1.15, 1),
        "pareto": {
            "vehicles": V,
            "deadhead_km": round(dh_km, 1),
            "spares_p95": int(robust["spares_p95"]),
            "solve_s": round(solve_s, 2),
            "objective_J": J,
        },
    }

    sha_val, dirty_val = current_git_state()
    return {
        "schema_version": "1.0",
        "score_version": "score_v1",
        "run_id": run_id,
        "feed": feed_name,
        "service_date": service_date,
        "day_type": day_type,
        "created_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "config_hash": config_hash(cfg),
        "code_git_sha": sha_val,
        "dirty": dirty_val,
        "trips_total": trips_total,
        "trips_expanded": trips_expanded,
        "trips_covered": trips_expanded - int(chk["uncovered_trips"]),
        "chains": V,
        "vehicles_block_id": m2,
        "vehicles_lb": lb,
        "gap_pct": gap_pct,
        "vehicles_saved": m3,
        "in_service_km": round(in_km, 1),
        "deadhead_km": round(dh_km, 1),
        "deadhead_ratio": round(ratio, 4),
        "empty_minutes": round(dh_s / 60.0, 1),
        "rule_violations": len(chk["violations"]),
        "uncovered_trips": int(chk["uncovered_trips"]),
        "max_chain_drive_s": max(drives, default=0),
        "drive_balance_stdev": round(stdev_d / max(mean_d, 1.0), 4),
        "spares_p95": int(robust["spares_p95"]),
        "broken_chain_pct": float(robust["broken_chain_pct"]),
        "graph_s": round(graph_s, 2),
        "solve_s": round(solve_s, 2),
        "optimization_s": round(max(0.0, solve_s - graph_s), 2),
        "total_pipeline_s": round(float(total_pipeline_s), 2) if total_pipeline_s is not None else round(solve_s + graph_s, 2),
        "graph": graph_info or {
            "source": "unknown",
            "arcs_solver": int((evidence.get("arcs") or {}).get("arcs_kept", 0)),
            "arcs_store": int((evidence.get("arcs") or {}).get("arcs_kept", 0)),
            "pruning": "unknown",
            "nodes_queried": 0,
            "rels_queried": 0,
            "query_s": round(graph_s, 4),
        },
        "memory_mb": peak_memory_mb(),
        "ilp_slice_trips": int(slice_res["trips"]),
        "ilp_vehicles": int(slice_res["ilp_vehicles"]),
        "ilp_bound": int(slice_res["ilp_bound"]),
        "ilp_gap_pct": ilp_gap,
        "plan_hash": p_hash,
        "legal": legal,
        "objective_J": J,
        "diagnostic_note": "score_v1 and Band A/B/C are internal tuning diagnostics, not external agency validation",
        "loss_breakdown": loss_dec,
        "evaluation_matrix": eval_matrix,
        "baseline": base_data,
        "scenarios": {
            "rule_price": price_map,
            "depot_closed": {"vehicles": dc_res["vehicles"], "deadhead_km": dc_res["deadhead_km"]},
            "electric": {"vehicles": el_res["vehicles"], "infeasible_chains": el_res["infeasible_chains"]},
            "cut_k": {"k": ck_res["k"], "dropped_trips": ck_res["dropped_trips"]},
        },
        "coverage": coverage_res
        or {
            "demand_total": 0.0,
            "demand_covered": 0.0,
            "covered_share": 0.0,
            "walk_radius_m": 400,
            "demand_source": "proxy",
        },
        "routes": routes_res
        or {
            "candidates": 0,
            "chosen": 0,
            "vehicles_added": 0,
            "coverage_share_after": 0.0,
            "gain_per_vehicle": 0.0,
            "selection": {
                "method": "exact_cpsat",
                "solver_status": "OPTIMAL",
                "optimal_within_candidate_set": True,
                "objective": 0.0,
            },
        },
        "warnings": list(warnings_list or []),
        "notes": "operator vehicles estimated by chaining published block_id run groups under active rules" if has_baseline else "no operator baseline",
        "band": band,
        "vehicles_lb_concurrency": int(bound["lb_concurrency"]),
        "vehicles_lb_hours": int(bound["lb_hours"]),
        "vehicles_lb_cover": int(bound["lb_cover"]),
        "gap_pct_concurrency_only": float(bound["gap_pct_concurrency_only"]),
        "deterministic": deterministic,
        "determinism_basis": "work counters + CP-SAT deterministic time (no wall-clock exits); re-solve plan_hash match",
        "model_version": MODEL_VERSION,
        "locked_rules_hash": locked_rules_hash(cfg),
        "vehicles_lb_spread": int(bound.get("lb_spread", 0)),
        "duplicated_trips": int(chk["duplicated_trips"]),
        "violating_chains": int(chk["violating_chains"]),
        "locked_rule_changes": locked_diffs,
        "flow_chains_ssp": flow_ssp_chains,
        "flow_chains_assignment": flow_assign_chains,
        "two_solvers_agree": (flow_assign_chains == flow_ssp_chains) if flow_assign_chains is not None else None,
        "scenario_detail": {
            "rule_price": prices,
            "depot_closed": dc_res,
            "electric": el_res,
            "cut_k": ck_res,
        },
        "evidence": evidence,
    }
