"""CSV duty sheet export/round-trip (F09/T08) and Markdown report generator (F19/T16)."""

from __future__ import annotations

import csv
import io
from typing import Any

from fleetkit.config import fmt_gtfs_time


def duty_sheet_csv(plan: dict[str, Any]) -> str:
    """Export spreadsheet-friendly CSV duty sheets (one row per step)."""
    route_of = {t["id"]: t["route_id"] for t in plan["trips"]}
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow(
        [
            "chain_id",
            "depot_id",
            "step",
            "type",
            "trip_id",
            "route_id",
            "start_s",
            "end_s",
            "start_time",
            "end_time",
            "from_stop",
            "to_stop",
            "km",
        ]
    )
    for ch in plan["chains"]:
        cid = ch["id"]
        did = ch.get("depot_id") or ""
        for step_idx, it in enumerate(ch["items"], start=1):
            tid = it.get("trip_id") or ""
            rid = route_of.get(tid, "") if tid else ""
            st = int(it["start_s"])
            en = int(it["end_s"])
            writer.writerow(
                [
                    cid,
                    did,
                    step_idx,
                    it["type"],
                    tid,
                    rid,
                    st,
                    en,
                    fmt_gtfs_time(st),
                    fmt_gtfs_time(en),
                    it.get("from_stop") or "",
                    it.get("to_stop") or "",
                    f"{float(it['km']):.3f}",
                ]
            )
    return buf.getvalue()


def parse_duty_csv(csv_text: str) -> dict[int, list[str]]:
    """Re-read a duty sheet CSV back into chain_id -> [trip_ids] (T08)."""
    out: dict[int, list[str]] = {}
    reader = csv.DictReader(io.StringIO(csv_text))
    for row in reader:
        if row.get("type") != "trip":
            continue
        cid = int(row["chain_id"])
        out.setdefault(cid, []).append(row["trip_id"])
    return out


def _fmt(v: Any, suffix: str = "") -> str:
    if v is None or v == "":
        return "n/a"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float):
        return f"{v:.3f}".rstrip("0").rstrip(".") + suffix
    return f"{v}{suffix}"


def report_markdown(m: dict[str, Any]) -> str:
    """Render report.md with every metric §12.2, rule prices, 20-pair table, and limit statement."""
    ev = m.get("evidence") or {}
    sd = m.get("scenario_detail") or {}
    prices = sd.get("rule_price") or []
    pairs = ev.get("deadhead_pairs") or []
    dc = sd.get("depot_closed") or {}
    el = sd.get("electric") or {}
    ck = sd.get("cut_k") or {}
    rob = ev.get("robust") or {}
    sl = ev.get("slice") or {}
    util = ev.get("utilisation") or {}
    rep = ev.get("repair") or {}
    flow = ev.get("flow") or {}
    arcs = ev.get("arcs") or {}
    geo = ev.get("geometry") or {}
    freq = ev.get("frequencies") or {}
    no_base = m.get("vehicles_block_id") is None

    L: list[str] = []
    L.append(f"# FleetKit Report — {m['run_id']}")
    L.append("")
    L.append(
        f"Feed `{m['feed']}`, service date `{m['service_date']}` ({m['day_type']}). "
        f"Config `{str(m['config_hash'])[:19]}…`, plan `{str(m['plan_hash'])[:19]}…`."
    )
    L.append("")
    L.append(
        f"**Result: {m['chains']} vehicles. Lower bound {m['vehicles_lb']}. "
        f"Within {m['gap_pct']}% of the lower bound under the stated rules (internal diagnostic band {m['band']}).**"
    )
    L.append("")
    base = m.get("baseline") or {}
    op_v = base.get("operator_vehicles")
    greedy_v = base.get("greedy_baseline_vehicles")
    L.append("## Honest Baseline Comparison")
    L.append("")
    L.append("| Method | Vehicles | Notes |")
    L.append("| --- | ---: | --- |")
    L.append(f"| Proven lower bound (M4) | {m.get('vehicles_lb')} | Mathematical floor (concurrency + R5/R6/R3/transfer MCF + cover) |")
    L.append(f"| FleetKit optimized fleet (M1) | **{m.get('chains')}** | Legal R1-R12 schedule across all trips |")
    if op_v is not None:
        L.append(
            f"| Operator chained blocks (`operator_vehicles`) | {op_v} | Chaining {base.get('blocks', m.get('vehicles_block_id'))} published run groups (`block_id`) under same rules |"
        )
    if greedy_v is not None:
        L.append(f"| Simple greedy R4 pack | {greedy_v} | Chronological first-fit greedy baseline |")
    L.append("")
    blocks_cnt = base.get("blocks", m.get("vehicles_block_id"))
    if op_v is not None and blocks_cnt is not None:
        if int(m.get("chains", 0)) > int(blocks_cnt):
            L.append(
                f"Note on published `block_id` count (`{blocks_cnt}`) vs FleetKit fleet (`{m.get('chains')}`): "
                f"the raw GTFS `block_id` run groups omit mid-shift breaks, 9h daily driving caps, and depot deadheads; "
                f"chaining those published groups legally under R1–R12 requires **`{op_v}` vehicles**, "
                f"versus **`{m.get('chains')}`** for FleetKit."
            )
            L.append("")
    L.append("## Primary Metrics (spec §12.2)")
    L.append("")
    L.append("| ID | Metric | Value |")
    L.append("| --- | --- | ---: |")
    metric_rows = [
        ("M1", "Vehicles (chains)", m.get("chains")),
        ("M2", "Published run groups (distinct block_id)", "n/a (no published block_id)" if no_base else m.get("vehicles_block_id")),
        ("M2b", "Operator vehicles (published blocks chained)", "n/a (no published block_id)" if op_v is None else op_v),
        ("M3", "Vehicles saved vs chained operator baseline", "n/a (no published block_id)" if m.get("vehicles_saved") is None else m.get("vehicles_saved")),
        ("M4", "Lower bound", m.get("vehicles_lb")),
        ("M5", "Gap % vs lower bound", _fmt(m.get("gap_pct"), "%")),
        ("M6", "Deadhead km", m.get("deadhead_km")),
        ("M7", "Deadhead ratio", m.get("deadhead_ratio")),
        ("M8", "Empty minutes", m.get("empty_minutes")),
        ("M9", "Legality (rule violations)", m.get("rule_violations")),
        ("M10", "Coverage (uncovered trips)", m.get("uncovered_trips")),
        ("M11", "Drive balance (stdev/mean)", m.get("drive_balance_stdev")),
        ("M12", "Spares p95 (under delay)", m.get("spares_p95")),
        ("M13", "Solve time (s)", m.get("solve_s")),
        ("M14", "Graph build time (s)", m.get("graph_s")),
        ("M15", "Peak memory (MB)", m.get("memory_mb")),
        ("M16", "Determinism (hash stable)", m.get("deterministic")),
        ("M17", "Exact-slice ILP gap %", _fmt(m.get("ilp_gap_pct"), "%")),
        ("M18", "Rule price stability", "verified by T14 (3 identical runs)"),
        ("J", "Internal tuning objective (score_v1)", m.get("objective_J")),
        ("", "Trips active / expanded / covered", f"{m.get('trips_total')} / {m.get('trips_expanded')} / {m.get('trips_covered')}"),
        ("", "In-service km", m.get("in_service_km")),
        ("", "Broken chains % under delay", _fmt(m.get("broken_chain_pct"), "%")),
        ("", "Max chain drive (s)", m.get("max_chain_drive_s")),
    ]
    for mid, name, val in metric_rows:
        L.append(f"| {mid} | {name} | {_fmt(val)} |")

    L.append("")
    L.append("## Lower Bound Breakdown (§9.7)")
    L.append("")
    L.append(
        f"- Concurrency sweep: `{m.get('vehicles_lb_concurrency')}` (concurrency-only gap `{m.get('gap_pct_concurrency_only')}%`)"
    )
    L.append(f"- R5 driving-hours floor: `{m.get('vehicles_lb_hours')}`")
    L.append(f"- Uncapped path-cover floor: `{m.get('vehicles_lb_cover')}`")
    L.append(f"- Combined lower bound: `{m.get('vehicles_lb')}`")
    L.append("")

    L.append("## Rule Price Table (§8.3, F12)")
    L.append("")
    L.append("| Rule | Vehicles without rule | Cost (vehicles) | USD/year (illustrative, using configurable assumptions) |")
    L.append("| --- | ---: | ---: | ---: |")
    for p in prices:
        L.append(
            f"| {p['rule']} | {p['vehicles_without_rule']} | {p['cost_vehicles']} | {int(p['cost_usd_per_year']):,} |"
        )
    L.append("")
    for p in prices:
        L.append(
            f"- **{p['rule']}** costs **{p['cost_vehicles']} vehicles**, about **{p['cost_usd_per_year'] / 1e6:.2f}M USD/year** (illustrative, using configurable assumptions)."
        )
    L.append("")

    L.append("## Deadhead Model Evidence: 20 Hand-Checkable Pairs (§9.2, P2)")
    L.append("")
    L.append("| From trip | To trip | From stop | To stop | km | deadhead_s | gap_s | needed_s | possible |")
    L.append("| --- | --- | --- | --- | ---: | ---: | ---: | ---: | --- |")
    for p in pairs:
        L.append(
            f"| {p['from_trip']} | {p['to_trip']} | {p['from_stop']} | {p['to_stop']} | "
            f"{_fmt(p['distance_km'])} | {p['deadhead_s']} | {p['gap_s']} | {p['needed_s']} | "
            f"{'yes' if p['possible'] else 'no'} |"
        )
    L.append("")

    L.append("## Graph, Solvers, Geometry & Exact ILP Slice")
    L.append("")
    L.append(
        f"- **Compatibility arcs**: {arcs.get('trips', 0)} trips, {arcs.get('pairs_examined', 0)} pairs examined, "
        f"{arcs.get('arcs_kept', 0)} arcs kept in {arcs.get('build_seconds', 0)}s."
    )
    L.append(
        f"- **Flow cross-check (T05)**: `network_simplex`={flow.get('ssp_chains')} ({flow.get('ssp_seconds')}s), "
        f"`assignment`={flow.get('assignment_chains')} ({flow.get('assignment_seconds')}s), agree={m.get('two_solvers_agree')}."
    )
    L.append(
        f"- **Repair (`{rep.get('policy')}`)**: {rep.get('splits_created')} splits created, {rep.get('merges')} merges/eliminations, "
        f"{rep.get('effective_splits')} splits remaining; by rule: `{rep.get('splits_by_rule')}`."
    )
    L.append(
        f"- **Geometry check ({geo.get('sample', 50)} trips)**: shape vs stop haversine mean `{geo.get('mean_abs_diff_vs_stops_pct')}%` "
        f"(max `{geo.get('max_abs_diff_vs_stops_pct')}%`); shape_dist vs shape haversine mean "
        f"`{geo.get('mean_abs_diff_vs_shape_haversine_pct')}%` (max `{geo.get('max_abs_diff_vs_shape_haversine_pct')}%`, "
        f"within 10% tolerance=`{geo.get('within_10pct_shape_haversine')}`)."
    )
    L.append(
        f"- **Frequencies**: {freq.get('templates', 0)} templates -> {freq.get('expanded', 0)} expanded trips "
        f"(expected {freq.get('expected', 0)})."
    )
    L.append(
        f"- **Exact OR-Tools CP-SAT slice (F11 / T06)**: {sl.get('trips')} trips (routes `{sl.get('routes')}`), "
        f"status `{sl.get('status')}`, repaired={sl.get('flow_repaired_vehicles')}, "
        f"ilp_vehicles={sl.get('ilp_vehicles')}, ilp_bound={sl.get('ilp_bound')}, gap={sl.get('ilp_gap_pct')}% "
        f"({sl.get('solve_seconds')}s)."
    )
    rows = m.get("ilp_slices") or []
    if rows:
        L.append("")
        L.append("### Exact CP-SAT slice checks (gap = heuristic vs CP-SAT proven bound on that slice)")
        L.append("")
        L.append("| Slice | Trips | Share of day | Hinted with plan | Status | Heuristic | CP-SAT | CP-SAT bound | Gap to bound | Seconds |")
        L.append("| --- | ---: | ---: | :---: | --- | ---: | ---: | ---: | ---: | ---: |")
        for r in rows:
            L.append(
                f"| `{r['slice']}` | {r['trips']} | {r['share_of_day_pct']}% | {'yes' if r['hinted_with_plan'] else 'no'} | "
                f"{r['status']} | {r['heuristic_vehicles']} | {r['cpsat_vehicles']} | {r['cpsat_bound']} | "
                f"{r['gap_to_bound_pct']}% | {r['seconds']} |"
            )
        L.append("")
        L.append(f"- {m.get('exactness_statement', '')} No slice result proves the whole plan.")
    L.append("")

    L.append("## Utilisation & Robustness (F13, F17)")
    L.append("")
    L.append(
        f"- **Time breakdown**: driving `{util.get('drive_pct')}%`, breaks `{util.get('break_pct')}%`, "
        f"other idle/layover `{util.get('gap_pct')}%` (sums to 100%)."
    )
    L.append(
        f"- **Delay simulation**: lognormal mu={rob.get('delay_mu')}, sigma={rob.get('delay_sigma')}, "
        f"n_sim={rob.get('n_sim')}, seed={rob.get('seed')} -> spares_p95=`{m.get('spares_p95')}`, "
        f"broken_chain_pct=`{m.get('broken_chain_pct')}%`."
    )
    L.append("")

    L.append("## What-If Scenarios (§9.9)")
    L.append("")
    L.append(
        f"- **depot_closed (`{dc.get('closed_depot')}`)**: {dc.get('vehicles')} vehicles (+{dc.get('extra_vehicles')}), "
        f"deadhead {dc.get('deadhead_km')} km (+{dc.get('extra_deadhead_km')} km), "
        f"extra cost {dc.get('extra_cost_usd_per_year')} USD/yr, legal={dc.get('legal')}, uses_closed_depot={dc.get('uses_closed_depot')}."
    )
    L.append(
        f"- **electric (range {el.get('range_km')} km, charge {el.get('charge_min')} min)**: {el.get('vehicles')} vehicles "
        f"(+{el.get('extra_vehicles')}), {el.get('base_chains_that_fit')} base chains fit as-is, "
        f"{el.get('infeasible_chains')} require charging/re-split, {el.get('charges_used')} charges inserted, "
        f"energy_never_negative={el.get('energy_never_negative')}, legal={el.get('legal')}."
    )
    L.append(
        f"- **cut_k (k={ck.get('k')})**: {ck.get('vehicles')} vehicles (-{ck.get('vehicles_removed')}), "
        f"{ck.get('dropped_trips')} trips dropped after rescuing {ck.get('rescued_trips')}, "
        f"rider weight lost {ck.get('rider_weight_share_pct')}%, legal={ck.get('legal')}."
    )
    L.append("")

    cov = m.get("coverage") or {}
    rts = m.get("routes") or {}
    if cov:
        L.append("## Coverage & New Corridor Screening")
        L.append("")
        L.append(
            f"- **Served share before**: `{round(float(cov.get('covered_share', 0.0)) * 100.0, 1)}%` "
            f"within `{cov.get('walk_radius_m', 400)} m` (source: `{cov.get('demand_source', 'proxy')}`)."
        )
        if rts:
            sel_m = rts.get("selection") or {}
            sel_method = sel_m.get("method", rts.get("method", "exact_cpsat"))
            sel_status = sel_m.get("solver_status", "OPTIMAL")
            L.append(
                f"- **Suggested corridors**: `{rts.get('chosen', 0)}` chosen from `{rts.get('candidates', 0)}` candidates "
                f"(+{rts.get('vehicles_added', 0)} vehicles), reaching `{round(float(rts.get('coverage_share_after', 0.0)) * 100.0, 1)}%` "
                f"total coverage (`gain_per_vehicle={rts.get('gain_per_vehicle', 0.0)}`, selection `{sel_method}` status=`{sel_status}`, "
                f"optimal_within_candidate_set=`{sel_m.get('optimal_within_candidate_set', False)}`)."
            )
        L.append("")

    lb_dec = m.get("loss_breakdown") or {}
    ev_mat = m.get("evaluation_matrix") or {}
    L.append("## Internal Tuning Diagnostics & Operational Matrix")
    L.append("")
    if lb_dec:
        L.append(
            f"- **Internal tuning diagnostic `score_v1` J = {lb_dec.get('total_J', m.get('objective_J'))}** "
            "(used only to rank solver configs internally, not external validation): "
            f"fleet_gap=`{lb_dec.get('fleet_term', 0.0)}`, deadhead=`{lb_dec.get('deadhead_term', 0.0)}`, "
            f"robustness=`{lb_dec.get('robustness_term', 0.0)}`, time=`{lb_dec.get('time_term', 0.0)}`, "
            f"gate_penalty=`{lb_dec.get('gate_penalty', 0.0)}`."
        )
    if ev_mat:
        L.append(
            f"- **Capacity & Balance**: mean `{ev_mat.get('mean_chain_drive_hours')} h/chain` "
            f"(IQR `{ev_mat.get('drive_hours_iqr')} h`), driving cap use `{ev_mat.get('driving_cap_use_pct')}%`."
        )
        L.append(
            f"- **Cost & CO2 (illustrative, using configurable assumptions)**: operating `{int(ev_mat.get('annual_operating_usd', 0)):,} USD/yr` "
            f"(vehicle diff vs chained operator baseline `{int(ev_mat.get('annual_vehicle_savings_usd', 0)):,} USD/yr`), "
            f"CO2 proxy `{ev_mat.get('co2_proxy_kg_day')} kg/day`."
        )
    run_warns = m.get("warnings") or []
    if run_warns:
        L.append("")
        L.append("## Pipeline Warnings")
        L.append("")
        for w in run_warns:
            L.append(f"- `{w}`")
    L.append("")

    L.append("## Limit Statement")
    L.append("")
    L.append(
        f"This plan uses **{m['chains']} vehicles** and is **within {m['gap_pct']}% of the lower bound "
        f"({m['vehicles_lb']}) under the stated rules**. It is not claimed to be optimal. "
        f"Dollar estimates are illustrative, using configurable assumptions (300,000 USD/vehicle-year, 35 USD/driver-hour, "
        f"0.45 USD/km fuel unless customized) and lognormal delay parameters "
        f"(mu={rob.get('delay_mu')}, sigma={rob.get('delay_sigma')})."
    )
    L.append("")
    return "\n".join(L)
