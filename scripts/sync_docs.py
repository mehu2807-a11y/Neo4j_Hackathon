"""Synchronize or verify documented metrics blocks against results/*/metrics.json (Phase 7.5)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent

BENCH_START = "<!-- BEGIN_SYNC:BENCHMARKS -->"
BENCH_END = "<!-- END_SYNC:BENCHMARKS -->"
FIND_START = "<!-- BEGIN_SYNC:FINDINGS -->"
FIND_END = "<!-- END_SYNC:FINDINGS -->"
DEV_START = "<!-- BEGIN_SYNC:DEVPOST_METRICS -->"
DEV_END = "<!-- END_SYNC:DEVPOST_METRICS -->"


def _load_metrics(run_name: str) -> dict[str, Any]:
    p = ROOT / "results" / run_name / "metrics.json"
    if not p.exists():
        raise FileNotFoundError(f"Missing metrics artifact: {p}")
    return json.loads(p.read_text(encoding="utf-8"))


def _render_benchmarks_block(runs: list[dict[str, Any]]) -> str:
    lines = [
        BENCH_START,
        "| Run | Trips | Vehicles (`V`) | Run groups (`block_id`) | Operator chained (`operator_vehicles`) | Saved vs chained operator | Lower bound (`LB`) | Gap (`%`) | Deadhead (`km` / `%`) | Stored `CAN_FOLLOW` | Diagnostic Band |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |",
    ]
    for m in runs:
        base = m.get("baseline") or {}
        gr = m.get("graph") or {}
        op_v = base.get("operator_vehicles", "n/a")
        saved = m.get("vehicles_saved", "n/a")
        dh_pct = round(float(m.get("deadhead_ratio", 0.0)) * 100.0, 2)
        arcs_st = int(gr.get("arcs_store", (m.get("evidence") or {}).get("arcs", {}).get("arcs_kept", 0)))
        lines.append(
            f"| `{m['run_id']}` | {int(m['trips_expanded']):,} | **{int(m['chains'])}** | "
            f"{m.get('vehicles_block_id', 'n/a')} | **{op_v}** | **{saved}** | **{int(m['vehicles_lb'])}** | "
            f"**{float(m['gap_pct']):.2f}%** | {float(m['deadhead_km']):,.1f} km (**{dh_pct:.2f}%**) | "
            f"{arcs_st:,} (`{gr.get('pruning', 'n/a')}`) | {m.get('band')} |"
        )
    lines.append(BENCH_END)
    return "\n".join(lines)


def _render_findings_block(wk: dict[str, Any], sat: dict[str, Any], king: dict[str, Any]) -> str:
    base_wk = wk.get("baseline") or {}
    sd_wk = wk.get("scenario_detail") or {}
    prices_wk = sorted(
        list(sd_wk.get("rule_price") or []),
        key=lambda r: (-int(r.get("cost_vehicles", 0)), str(r.get("rule", ""))),
    )
    top_r = prices_wk[0] if prices_wk else {"rule": "n/a", "cost_vehicles": 0, "cost_usd_per_year": 0}
    dc_wk = sd_wk.get("depot_closed") or {}
    ck_wk = sd_wk.get("cut_k") or {}
    cov_wk = wk.get("coverage") or {}
    rts_wk = wk.get("routes") or {}
    gr_wk = wk.get("graph") or {}

    base_sat = sat.get("baseline") or {}
    lines = [
        FIND_START,
        f"- **Hardest-binding rule (`madison-2026-12-10`):** **`{top_r['rule']}`** costs **`{int(top_r['cost_vehicles'])} vehicles`** (~**${int(top_r['cost_usd_per_year']):,}/yr**, illustrative using configurable assumptions); relaxing all single rules shows R2={wk['scenarios']['rule_price'].get('R2', 0)}, R5={wk['scenarios']['rule_price'].get('R5', 0)}. On `kingston-2026-12-10`, R5 costs {king['scenarios']['rule_price'].get('R5', 0)}, R3 costs {king['scenarios']['rule_price'].get('R3', 0)}, and R2 costs {king['scenarios']['rule_price'].get('R2', 0)} vehicles.",
        f"- **Honest operator baseline audit:** Madison weekday lists {base_wk.get('blocks')} distinct GTFS `block_id` run groups (max {base_wk.get('max_concurrent_blocks')} concurrent). Legally chaining those groups under R1–R12 requires **{base_wk.get('operator_vehicles')}** vehicles (`operator_vehicles`), versus **{wk['chains']}** for FleetKit (**{wk.get('vehicles_saved')} vehicles saved**). On Saturday, chaining the {base_sat.get('blocks')} raw run groups requires **{base_sat.get('operator_vehicles')}** vehicles vs FleetKit's **{sat['chains']}**.",
        f"- **Depot closure & fleet-cut resilience (`madison-2026-12-10`):** Closing depot `{dc_wk.get('closed_depot')}` requires **{dc_wk.get('vehicles')} vehicles** (+{dc_wk.get('extra_vehicles')}, deadhead {dc_wk.get('deadhead_km')} km, legal={dc_wk.get('legal')}). Cutting {ck_wk.get('k')} vehicles rescues {ck_wk.get('rescued_trips')} trips and leaves {ck_wk.get('dropped_trips')} trips dropped ({ck_wk.get('rider_weight_share_pct')}% rider weight).",
        f"- **Relate graph parity & exact corridor screening (`madison-2026-12-10`):** Relate retrieves `{int(gr_wk.get('arcs_store', 0)):,}` `CAN_FOLLOW` edges (`source={gr_wk.get('source', 'relate')}`, `pruning={gr_wk.get('pruning', 'none')}`). Screening (`{cov_wk.get('demand_source', 'proxy')}` demand, {cov_wk.get('walk_radius_m', 400)} m walk): `{round(float(cov_wk.get('covered_share', 0.0))*100, 2)}%` before -> `{round(float(rts_wk.get('coverage_share_after', 0.0))*100, 2)}%` after choosing `{rts_wk.get('chosen', 0)}` corridor(s) via exact CP-SAT (`optimal_within_candidate_set={((rts_wk.get('selection') or {}).get('optimal_within_candidate_set'))}`).",
        FIND_END,
    ]
    return "\n".join(lines)


def _render_devpost_block(wk: dict[str, Any], king: dict[str, Any]) -> str:
    base_wk = wk.get("baseline") or {}
    base_kg = king.get("baseline") or {}
    cov_wk = wk.get("coverage") or {}
    rts_wk = wk.get("routes") or {}
    gr_wk = wk.get("graph") or {}
    dh_wk = round(float(wk.get("deadhead_ratio", 0.0)) * 100.0, 2)
    lines = [
        DEV_START,
        f"- **Madison Metro Weekday (`2026-12-10`):** `{wk['trips_expanded']:,}` trips -> **`{wk['chains']}` legal vehicles** vs **`{base_wk.get('operator_vehicles')}` chained operator vehicles** (`{base_wk.get('blocks')}` raw `block_id` run groups; **`{wk.get('vehicles_saved')}` fewer**), within **`{wk['gap_pct']}%`** of lower bound `{wk['vehicles_lb']}` (`{dh_wk}%` deadhead, `{int(gr_wk.get('arcs_store', 0)):,}` stored Relate `CAN_FOLLOW` edges, pruning=`{gr_wk.get('pruning', 'none')}`).",
        f"- **Kingston Transit (`2026-12-10`):** `{king['trips_expanded']:,}` trips -> **`{king['chains']}` legal vehicles** vs **`{base_kg.get('operator_vehicles')}` chained operator vehicles** (`{base_kg.get('blocks')}` raw run groups; **`{king.get('vehicles_saved')}` fewer**), lower bound `{king['vehicles_lb']}` (`{king['gap_pct']}%` gap).",
        f"- **Exact Corridor Screening (`madison-2026-12-10`, `{cov_wk.get('demand_source')}` source):** `{round(float(cov_wk.get('covered_share', 0.0))*100, 2)}%` -> `{round(float(rts_wk.get('coverage_share_after', 0.0))*100, 2)}%` (`+{rts_wk.get('vehicles_added')}` vehicles across `{rts_wk.get('chosen')}` chosen corridor(s), method=`{(rts_wk.get('selection') or {}).get('method', 'exact_cpsat')}`).",
        DEV_END,
    ]
    return "\n".join(lines)


def _replace_block(text: str, start_marker: str, end_marker: str, new_block: str, label: str) -> str:
    s_idx = text.find(start_marker)
    e_idx = text.find(end_marker)
    if s_idx == -1 or e_idx == -1 or e_idx < s_idx:
        raise ValueError(f"Missing sync markers {start_marker!r}..{end_marker!r} in {label}")
    end_full = e_idx + len(end_marker)
    return text[:s_idx] + new_block + text[end_full:]


def sync_docs(check_only: bool = False) -> int:
    run_names = ("madison-2026-12-10", "madison-2026-12-12", "madison-2026-12-13", "kingston-2026-12-10")
    runs = [_load_metrics(r) for r in run_names]
    wk, sat, _, king = runs

    bench_block = _render_benchmarks_block(runs)
    findings_block = _render_findings_block(wk, sat, king)
    dev_block = _render_devpost_block(wk, king)

    targets = [
        (
            ROOT / "README.md",
            [(BENCH_START, BENCH_END, bench_block), (FIND_START, FIND_END, findings_block)],
        ),
        (
            ROOT / "DEVPOST_SUBMISSION.md",
            [(DEV_START, DEV_END, dev_block)],
        ),
    ]

    dirty_docs: list[str] = []
    for path, reps in targets:
        if not path.exists():
            continue
        orig = path.read_text(encoding="utf-8")
        updated = orig
        for sm, em, blk in reps:
            if sm in updated and em in updated:
                updated = _replace_block(updated, sm, em, blk, path.name)
            else:
                if check_only:
                    print(f"[sync_docs] Missing sync markers in {path.name}: {sm}", file=sys.stderr)
                    return 2
        if updated != orig:
            dirty_docs.append(path.name)
            if not check_only:
                import os
                tmp_p = path.with_suffix(".md.tmp")
                tmp_p.write_bytes(updated.encode("utf-8"))
                os.replace(tmp_p, path)
                print(f"[sync_docs] Updated {path.name} from results/*/metrics.json")

    if check_only and dirty_docs:
        print(f"[sync_docs] Docs out of sync with metrics.json: {dirty_docs}", file=sys.stderr)
        return 2
    if not dirty_docs:
        print("[sync_docs] All marked blocks match results/*/metrics.json")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sync or check README/DEVPOST metric blocks against results/*/metrics.json")
    parser.add_argument("--check", action="store_true", help="Verify docs match metrics without modifying files")
    args = parser.parse_args(argv)
    return sync_docs(check_only=args.check)


if __name__ == "__main__":
    raise SystemExit(main())
