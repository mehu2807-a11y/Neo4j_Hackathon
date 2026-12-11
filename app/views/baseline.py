"""Baseline audit tab: honest block_id vs chained operator_vehicles vs greedy vs FleetKit comparison."""

from __future__ import annotations

from typing import Any

import pandas as pd
import plotly.express as px
import streamlit as st

from app.views import render_empty_state


def render_baseline_tab(bundle: dict[str, Any] | None) -> None:
    """Render the Baseline audit tab showing block_id run groups, concurrent floor, operator chaining, and FleetKit."""
    if not bundle:
        render_empty_state(
            "Baseline audit",
            "Run a timetable plan first (or load the demo) to audit published block_id run groups versus chained operator vehicles.",
            "baseline",
        )
        return

    m = bundle["metrics"]
    base = m.get("baseline") or {}
    v = int(m["chains"])
    lb = int(m["vehicles_lb"])
    blocks = base.get("blocks", m.get("vehicles_block_id"))
    max_conc = base.get("max_concurrent_blocks")
    op_v = base.get("operator_vehicles")
    greedy_v = base.get("greedy_baseline_vehicles")
    med_span = base.get("block_median_span_min")
    p90_span = base.get("block_p90_span_min")
    unused = base.get("unused_join_pairs")

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Published run groups (block_id)", f"{blocks}" if blocks is not None else "n/a")
    c2.metric("Max concurrent blocks (floor)", f"{max_conc}" if max_conc is not None else "n/a")
    c3.metric("Operator chained vehicles", f"{op_v}" if op_v is not None else "n/a")
    c4.metric("FleetKit fleet (vehicles)", f"{v}", delta=(f"{v - int(op_v):+d} vs chained operator" if op_v is not None else None), delta_color="inverse")
    c5.metric("Proven lower bound (vehicles)", f"{lb}")

    if op_v is not None and blocks is not None:
        diff = int(op_v) - v
        if diff > 0:
            verdict = (
                f"The GTFS feed lists **{blocks} published run groups (`block_id`)** (median span **{med_span} min**, "
                f"p90 **{p90_span} min**), of which at most **{max_conc}** overlap simultaneously and **{unused}** "
                f"follow-on pairs remain legal to merge. Chaining those blocks under the exact active rules produces "
                f"**{op_v} operator vehicles** — FleetKit requires **{v} vehicles** (**{diff} fewer** than chained operator blocks, "
                f"and within **{max(0, v - lb)}** of the **{lb}** proven lower bound)."
            )
        elif diff == 0:
            verdict = (
                f"When the **{blocks} published run groups** are chained under identical rules, the operator baseline is "
                f"**{op_v} vehicles**, matching FleetKit's **{v} vehicles** (**{lb}** lower bound)."
            )
        else:
            verdict = (
                f"Chaining the **{blocks} published run groups** under current rules yields **{op_v} vehicles** "
                f"compared to FleetKit's **{v} vehicles** (**{abs(diff)} more** needed under strict R1-R12 caps on this day; "
                f"**{lb}** lower bound)."
            )
    else:
        verdict = (
            f"This feed has no `block_id` run groups. FleetKit schedules **{v} vehicles** "
            f"(simple greedy baseline: **{greedy_v or 'n/a'}**, lower bound: **{lb}**)."
        )
    st.info(verdict)

    chart_rows = [
        {"Series": "Lower bound (proven floor)", "Vehicles (count)": lb},
    ]
    if max_conc is not None:
        chart_rows.append({"Series": "Max concurrent blocks", "Vehicles (count)": int(max_conc)})
    chart_rows.append({"Series": "FleetKit optimized fleet", "Vehicles (count)": v})
    if op_v is not None:
        chart_rows.append({"Series": "Operator vehicles (chained block_id)", "Vehicles (count)": int(op_v)})
    if greedy_v is not None:
        chart_rows.append({"Series": "Simple greedy baseline", "Vehicles (count)": int(greedy_v)})
    if blocks is not None:
        chart_rows.append({"Series": "Published run groups (raw block_id)", "Vehicles (count)": int(blocks)})

    df_chart = pd.DataFrame(chart_rows)
    fig = px.bar(
        df_chart,
        x="Series",
        y="Vehicles (count)",
        text="Vehicles (count)",
        color="Series",
        title="Baseline audit: raw run groups vs legally chained operator vehicles vs FleetKit",
    )
    fig.update_traces(textposition="outside")
    fig.update_layout(showlegend=False, height=360, margin=dict(l=10, r=10, t=42, b=10))
    st.plotly_chart(fig, width="stretch", key=f"baseline_chart_{bundle['run_id']}")

    st.subheader("Published block structure & chaining details")
    audit_df = pd.DataFrame(
        [
            {"Field": "Published run groups (`block_id`)", "Value": str(blocks if blocks is not None else "n/a")},
            {"Field": "Block span median / p90 (minutes)", "Value": f"{med_span} min / {p90_span} min" if med_span is not None else "n/a"},
            {"Field": "Max concurrent blocks", "Value": str(max_conc if max_conc is not None else "n/a")},
            {"Field": "Operator joins left unused (legal pairs)", "Value": str(unused if unused is not None else 0)},
            {"Field": "Max pairwise merges possible (Hopcroft-Karp)", "Value": str(base.get("max_pairwise_block_merges", 0))},
            {"Field": "Operator vehicles (blocks chained under R1-R12)", "Value": str(op_v if op_v is not None else "n/a")},
            {"Field": "Simple greedy R4 baseline (vehicles)", "Value": str(greedy_v if greedy_v is not None else "n/a")},
            {"Field": "FleetKit optimized fleet (vehicles)", "Value": str(v)},
            {"Field": "Proven lower bound (vehicles)", "Value": str(lb)},
            {"Field": "Chaining method", "Value": str(base.get("method", "n/a"))},
        ]
    )
    st.dataframe(audit_df, width="stretch", hide_index=True)
