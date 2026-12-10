"""Hyperparameter tuning and loss/evaluation-matrix benchmarking across Train (Madison) and Validation (Kingston).

Strictly tunes ONLY §16.2 `model.*` parameters; leaves `rules.*`, `sim.seed`, and `score_v1` weights locked.
"""

from __future__ import annotations

import argparse
import copy
import json
import time
from pathlib import Path
from typing import Any

from fleetkit.bound import lower_bound
from fleetkit.check import check_plan
from fleetkit.config import load_config, locked_rule_diffs
from fleetkit.flow import max_bipartite_matching, prepare_flow
from fleetkit.ingest import load_gtfs_zip
from fleetkit.metrics import compute_band, loss_breakdown
from fleetkit.model import build_arcs, build_context
from fleetkit.optimize import optimize_chains
from fleetkit.repair import make_plan_dict, params_from_cfg
from fleetkit.robust import simulate

TRAIN_CASES = [
    ("data/feeds/madison.zip", "2026-12-10"),
    ("data/feeds/madison.zip", "2026-12-12"),
    ("data/feeds/madison.zip", "2026-12-13"),
]

VAL_CASES = [
    ("data/feeds/kingston.zip", "2026-12-10"),
]

CANDIDATES: list[dict[str, Any]] = [
    {
        "name": "current_tuned",
        "model": {
            "alpha": 0.80,
            "km_to_s": 80,
            "same_route_bonus": 0.08,
            "same_stop_bonus": 0.05,
            "break_bonus_s": 500,
            "cross_peak_bonus_s": 220,
            "same_stop_flow_bonus_s": 140,
            "depot_saving_weight": 0.45,
            "slack_reg_weight": 0.10,
            "slack_target_s": 360,
            "cluster_lns_rounds": 3,
            "polish_work_budget": 1000000,
            "optimize_time_budget_s": 16.0,
        },
    },
    {
        "name": "robust_slack_plus",
        "model": {
            "alpha": 0.80,
            "km_to_s": 80,
            "same_route_bonus": 0.08,
            "same_stop_bonus": 0.07,
            "break_bonus_s": 520,
            "cross_peak_bonus_s": 280,
            "same_stop_flow_bonus_s": 180,
            "depot_saving_weight": 0.45,
            "slack_reg_weight": 0.18,
            "slack_target_s": 480,
            "cluster_lns_rounds": 3,
            "polish_work_budget": 1050000,
            "optimize_time_budget_s": 16.0,
        },
    },
    {
        "name": "cross_peak_focus",
        "model": {
            "alpha": 0.75,
            "km_to_s": 85,
            "same_route_bonus": 0.10,
            "same_stop_bonus": 0.06,
            "break_bonus_s": 620,
            "cross_peak_bonus_s": 420,
            "same_stop_flow_bonus_s": 160,
            "depot_saving_weight": 0.48,
            "slack_reg_weight": 0.12,
            "slack_target_s": 360,
            "cluster_lns_rounds": 3,
            "polish_work_budget": 1000000,
            "optimize_time_budget_s": 16.0,
        },
    },
    {
        "name": "low_deadhead_tight",
        "model": {
            "alpha": 0.72,
            "km_to_s": 95,
            "same_route_bonus": 0.12,
            "same_stop_bonus": 0.08,
            "break_bonus_s": 480,
            "cross_peak_bonus_s": 240,
            "same_stop_flow_bonus_s": 240,
            "depot_saving_weight": 0.52,
            "slack_reg_weight": 0.10,
            "slack_target_s": 300,
            "cluster_lns_rounds": 3,
            "polish_work_budget": 1200000,
            "optimize_time_budget_s": 16.5,
        },
    },
    {
        "name": "fast_balanced_14s",
        "model": {
            "alpha": 0.80,
            "km_to_s": 80,
            "same_route_bonus": 0.08,
            "same_stop_bonus": 0.05,
            "break_bonus_s": 500,
            "cross_peak_bonus_s": 260,
            "same_stop_flow_bonus_s": 160,
            "depot_saving_weight": 0.45,
            "slack_reg_weight": 0.14,
            "slack_target_s": 420,
            "cluster_lns_rounds": 2,
            "polish_work_budget": 850000,
            "optimize_time_budget_s": 14.0,
        },
    },
    {
        "name": "deep_lns_18s",
        "model": {
            "alpha": 0.78,
            "km_to_s": 82,
            "same_route_bonus": 0.09,
            "same_stop_bonus": 0.06,
            "break_bonus_s": 540,
            "cross_peak_bonus_s": 300,
            "same_stop_flow_bonus_s": 180,
            "depot_saving_weight": 0.46,
            "slack_reg_weight": 0.14,
            "slack_target_s": 420,
            "cluster_lns_rounds": 4,
            "polish_work_budget": 1150000,
            "optimize_time_budget_s": 17.5,
        },
    },
]


def _prepare_loaded(base_cfg: dict[str, Any], cases: list[tuple[str, str]]) -> dict[tuple[str, str], Any]:
    out: dict[tuple[str, str], Any] = {}
    for zp_str, d in cases:
        out[(zp_str, d)] = load_gtfs_zip(Path(zp_str), d, cfg=base_cfg)
    return out


def _eval_case(
    cfg: dict[str, Any],
    data: Any,
    screen_budget_s: float | None = None,
) -> dict[str, Any]:
    ctx = build_context(
        data.feed_id,
        data.service_date,
        data.day_type,
        data.trips,
        data.stops,
        data.depots,
        cfg,
    )
    fs = prepare_flow(ctx, cfg, cross_check=False)
    t_opt = time.perf_counter()
    P = params_from_cfg(cfg)
    rep = optimize_chains(ctx, P, fs.chains, cfg, budget_s=screen_budget_s)
    solve_s = fs.solve_seconds + (time.perf_counter() - t_opt)

    rid = f"tune-{data.feed_id}-{data.service_date}"
    plan = make_plan_dict(ctx, P, rep, run_id=rid, scenario="fleet_min")
    chk = check_plan(plan)

    arcs_uncapped = build_arcs(ctx, max_wait_s=10**9)
    lb_cover = arcs_uncapped.n - max_bipartite_matching(arcs_uncapped)
    bound = lower_bound(plan, lb_cover=lb_cover)
    rob = simulate(plan, cfg)

    chains = plan["chains"]
    v = len(chains)
    lb = int(bound["lb"])
    in_km = sum(float(c["in_service_km"]) for c in chains)
    dh_km = sum(float(c["deadhead_km"]) for c in chains)
    sp95 = int(rob["spares_p95"])
    broken_pct = float(rob.get("broken_chain_pct", 0.0))
    drives = sorted(int(c["drive_s"]) for c in chains)
    mean_d = sum(drives) / max(1, len(drives))
    q25 = drives[len(drives) // 4] if drives else 0
    q75 = drives[(3 * len(drives)) // 4] if drives else 0
    max_day_s = max(1, int(cfg["rules"]["max_drive_day_s"]))
    total_km = in_km + dh_km
    cost_cfg = cfg["cost"]
    annual_op = round(
        v * float(cost_cfg["vehicle_year_usd"])
        + (sum(drives) / 3600.0) * float(cost_cfg["driver_hour_usd"]) * 365.0
        + total_km * float(cost_cfg["fuel_km_usd"]) * 365.0,
        0,
    )

    legal = bool(chk["ok"]) and int(chk["uncovered_trips"]) == 0 and int(chk["duplicated_trips"]) == 0 and v >= lb and len(locked_rule_diffs(cfg)) == 0
    loss = loss_breakdown(v, lb, dh_km, in_km, sp95, solve_s, legal)
    gap_pct = round(((v - lb) / max(lb, 1)) * 100.0, 2)
    dh_pct = round((dh_km / max(in_km, 1.0)) * 100.0, 2)
    band = compute_band(legal, gap_pct, dh_pct, solve_s, True, 0.0)
    return {
        "case": f"{data.feed_id}-{data.service_date}",
        "vehicles": v,
        "lb": lb,
        "gap_pct": gap_pct,
        "deadhead_km": round(dh_km, 1),
        "deadhead_pct": dh_pct,
        "spares_p95": sp95,
        "broken_chain_pct": broken_pct,
        "capacity_utilisation_pct": round((mean_d / max_day_s) * 100.0, 1),
        "drive_hours_iqr": round((q75 - q25) / 3600.0, 2),
        "annual_operating_usd": annual_op,
        "co2_proxy_kg_day": round(total_km * 1.15, 1),
        "solve_s": round(solve_s, 2),
        "band": band,
        "legal": legal,
        "objective_J": loss["total_J"],
        "loss_breakdown": loss,
    }


def _mark_pareto(rows: list[dict[str, Any]]) -> None:
    """Flag candidates that are non-dominated on (weighted_J, mean_dh_pct, mean_spares_p95, mean_solve_s)."""
    for i, a in enumerate(rows):
        dom = False
        for j, b in enumerate(rows):
            if i == j or not b.get("all_legal", False):
                continue
            no_worse = (
                b["weighted_J"] <= a["weighted_J"] + 1e-6
                and b["mean_dh_pct"] <= a["mean_dh_pct"] + 1e-6
                and b["mean_spares_p95"] <= a["mean_spares_p95"] + 1e-6
                and b["mean_solve_s"] <= a["mean_solve_s"] + 1e-6
            )
            strictly_better = (
                b["weighted_J"] < a["weighted_J"] - 1e-6
                or b["mean_dh_pct"] < a["mean_dh_pct"] - 1e-6
                or b["mean_spares_p95"] < a["mean_spares_p95"] - 1e-6
                or b["mean_solve_s"] < a["mean_solve_s"] - 1e-6
            )
            if no_worse and strictly_better:
                dom = True
                break
        a["pareto_optimal"] = bool(a.get("all_legal", False) and not dom)


def _format_matrix_md(summary: dict[str, Any]) -> str:
    w = summary["winner"]
    lines = [
        "# FleetKit Hyperparameter Tuning & Evaluation Matrix",
        "",
        f"- **Selected Winner:** `{w['name']}` (`weighted_J = {w['weighted_J']}`, `train_J = {w['train_mean_J']}`, `val_J = {w['val_mean_J']}`)",
        "",
        "## Stage 2: Full Train + Validation Evaluation Matrix",
        "",
        "| Candidate | Train J | Val J | Weighted J | Gap (%) | Deadhead (%) | Spares p95 | Broken (%) | Util (%) | Solve (s) | Annual Cost (USD) | CO2 (kg/d) | Pareto |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |",
    ]
    for r in summary["finalists"]:
        lines.append(
            f"| `{r['name']}` | {r['train_mean_J']:.3f} | {r['val_mean_J']:.3f} | **{r['weighted_J']:.3f}** | "
            f"{r['mean_gap_pct']:.2f}% | {r['mean_dh_pct']:.2f}% | {r['mean_spares_p95']:.2f} | "
            f"{r['mean_broken_pct']:.2f}% | {r['mean_util_pct']:.1f}% | {r['mean_solve_s']:.2f}s | "
            f"${int(r['mean_annual_usd']):,} | {r['mean_co2_kg_day']:.1f} | {'YES' if r.get('pareto_optimal') else 'no'} |"
        )
    lines.extend(["", "## Stage 1: Train Screening Summary (Madison Wk/Sat/Sun)", ""])
    lines.append("| Candidate | Train J | Total Vehicles | Mean Gap (%) | Mean Deadhead (%) | Mean Spares p95 | Mean Solve (s) | Legal |")
    lines.append("| --- | ---: | ---: | ---: | ---: | ---: | ---: | :---: |")
    for s in summary["screening"]:
        lines.append(
            f"| `{s['name']}` | {s['train_mean_J']:.3f} | {s['train_total_vehicles']} | "
            f"{s['train_mean_gap_pct']:.2f}% | {s['train_mean_dh_pct']:.2f}% | "
            f"{s['train_mean_spares_p95']:.2f} | {s['train_mean_solve_s']:.2f}s | {s['train_all_legal']} |"
        )
    return "\n".join(lines) + "\n"


def run_tuning(base_cfg_path: Path, out_dir: Path, screen_budget_s: float = 13.0) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    base_cfg = load_config(base_cfg_path)
    all_cases = TRAIN_CASES + VAL_CASES
    loaded = _prepare_loaded(base_cfg, all_cases)

    print("=== Stage 1: Multi-Feature Hyperparameter Screening on Train (Madison Wk/Sat/Sun) ===")
    screen_results: list[dict[str, Any]] = []
    for cand in CANDIDATES:
        cfg = copy.deepcopy(base_cfg)
        cfg["model"].update(cand["model"])
        rows = [_eval_case(cfg, loaded[(zp, d)], screen_budget_s=screen_budget_s) for zp, d in TRAIN_CASES]
        mean_j = round(sum(r["objective_J"] for r in rows) / len(rows), 3)
        mean_gap = round(sum(r["gap_pct"] for r in rows) / len(rows), 2)
        mean_dh = round(sum(r["deadhead_pct"] for r in rows) / len(rows), 2)
        mean_sp = round(sum(r["spares_p95"] for r in rows) / len(rows), 2)
        mean_t = round(sum(r["solve_s"] for r in rows) / len(rows), 2)
        tot_v = sum(r["vehicles"] for r in rows)
        all_ok = all(r["legal"] for r in rows)
        screen_results.append(
            {
                "name": cand["name"],
                "model": cand["model"],
                "train_mean_J": mean_j,
                "train_total_vehicles": tot_v,
                "train_mean_gap_pct": mean_gap,
                "train_mean_dh_pct": mean_dh,
                "train_mean_spares_p95": mean_sp,
                "train_mean_solve_s": mean_t,
                "train_all_legal": all_ok,
                "train_rows": rows,
            }
        )
        print(
            f"  [{cand['name']:<20}] mean_J={mean_j:.3f} | sum_V={tot_v} | gap={mean_gap:.2f}% | dh={mean_dh:.2f}% | sp95={mean_sp:.2f} | t={mean_t:.2f}s | legal={all_ok}",
            flush=True,
        )

    screen_results.sort(key=lambda r: (0 if r["train_all_legal"] else 1, r["train_mean_J"], r["train_total_vehicles"]))
    top2 = screen_results[:2]
    finalist_specs = [{"name": t["name"], "model": t["model"]} for t in top2]
    if all(f["name"] != "current_tuned" for f in finalist_specs):
        finalist_specs.append({"name": "current_tuned", "model": CANDIDATES[0]["model"]})

    print("\n=== Stage 2: Full Evaluation Matrix (Train + Validation) on Finalists ===")
    final_results: list[dict[str, Any]] = []
    for spec in finalist_specs:
        cfg = copy.deepcopy(base_cfg)
        cfg["model"].update(spec["model"])
        tr_rows = [_eval_case(cfg, loaded[(zp, d)], screen_budget_s=None) for zp, d in TRAIN_CASES]
        va_rows = [_eval_case(cfg, loaded[(zp, d)], screen_budget_s=None) for zp, d in VAL_CASES]
        all_rows = tr_rows + va_rows
        tr_j = round(sum(r["objective_J"] for r in tr_rows) / len(tr_rows), 3)
        va_j = round(sum(r["objective_J"] for r in va_rows) / len(va_rows), 3)
        overall_j = round(0.65 * tr_j + 0.35 * va_j, 3)
        ok = all(r["legal"] for r in all_rows)
        final_results.append(
            {
                "name": spec["name"],
                "model": spec["model"],
                "train_mean_J": tr_j,
                "val_mean_J": va_j,
                "weighted_J": overall_j,
                "mean_gap_pct": round(sum(r["gap_pct"] for r in all_rows) / len(all_rows), 2),
                "mean_dh_pct": round(sum(r["deadhead_pct"] for r in all_rows) / len(all_rows), 2),
                "mean_spares_p95": round(sum(r["spares_p95"] for r in all_rows) / len(all_rows), 2),
                "mean_broken_pct": round(sum(r["broken_chain_pct"] for r in all_rows) / len(all_rows), 2),
                "mean_util_pct": round(sum(r["capacity_utilisation_pct"] for r in all_rows) / len(all_rows), 1),
                "mean_solve_s": round(sum(r["solve_s"] for r in all_rows) / len(all_rows), 2),
                "mean_annual_usd": round(sum(r["annual_operating_usd"] for r in all_rows) / len(all_rows), 0),
                "mean_co2_kg_day": round(sum(r["co2_proxy_kg_day"] for r in all_rows) / len(all_rows), 1),
                "all_legal": ok,
                "train_rows": tr_rows,
                "val_rows": va_rows,
            }
        )
        print(
            f"  [{spec['name']:<20}] train_J={tr_j:.3f} | val_J={va_j:.3f} | weighted_J={overall_j:.3f} | solve={final_results[-1]['mean_solve_s']:.2f}s | legal={ok}",
            flush=True,
        )

    _mark_pareto(final_results)
    final_results.sort(key=lambda r: (0 if r["all_legal"] else 1, r["weighted_J"], r["mean_solve_s"]))
    winner = final_results[0]
    summary = {
        "winner": winner,
        "screening": screen_results,
        "finalists": final_results,
    }
    (out_dir / "tuning_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    (out_dir / "evaluation_matrix.md").write_text(_format_matrix_md(summary), encoding="utf-8")
    print(f"\nWinner: {winner['name']} (weighted_J={winner['weighted_J']}, train_J={winner['train_mean_J']}, val_J={winner['val_mean_J']})")
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Tune FleetKit §16.2 model hyperparameters on Train + Validation")
    parser.add_argument("--config", default="config.yaml", help="Base config YAML path")
    parser.add_argument("--out", default="results/tuning", help="Output directory")
    parser.add_argument("--screen-budget", type=float, default=12.0, help="Screening budget seconds per case")
    args = parser.parse_args(argv)
    run_tuning(Path(args.config), Path(args.out), screen_budget_s=args.screen_budget)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
