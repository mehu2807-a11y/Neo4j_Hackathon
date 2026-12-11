"""Fill (or check) the marked number blocks in README.md, DEVPOST_SUBMISSION.md and docs/REVIEW.md
from results/*/metrics.json. Every number in those blocks comes from a metrics file; `make verify`
runs this with --check and fails if any block is stale.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
RUN_NAMES = ("madison-2026-12-10", "madison-2026-12-12", "madison-2026-12-13", "kingston-2026-12-10")


def _marker(name: str) -> tuple[str, str]:
    return f"<!-- BEGIN_SYNC:{name} -->", f"<!-- END_SYNC:{name} -->"


def _load_metrics(run_name: str) -> dict[str, Any]:
    p = ROOT / "results" / run_name / "metrics.json"
    if not p.exists():
        raise FileNotFoundError(f"Missing metrics artifact: {p}")
    return json.loads(p.read_text(encoding="utf-8"))


def _pct(x: Any) -> str:
    return "n/a" if x is None else f"{float(x) * 100.0:.1f}%"


def _usd(m: dict[str, Any], vehicles: int) -> str:
    import yaml

    cost = (yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8")) or {}).get("cost", {}).get("vehicle_year_usd", 300000)
    return f"${int(vehicles) * int(cost):,}/yr (illustrative: {int(cost):,} USD per vehicle-year, editable in the app)"


def _prices(m: dict[str, Any]) -> list[dict[str, Any]]:
    return list((m.get("scenario_detail") or {}).get("rule_price") or [])


def _price_of(m: dict[str, Any], rule: str) -> int | None:
    for p in _prices(m):
        if p.get("rule") == rule:
            return int(p.get("cost_vehicles", 0))
    return None


def block_benchmarks(runs: list[dict[str, Any]]) -> str:
    lines = [
        "| Run | Trips | FleetKit vehicles | Lower bound | Gap to bound | Band (internal) | Published `block_id` groups | Operator groups chained under R1-R12 | Saved vs chained groups | Deadhead share | `CAN_FOLLOW` read by solver from Relate / all legal links | Legal (independent checker) |",
        "| --- | ---: | ---: | ---: | ---: | :---: | ---: | ---: | ---: | ---: | ---: | :---: |",
    ]
    for m in runs:
        base = m.get("baseline") or {}
        gr = m.get("graph") or {}
        lines.append(
            f"| `{m['run_id']}` | {int(m['trips_expanded']):,} | **{int(m['chains'])}** | {int(m['vehicles_lb'])} | "
            f"{float(m['gap_pct']):.2f}% | {m.get('band')} | {base.get('blocks', 'n/a')} | {base.get('operator_vehicles', 'n/a')} | "
            f"{m.get('vehicles_saved', 'n/a')} | {float(m.get('deadhead_ratio', 0.0)) * 100.0:.2f}% | "
            f"{int(gr.get('arcs_used', gr.get('arcs_store', 0))):,} / {int(gr.get('arcs_full_legal', gr.get('arcs_solver', 0))):,} (`{gr.get('pruning', 'n/a')}`) | "
            f"{'yes' if m.get('legal') else 'NO'} |"
        )
    return "\n".join(lines)


def block_rules(wk: dict[str, Any], king: dict[str, Any]) -> str:
    lines = [
        "| Rule relaxed (one at a time, Madison weekday) | Vehicles without the rule | Vehicles the rule costs | Illustrative cost |",
        "| --- | ---: | ---: | --- |",
    ]
    for p in sorted(_prices(wk), key=lambda r: (-int(r.get("cost_vehicles", 0)), str(r.get("rule")))):
        lines.append(
            f"| {p['rule']} | {p.get('vehicles_without_rule')} | **{int(p.get('cost_vehicles', 0))}** | {_usd(wk, int(p.get('cost_vehicles', 0)))} |"
        )
    kp = ", ".join(f"{p['rule']}={int(p.get('cost_vehicles', 0))}" for p in _prices(king))
    lines.append("")
    lines.append(f"Kingston weekday, same method: {kp} vehicles.")
    return "\n".join(lines)


def block_exact(wk: dict[str, Any]) -> str:
    rows = wk.get("ilp_slices") or []
    lines = [
        "| Slice (Madison weekday) | Trips | Share of day | Hinted with plan | CP-SAT status | Heuristic | Proven bound (CP-SAT, or the valid cut if UNKNOWN) | Gap to bound | Seconds |",
        "| --- | ---: | ---: | :---: | --- | ---: | ---: | ---: | ---: |",
    ]
    for r in rows:
        lines.append(
            f"| `{r['slice']}` | {r['trips']} | {r['share_of_day_pct']}% | {'yes' if r['hinted_with_plan'] else 'no'} | "
            f"{r['status']} | {r['heuristic_vehicles']} | {r['cpsat_bound']} | {r['gap_to_bound_pct']}% | {r['seconds']} |"
        )
    lines.append("")
    lines.append(f"{wk.get('exactness_statement', '')} No slice proves the whole plan, and FleetKit never calls the plan optimal.")
    return "\n".join(lines)


def block_findings(wk: dict[str, Any], sat: dict[str, Any], king: dict[str, Any]) -> str:
    base_wk = wk.get("baseline") or {}
    sd = wk.get("scenario_detail") or {}
    prices = sorted(_prices(wk), key=lambda r: (-int(r.get("cost_vehicles", 0)), str(r.get("rule"))))
    top = prices[0] if prices else {"rule": "n/a", "cost_vehicles": 0}
    dc = sd.get("depot_closed") or {}
    ck = sd.get("cut_k") or {}
    cov = wk.get("coverage") or {}
    rts = wk.get("routes") or {}
    gr = wk.get("graph") or {}
    em = wk.get("evaluation_matrix") or {}
    r10, r11 = _price_of(wk, "R10"), _price_of(wk, "R11")
    lines = [
        f"- **Which rule binds hardest (Madison weekday):** `{top['rule']}` costs **{int(top['cost_vehicles'])} vehicles** "
        f"({_usd(wk, int(top['cost_vehicles']))}). The duty-spread rule R10 alone costs {r10} and recovery R11 costs at least {r11} "
        f"(R11 is priced on the stored R6+R11 arcs, so its price is a floor). Duties use {em.get('spread_utilisation_pct')}% of the "
        f"13 h spread and {em.get('driving_cap_use_pct')}% of the 9 h driving cap on average.",
        f"- **Baseline audit:** the feed publishes {base_wk.get('blocks')} `block_id` run groups (at most {base_wk.get('max_concurrent_blocks')} "
        f"running at once). Those groups are not vehicles. Chaining them with the same rules and repair path FleetKit uses needs "
        f"**{base_wk.get('operator_vehicles')}** vehicles; FleetKit needs **{wk['chains']}** ({wk.get('vehicles_saved')} fewer). "
        f"Saturday: {sat.get('baseline', {}).get('operator_vehicles')} vs {sat['chains']}.",
        f"- **Depot closure:** closing `{dc.get('closed_depot')}` needs {dc.get('vehicles')} vehicles (+{dc.get('extra_vehicles')}), "
        f"+{dc.get('extra_deadhead_km')} km deadhead per day, legal={dc.get('legal')}.",
        f"- **Fleet cut:** removing {ck.get('k')} vehicles drops {ck.get('dropped_trips')} trips after rider-weighted rescue of "
        f"{ck.get('rescued_trips')} ({ck.get('rider_weight_share_pct')}% of proxy rider weight).",
        f"- **Coverage (population, not proxy):** {_pct(cov.get('covered_share_population'))} of service-area residents "
        f"(2020 Census blocks) live within {cov.get('walk_radius_m')} m of a stop served that day; the stop-density proxy would say "
        f"{_pct(cov.get('stop_access_share'))}. The best corridor set ({rts.get('chosen')} corridor, +{rts.get('vehicles_added')} vehicles, "
        f"exact CP-SAT over {rts.get('candidates')} candidates) lifts it to {_pct(rts.get('coverage_share_after'))}, "
        f"{rts.get('gain_per_vehicle')} residents per added vehicle.",
        f"- **Graph is the candidate source:** the solver read {int(gr.get('arcs_used', gr.get('arcs_store', 0))):,} `CAN_FOLLOW` edges from Relate "
        f"(store holds {int(gr.get('arcs_store', 0)):,}, pruning `{gr.get('pruning')}`), {int(gr.get('depot_access_edges', 0)):,} "
        f"`DEPOT_ACCESS` edges, query time {gr.get('query_s')} s.",
    ]
    return "\n".join(lines)


def block_devpost(wk: dict[str, Any], king: dict[str, Any]) -> str:
    base_wk = wk.get("baseline") or {}
    base_kg = king.get("baseline") or {}
    cov = wk.get("coverage") or {}
    rts = wk.get("routes") or {}
    return "\n".join(
        [
            f"- **Madison Metro weekday:** {wk['trips_expanded']:,} trips, **{wk['chains']} legal vehicles** under R1-R12, "
            f"lower bound {wk['vehicles_lb']} (gap {wk['gap_pct']}%). Chaining the operator's {base_wk.get('blocks')} published run groups "
            f"under the same rules needs {base_wk.get('operator_vehicles')}.",
            f"- **Kingston Transit weekday (validation feed, not tuned on):** {king['trips_expanded']:,} trips, **{king['chains']} vehicles**, "
            f"lower bound {king['vehicles_lb']} (gap {king['gap_pct']}%), chained operator groups {base_kg.get('operator_vehicles')}.",
            f"- **Coverage:** {_pct(cov.get('covered_share_population'))} of Madison service-area residents within "
            f"{cov.get('walk_radius_m')} m of service (2020 Census); {_pct(rts.get('coverage_share_after'))} with the best corridor.",
        ]
    )


def block_review(wk: dict[str, Any], runs: list[dict[str, Any]]) -> str:
    gr = wk.get("graph") or {}
    cov = wk.get("coverage") or {}
    base = wk.get("baseline") or {}
    fleets = ", ".join(f"{m['run_id']}={m['chains']} (LB {m['vehicles_lb']}, gap {m['gap_pct']}%, band {m.get('band')})" for m in runs)
    rows = wk.get("ilp_slices") or []
    return "\n".join(
        [
            f"- Fleets now: {fleets}.",
            f"- Baseline: {base.get('blocks')} published groups -> {base.get('operator_vehicles')} chained operator vehicles; saved {wk.get('vehicles_saved')}.",
            f"- Graph: arcs_store={gr.get('arcs_store')}, arcs_solver={gr.get('arcs_solver')}, pruning={gr.get('pruning')}, source={gr.get('source')}.",
            f"- Coverage: demand_source={cov.get('demand_source')}, covered_share_population={cov.get('covered_share_population')}, stop_access_share={cov.get('stop_access_share')}.",
            f"- Exact slices: {len(rows)} ({', '.join(r['slice'] + ' gap ' + str(r['gap_to_bound_pct']) + '%' for r in rows)}).",
            f"- Determinism: deterministic={wk.get('deterministic')}, basis: {wk.get('determinism_basis')}; model_version={wk.get('model_version')}.",
            f"- Warnings recorded in metrics: {sum(len(m.get('warnings') or []) for m in runs)}.",
        ]
    )


def _replace(text: str, name: str, body: str) -> str:
    s, e = _marker(name)
    i, j = text.find(s), text.find(e)
    if i == -1 or j == -1 or j < i:
        raise ValueError(f"missing markers for {name}")
    return text[: i + len(s)] + "\n" + body + "\n" + text[j:]


def sync_docs(check_only: bool = False) -> int:
    runs = [_load_metrics(r) for r in RUN_NAMES]
    wk, sat, _, king = runs
    blocks = {
        "BENCHMARKS": block_benchmarks(runs),
        "RULES": block_rules(wk, king),
        "EXACT": block_exact(wk),
        "FINDINGS": block_findings(wk, sat, king),
        "DEVPOST_METRICS": block_devpost(wk, king),
        "REVIEW_NOW": block_review(wk, runs),
    }
    targets = [ROOT / "README.md", ROOT / "DEVPOST_SUBMISSION.md", ROOT / "docs" / "REVIEW.md"]
    stale: list[str] = []
    for path in targets:
        if not path.exists():
            continue
        orig = path.read_text(encoding="utf-8")
        new = orig
        for name, body in blocks.items():
            if _marker(name)[0] in new:
                new = _replace(new, name, body)
        if new != orig:
            stale.append(path.name)
            if not check_only:
                tmp = path.with_suffix(path.suffix + ".tmp")
                tmp.write_bytes(new.encode("utf-8"))
                os.replace(tmp, path)
                print(f"[sync_docs] updated {path.relative_to(ROOT)}")
    if check_only and stale:
        print(f"[sync_docs] docs out of sync with results/*/metrics.json: {stale} (run `make sync-docs`)", file=sys.stderr)
        return 2
    if not stale:
        print("[sync_docs] all marked blocks match results/*/metrics.json")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true", help="fail if any marked block differs from metrics.json")
    return sync_docs(check_only=ap.parse_args(argv).check)


if __name__ == "__main__":
    raise SystemExit(main())
