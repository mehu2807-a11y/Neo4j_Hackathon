"""Connected Context Explorer tab: live Relate store schema, Cypher verification, and interactive graph traces."""

from __future__ import annotations

import json
from typing import Any

import networkx as nx
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from app.run_io import (
    load_relate_stats_cached,
    query_relate_chain_trace_cached,
    query_relate_connectivity_gaps_cached,
    query_relate_depot_impact_cached,
    query_relate_neighborhood_cached,
    resolve_store_path,
)
from app.views import render_empty_state

_LABEL_COLOR = {
    "Trip": "#2563EB",
    "Chain": "#0F766E",
    "Depot": "#DC2626",
    "Rule": "#B45309",
    "Route": "#7C3AED",
    "Stop": "#475569",
    "Scenario": "#DB2777",
}


def _render_cypher_trace_card(trace: dict[str, Any], key_prefix: str) -> None:
    cname = trace.get("cypher_name") or "query.cypher"
    rows = trace.get("rows") or []
    rc = int(trace.get("row_count", len(rows)))
    qs = float(trace.get("query_s", 0.0))
    meaning = trace.get("meaning") or "Relate graph query"
    with st.expander(f"Cypher: {cname} ({rc} rows, {qs * 1000:.1f} ms) — {meaning}", expanded=False):
        st.code(trace.get("cypher") or "", language="cypher")
        st.caption(f"Parameters: `{json.dumps(trace.get('params') or {})}`")
        if rows:
            st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
        else:
            st.info("Query returned 0 rows.")


def _plot_neighborhood(nodes: list[dict[str, Any]], edges: list[dict[str, Any]], title: str) -> go.Figure:
    """Build a crisp readable NetworkX + Plotly subgraph for <= 60 entities (no thousand-node clutter)."""
    G = nx.DiGraph()
    for n in nodes[:60]:
        G.add_node(n["id"], label=n["label"], caption=n["caption"])
    node_set = set(G.nodes())
    kept_edges = [e for e in edges if e["source"] in node_set and e["target"] in node_set][:90]
    for e in kept_edges:
        G.add_edge(e["source"], e["target"], rel=e["type"], label=e.get("label", ""))

    pos = nx.spring_layout(G, k=1.15, iterations=40, seed=42) if len(G.nodes()) > 1 else {
        next(iter(G.nodes())): (0.0, 0.0)
    } if G.nodes() else {}

    edge_x: list[float | None] = []
    edge_y: list[float | None] = []
    mid_x: list[float] = []
    mid_y: list[float] = []
    mid_txt: list[str] = []
    for u, v, data in G.edges(data=True):
        x0, y0 = pos[u]
        x1, y1 = pos[v]
        edge_x.extend([x0, x1, None])
        edge_y.extend([y0, y1, None])
        mid_x.append((x0 + x1) * 0.5)
        mid_y.append((y0 + y1) * 0.5)
        lbl = data.get("label") or ""
        mid_txt.append(f"{data.get('rel')}: {lbl}" if lbl else str(data.get("rel")))

    traces: list[Any] = [
        go.Scatter(
            x=edge_x,
            y=edge_y,
            mode="lines",
            line=dict(width=1.4, color="#94A3B8"),
            hoverinfo="none",
            showlegend=False,
        ),
        go.Scatter(
            x=mid_x,
            y=mid_y,
            mode="text",
            text=mid_txt,
            textfont=dict(size=9, color="#334155"),
            hoverinfo="text",
            showlegend=False,
        ),
    ]

    by_lbl: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for n in nodes[:60]:
        by_lbl.setdefault(str(n["label"]), []).append((n["id"], n))

    for lbl, items in by_lbl.items():
        nx_xs = [pos[nid][0] for nid, _ in items if nid in pos]
        nx_ys = [pos[nid][1] for nid, _ in items if nid in pos]
        nx_txts = [item["caption"] for nid, item in items if nid in pos]
        traces.append(
            go.Scatter(
                x=nx_xs,
                y=nx_ys,
                mode="markers+text",
                name=lbl,
                text=nx_txts,
                textposition="top center",
                textfont=dict(size=10),
                marker=dict(size=16, color=_LABEL_COLOR.get(lbl, "#64748B"), line=dict(width=1, color="#0F172A")),
                hovertemplate="%{text}<extra>" + lbl + "</extra>",
            )
        )

    fig = go.Figure(data=traces)
    fig.update_layout(
        title=title,
        height=440,
        margin=dict(l=12, r=12, t=42, b=12),
        xaxis=dict(showgrid=False, zeroline=False, showticklabels=False),
        yaxis=dict(showgrid=False, zeroline=False, showticklabels=False),
        legend=dict(orientation="h", yanchor="bottom", y=1.01, xanchor="left", x=0),
    )
    return fig


def render_context_tab(bundle: dict[str, Any] | None) -> None:
    """Render Relate Connected Context Explorer (live store queries, zero hard-coded stats, Cypher visible)."""
    if not bundle:
        render_empty_state(
            "Connected Context",
            "Run a plan or load the precomputed Madison demo to explore the live Relate graph store.",
            "context",
        )
        return

    m = bundle["metrics"]
    plan = bundle["plan"]
    date_str = str(m["service_date"])
    store_p = resolve_store_path(bundle)
    if store_p is None or not store_p.exists():
        st.warning(
            f"Relate `.rl` store for run `{bundle['run_id']}` was not found on disk; "
            "run `fleetkit experiment` or `Run plan` in the sidebar to inspect live Cypher graph data."
        )
        return

    store_mtime = float(store_p.stat().st_mtime)
    st_bundle = load_relate_stats_cached(bundle["run_id"], str(store_p), store_mtime, date_str)
    stats = st_bundle["stats"]
    inv = st_bundle["invariants"]
    g_info = m.get("graph") or {}

    st.caption(
        f"Live Relate `.rl` store: `{store_p.name}` | Feed `{m.get('feed')}` | Service date `{date_str}` ({m.get('day_type')}) | "
        f"Candidate arc source: `{g_info.get('source', 'relate')}` | Pruning: `{g_info.get('pruning', 'none')}`"
    )

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Total graph nodes", f"{int(stats['total_nodes']):,}")
    c2.metric("Total graph edges", f"{int(stats['total_relationships']):,}")
    c3.metric("Stored CAN_FOLLOW edges", f"{int(g_info.get('arcs_store', stats['relationship_counts'].get('CAN_FOLLOW', 0))):,}")
    c4.metric("DEPOT_ACCESS edges", f"{int(stats['relationship_counts'].get('DEPOT_ACCESS', 0)):,}")
    c5.metric("Graph query time (s)", f"{float(g_info.get('query_s', stats.get('query_s', 0.0))):.3f}")

    lc_col, rc_col = st.columns(2)
    with lc_col:
        st.subheader("Live node counts by label")
        n_rows = [{"Node label": k, "Count": int(v)} for k, v in stats["node_counts"].items()]
        st.dataframe(pd.DataFrame(n_rows), width="stretch", hide_index=True)
    with rc_col:
        st.subheader("Live edge counts by relationship type")
        r_rows = [{"Relationship type": k, "Count": int(v)} for k, v in stats["relationship_counts"].items()]
        st.dataframe(pd.DataFrame(r_rows), width="stretch", hide_index=True)

    # Graph-only Cypher invariant verification
    st.subheader("Graph-only verification (re-derived via Cypher without solver code)")
    inv_df = pd.DataFrame(
        [
            {
                "Invariant": chk["check"],
                "Cypher script": chk["cypher"],
                "Violations": int(chk["violations"]),
                "Status": "PASS (0)" if chk["pass"] else "FAIL",
            }
            for chk in inv.get("checks", [])
        ]
    )
    st.dataframe(inv_df, width="stretch", hide_index=True)
    with st.expander("Inspect verification Cypher queries & parameters", expanded=False):
        for q in inv.get("queries", []):
            st.code(q.get("cypher") or "", language="cypher")
            st.caption(f"{q.get('cypher_name')} | params={q.get('params')} | rows={q.get('row_count')} | {q.get('query_s')} s")

    # Interactive Entity Neighborhood Explorer
    st.subheader("Interactive Relate neighborhood explorer")
    chains = plan.get("chains") or []
    trips = plan.get("trips") or []
    depots = plan.get("depots") or []
    routes = sorted({str(t["route_id"]) for t in trips})
    stops = sorted({str(t["start_stop"]) for t in trips} | {str(t["end_stop"]) for t in trips})
    rules_avail = [p["rule"] for p in (m.get("scenario_detail") or {}).get("rule_price", [])] or ["R2", "R3", "R5", "R7", "R8", "R10", "R11"]
    scens_avail = sorted({str(s.get("name")) for s in stats.get("scenarios", []) if s.get("name")}) or ["fleet_min"]

    s1, s2, s3 = st.columns(3)
    with s1:
        ent_type = st.selectbox(
            "Entity type",
            ["Chain", "Trip", "Depot", "Route", "Stop", "Rule", "Scenario"],
            key=f"ctx_etype_{bundle['run_id']}",
        )
    with s3:
        scen_choice = st.selectbox(
            "Plan scenario",
            ["fleet_min"] + [s for s in scens_avail if s != "fleet_min"],
            key=f"ctx_scen_{bundle['run_id']}",
        )
    with s2:
        if ent_type == "Chain":
            id_opts = [str(c["id"]) for c in chains[:150]] or ["1"]
        elif ent_type == "Trip":
            id_opts = [str(t["id"]) for t in trips[:150]]
        elif ent_type == "Depot":
            id_opts = [str(d["id"]) for d in depots]
        elif ent_type == "Route":
            id_opts = routes[:100]
        elif ent_type == "Stop":
            id_opts = stops[:150]
        elif ent_type == "Rule":
            id_opts = rules_avail
        else:
            id_opts = scens_avail
        ent_id = st.selectbox(f"Select {ent_type} ID", id_opts, key=f"ctx_eid_{ent_type}_{bundle['run_id']}")

    nb = query_relate_neighborhood_cached(
        bundle["run_id"],
        str(store_p),
        store_mtime,
        ent_type,
        str(ent_id),
        date_str,
        scen_choice,
    )
    if nb.get("nodes"):
        fig = _plot_neighborhood(nb["nodes"], nb["edges"], f"{ent_type} {ent_id} — Relate Neighborhood ({date_str})")
        st.plotly_chart(fig, width="stretch", key=f"ctx_graph_{ent_type}_{ent_id}_{bundle['run_id']}")
    else:
        st.info(f"No neighborhood edges found for {ent_type} `{ent_id}` in scenario `{scen_choice}` on {date_str}.")

    st.markdown("**Cypher queries executed for this view:**")
    for idx_t, tr in enumerate(nb.get("cypher_traces", [])):
        _render_cypher_trace_card(tr, f"{bundle['run_id']}_{idx_t}")

    # Connected Decision Trace Views (Phase 4.5)
    st.subheader("Connected decision traces & network bottlenecks")
    d1, d2 = st.columns(2)
    with d1:
        trace_cid = st.selectbox(
            "Chain decision trace (pick vehicle chain ID)",
            [int(c["id"]) for c in chains[:150]] or [1],
            key=f"ctx_trace_cid_{bundle['run_id']}",
        )
        tr_res = query_relate_chain_trace_cached(
            bundle["run_id"], str(store_p), store_mtime, int(trace_cid), date_str, scen_choice
        )
        st.info(tr_res.get("explanation") or "")
        if tr_res.get("transitions"):
            tr_df = pd.DataFrame(
                [
                    {
                        "From trip": t["from_trip"],
                        "To trip": t["to_trip"],
                        "Gap (s)": t["gap_s"],
                        "Deadhead (s)": t["deadhead_s"],
                        "Deadhead (km)": t["deadhead_km"],
                        "CAN_FOLLOW stored": t["can_follow_stored"],
                        "Alternative candidates": ", ".join(f"{a['to_trip']} ({a['deadhead_s']}s)" for a in t["unselected_alternatives"][:2]) or "none",
                    }
                    for t in tr_res["transitions"]
                ]
            )
            st.dataframe(tr_df, width="stretch", hide_index=True)

    with d2:
        if depots:
            dep_pick = st.selectbox(
                "Trace depot closure impact across stored chains",
                [str(d["id"]) for d in depots],
                key=f"ctx_dep_imp_{bundle['run_id']}",
            )
            imp = query_relate_depot_impact_cached(
                bundle["run_id"], str(store_p), store_mtime, dep_pick, date_str, scen_choice
            )
            if imp["rows"]:
                affected_cnt = sum(1 for r in imp["rows"] if int(r.get("assigned_to_closed_depot") or 0) > 0)
                st.markdown(
                    f"Depot **`{dep_pick}`** accesses trips on **{len(imp['rows'])}** chains; "
                    f"**{affected_cnt}** chains currently pull out/in at `{dep_pick}`."
                )
                st.dataframe(pd.DataFrame(imp["rows"][:15]), width="stretch", hide_index=True)
            _render_cypher_trace_card(imp["meta"], f"dep_{bundle['run_id']}")

        gaps = query_relate_connectivity_gaps_cached(bundle["run_id"], str(store_p), store_mtime, date_str)
        with st.expander(f"Trips with zero predecessors or zero successors ({len(gaps['rows'])} shown)", expanded=False):
            if gaps["rows"]:
                st.dataframe(pd.DataFrame(gaps["rows"]), width="stretch", hide_index=True)
            _render_cypher_trace_card(gaps["meta"], f"gaps_{bundle['run_id']}")

    # Optional Deterministic Ask-Relate Q&A Panel (Phase 6 — no LLM or API key required)
    st.subheader("Ask FleetKit (read-only Relate Cypher Q&A)")
    st.caption(
        "Supports 6 planner question types (fleet size, rule cost, depot closure, coverage gaps, deadheads, chain trace) "
        "using parameterized read-only Cypher (`db.classify() == 'r'`). No external LLM key required."
    )
    q_presets = [
        f"Why does the {m.get('day_type', 'weekday')} plan need {int(m['chains'])} vehicles?",
        "Which rule costs the most vehicles?",
        f"What happens if Depot {depots[0]['id'] if depots else 'D2'} closes?",
        "Are there uncovered trips or connectivity gaps?",
        "Which transitions have the worst deadhead km?",
    ]
    qa_col1, qa_col2 = st.columns([2, 1])
    with qa_col1:
        user_q = st.text_input(
            "Ask a question about this store",
            value=q_presets[1],
            key=f"ctx_ask_input_{bundle['run_id']}",
        )
    with qa_col2:
        preset_pick = st.selectbox("Or choose sample prompt", q_presets, key=f"ctx_ask_preset_{bundle['run_id']}")
        use_preset = st.checkbox("Use preset prompt", value=False, key=f"ctx_ask_use_preset_{bundle['run_id']}")
    active_q = preset_pick if use_preset else user_q
    if st.button("Query Relate", key=f"ctx_ask_btn_{bundle['run_id']}"):
        from fleetkit.agent import ask_store
        from fleetkit.graph import open_store

        db = open_store(store_p)
        try:
            ans_payload = ask_store(db, active_q, date_str=date_str, scenario=scen_choice)
        finally:
            db.close()
        st.session_state[f"ctx_ask_result_{bundle['run_id']}"] = ans_payload

    ans_saved = st.session_state.get(f"ctx_ask_result_{bundle['run_id']}")
    if ans_saved:
        if ans_saved.get("supported"):
            st.success(ans_saved.get("answer") or "")
        else:
            st.warning(ans_saved.get("answer") or "")
        if ans_saved.get("cypher"):
            with st.expander(f"Executed read-only Cypher ({ans_saved.get('cypher_name')}) — {ans_saved.get('row_count', 0)} rows", expanded=False):
                st.code(ans_saved["cypher"], language="cypher")
                st.caption(f"Parameters: `{json.dumps(ans_saved.get('parameters') or {})}` | Evidence IDs: `{ans_saved.get('evidence_ids') or []}`")
                if ans_saved.get("rows"):
                    st.dataframe(pd.DataFrame(ans_saved["rows"]), width="stretch", hide_index=True)
