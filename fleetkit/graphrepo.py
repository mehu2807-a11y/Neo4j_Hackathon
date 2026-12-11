"""Centralized Relate graph repository layer loading named Cypher scripts from cypher/."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import relate

from fleetkit.model import ArcSet, NetworkContext

CYPHER_DIR = Path(__file__).resolve().parent.parent / "cypher"


def load_cypher(name: str) -> str:
    """Load a named Cypher query script from the repository cypher/ directory."""
    fname = name if name.endswith(".cypher") else f"{name}.cypher"
    path = CYPHER_DIR / fname
    if not path.exists():
        raise FileNotFoundError(f"Named Cypher script not found: {path}")
    return path.read_text(encoding="utf-8")


def execute_named(
    db: relate.Connection,
    name: str,
    params: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Execute a named parameterized Cypher file and return (rows, query_metadata)."""
    stmt = load_cypher(name)
    bind = dict(params or {})
    t0 = time.perf_counter()
    rows = [r.to_dict() for r in db.execute(stmt, bind)]
    dt_s = round(time.perf_counter() - t0, 4)
    meta = {
        "cypher_name": name if name.endswith(".cypher") else f"{name}.cypher",
        "cypher": stmt,
        "params": bind,
        "row_count": len(rows),
        "query_s": dt_s,
    }
    return rows, meta


def get_service_day_context(db: relate.Connection, date_str: str) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """Query Feed, ServiceDay, trip count, and base fleet chain count for date_str."""
    rows, meta = execute_named(db, "service_day_context", {"date": date_str})
    return (rows[0] if rows else None), meta


def get_trips_with_relations(db: relate.Connection, date_str: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Query all trips with route and start/end stop relationships for date_str."""
    return execute_named(db, "trips_for_day", {"date": date_str})


def get_trip_successors(db: relate.Connection, trip_id: str, date_str: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Query outgoing (:Trip)-[:CAN_FOLLOW]->(:Trip) candidates from trip_id."""
    return execute_named(db, "trip_successors", {"trip_id": str(trip_id), "date": date_str})


def get_trip_predecessors(db: relate.Connection, trip_id: str, date_str: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Query incoming (:Trip)-[:CAN_FOLLOW]->(:Trip) candidates into trip_id."""
    return execute_named(db, "trip_predecessors", {"trip_id": str(trip_id), "date": date_str})


def get_trip_depot_access(db: relate.Connection, trip_id: str, date_str: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Query (:Depot)-[:DEPOT_ACCESS]->(:Trip) pullout/pullin feasibility for trip_id."""
    return execute_named(db, "trip_depot_access", {"trip_id": str(trip_id), "date": date_str})


def get_depot_access_table(db: relate.Connection, date_str: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Query all (:Depot)-[:DEPOT_ACCESS]->(:Trip) edges for date_str."""
    return execute_named(db, "depot_access_arcs", {"date": date_str})


def get_candidate_arcs_as_arcset(
    db: relate.Connection,
    ctx: NetworkContext,
    date_str: str,
    *,
    max_wait_s: int | None = None,
) -> tuple[ArcSet, dict[str, Any], dict[str, Any]]:
    """Retrieve stored CAN_FOLLOW & DEPOT_ACCESS edges from Relate directly into an ArcSet."""
    t0 = time.perf_counter()
    sd_ctx, sd_meta = get_service_day_context(db, date_str)
    if sd_ctx is None:
        raise RuntimeError(f"ServiceDay {date_str!r} not found in Relate store; run ingest first.")
    from fleetkit.config import turn_margin_s as _tm

    stored_turn = sd_ctx.get("turn_margin_s")
    want_turn = _tm(ctx.cfg["rules"])
    if stored_turn is None or int(stored_turn) != int(want_turn):
        raise RuntimeError(
            f"Stale CAN_FOLLOW edges for {date_str!r}: built with turn margin {stored_turn!r}s, rules need {want_turn}s "
            "(R6 + R11). Rebuild the store with `make rebuild` or `fleetkit graph`."
        )

    # Verify stored depot access exists for date_str when trips & depots exist
    da_rows, da_meta = get_depot_access_table(db, date_str)
    if ctx.trips and ctx.depots and not da_rows:
        raise RuntimeError(
            f"No DEPOT_ACCESS edges stored in Relate for {date_str!r}; run `fleetkit graph` / persist_graph first."
        )

    stmt = load_cypher("can_follow_arcs")
    n = len(ctx.trips)
    chunk = 400
    frames = []
    for seq_lo in range(0, max(1, n), chunk):
        seq_hi = seq_lo + chunk
        part_df = db.execute(stmt, {"date": date_str, "seq_lo": int(seq_lo), "seq_hi": int(seq_hi)}).to_df()
        if not part_df.empty:
            frames.append(part_df)
    df = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    query_cf_s = round(time.perf_counter() - t0, 4)

    if df.empty:
        empty_i32 = np.zeros(0, dtype=np.int32)
        empty_i64 = np.zeros(0, dtype=np.int64)
        empty_f64 = np.zeros(0, dtype=np.float64)
        empty_b = np.zeros(0, dtype=bool)
        arcs = ArcSet(n, empty_i32, empty_i32, empty_i64, empty_i32, empty_f64, empty_b, empty_b, 0, query_cf_s)
    else:
        feas = df["feasible"].astype(bool).to_numpy()
        u_arr = df["from_seq"].to_numpy(dtype=np.int32)
        v_arr = df["to_seq"].to_numpy(dtype=np.int32)
        mask = feas & (u_arr >= 0) & (v_arr < n) & (u_arr < v_arr)
        if max_wait_s is not None and "gap_s" in df.columns:
            from fleetkit.config import turn_margin_s

            min_lay = turn_margin_s(ctx.cfg["rules"])
            max_dh = int(ctx.cfg["model"]["max_deadhead_s"])
            gap_arr = df["gap_s"].to_numpy(dtype=np.int64)
            mask = mask & (gap_arr <= (min_lay + max_dh + int(max_wait_s)))

        u_arr = u_arr[mask]
        v_arr = v_arr[mask]
        dhs_arr = df["deadhead_s"].to_numpy(dtype=np.int32)[mask]
        dhk_arr = df["deadhead_km"].to_numpy(dtype=np.float64)[mask]
        sr_arr = df["same_route"].to_numpy(dtype=bool)[mask]
        ss_arr = df["same_stop"].to_numpy(dtype=bool)[mask]
        cost_arr = df["cost_centi"].to_numpy(dtype=np.int64)[mask]

        # Ensure exact canonical (from_idx, to_idx) ordering matching in-memory np.where
        order = np.lexsort((v_arr, u_arr))
        arcs = ArcSet(
            n=n,
            from_idx=u_arr[order],
            to_idx=v_arr[order],
            cost_centi=cost_arr[order],
            dh_s=dhs_arr[order],
            dh_km=dhk_arr[order],
            same_route=sr_arr[order],
            same_stop=ss_arr[order],
            pairs_examined=int(len(df)),
            build_seconds=query_cf_s,
        )

    feasible_da = sum(1 for r in da_rows if r.get("feasible_roundtrip", True))
    depot_summary = {
        "depot_access_edges": len(da_rows),
        "depot_feasible_roundtrips": feasible_da,
    }
    graph_meta = {
        "source": "relate",
        "cypher_scripts": ["service_day_context.cypher", "depot_access_arcs.cypher", "can_follow_arcs.cypher"],
        "arcs_store": int(len(df)),
        "arcs_used": int(len(arcs.from_idx)),
        "nodes_queried": int(len(ctx.trips) + len(ctx.depots) + 1),
        "rels_queried": int(len(df) + len(da_rows)),
        "query_s": round(sd_meta["query_s"] + da_meta["query_s"] + query_cf_s, 4),
    }
    return arcs, depot_summary, graph_meta


def get_chains_for_scenario(
    db: relate.Connection,
    date_str: str,
    scenario: str = "fleet_min",
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Query (:Scenario)-[:PRODUCES]->(:Chain) for date_str and scenario."""
    return execute_named(db, "scenario_chains", {"date": date_str, "scenario": scenario})


def get_rules_bound(
    db: relate.Connection,
    date_str: str,
    scenario: str = "fleet_min",
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Query (:Rule)-[:BINDS]->(:Chain) rows for date_str and scenario."""
    return execute_named(db, "chain_rules", {"date": date_str, "scenario": scenario})


def compare_scenarios(db: relate.Connection) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Compare stored scenarios via (:Scenario)-[:PRODUCES]->(:Chain)."""
    return execute_named(db, "scenario_comparison", {})


def get_depot_closure_impact(
    db: relate.Connection,
    depot_id: str,
    date_str: str,
    scenario: str = "fleet_min",
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Trace impact of depot closure from (:Depot)-[:DEPOT_ACCESS]->(:Trip)<-[:CONTAINS]-(:Chain)."""
    return execute_named(
        db,
        "depot_closure_impact",
        {"depot_id": str(depot_id), "date": date_str, "scenario": scenario},
    )


def get_trip_connectivity_gaps(db: relate.Connection, date_str: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Find trips on date_str with zero feasible predecessors or zero feasible successors."""
    return execute_named(db, "trip_connectivity_gaps", {"date": date_str})


def get_graph_stats(db: relate.Connection) -> dict[str, Any]:
    """Query live node label counts, relationship type counts, service days, and scenario coverage."""
    nodes_rows, m_n = execute_named(db, "graph_node_counts", {})
    rels_rows, m_r = execute_named(db, "graph_rel_counts", {})
    cov_rows, m_c = execute_named(db, "coverage", {})
    scen_rows, m_s = execute_named(db, "scenario_comparison", {})

    label_counts: dict[str, int] = {}
    total_nodes = 0
    for row in nodes_rows:
        lbl = ":".join(row.get("node_labels") or ["Unknown"])
        cnt = int(row.get("count") or 0)
        label_counts[lbl] = cnt
        total_nodes += cnt

    rel_counts: dict[str, int] = {}
    total_rels = 0
    for row in rels_rows:
        rt = str(row.get("rel_type") or "UNKNOWN")
        cnt = int(row.get("count") or 0)
        rel_counts[rt] = cnt
        total_rels += cnt

    return {
        "total_nodes": total_nodes,
        "total_relationships": total_rels,
        "node_counts": label_counts,
        "relationship_counts": rel_counts,
        "service_days": cov_rows,
        "scenarios": scen_rows,
        "query_s": round(m_n["query_s"] + m_r["query_s"] + m_c["query_s"] + m_s["query_s"], 4),
    }


def verify_graph_invariants(
    db: relate.Connection,
    date_str: str,
    scenario: str = "fleet_min",
    *,
    min_layover_s: int = 300,
    max_dh_s: int = 3600,
) -> dict[str, Any]:
    """Verify structural graph invariants directly in Relate using named Cypher queries."""
    mem_rows, mem_meta = execute_named(db, "verify_trip_membership", {"date": date_str, "scenario": scenario})
    ord_rows, ord_meta = execute_named(db, "verify_chain_order", {"date": date_str, "scenario": scenario})
    arc_rows, arc_meta = execute_named(
        db,
        "verify_chain_arcs",
        {
            "date": date_str,
            "scenario": scenario,
            "min_layover_s": int(min_layover_s),
            "max_dh_s": int(max_dh_s),
        },
    )
    cov_rows, cov_meta = execute_named(db, "coverage", {})

    ok = len(mem_rows) == 0 and len(ord_rows) == 0 and len(arc_rows) == 0
    return {
        "ok": ok,
        "date": date_str,
        "scenario": scenario,
        "membership_violations": mem_rows,
        "order_violations": ord_rows,
        "missing_can_follow_edges": arc_rows,
        "coverage_summary": cov_rows,
        "checks": [
            {"check": "Every Trip in exactly 1 Chain", "cypher": mem_meta["cypher_name"], "violations": len(mem_rows), "pass": len(mem_rows) == 0},
            {"check": "Chain trips strictly ordered in time", "cypher": ord_meta["cypher_name"], "violations": len(ord_rows), "pass": len(ord_rows) == 0},
            {"check": "Consecutive trips connected by feasible CAN_FOLLOW", "cypher": arc_meta["cypher_name"], "violations": len(arc_rows), "pass": len(arc_rows) == 0},
        ],
        "queries": [mem_meta, ord_meta, arc_meta, cov_meta],
    }


def get_chain_decision_trace(
    db: relate.Connection,
    chain_id: int,
    date_str: str,
    scenario: str = "fleet_min",
) -> dict[str, Any]:
    """Build an explainable decision trace for a chain purely from Relate relationships and edge weights."""
    steps_rows, st_meta = execute_named(
        db,
        "chain_trace",
        {"chain_id": int(chain_id), "date": date_str, "scenario": scenario},
    )
    if not steps_rows:
        return {
            "found": False,
            "chain_id": int(chain_id),
            "date": date_str,
            "scenario": scenario,
            "steps": [],
            "bound_rules": [],
            "accessible_depots": [],
            "explanation": f"No stored Chain {chain_id} found for date {date_str} in scenario {scenario}.",
            "queries": [st_meta],
        }

    first_trip = steps_rows[0]["trip_id"]
    dep_rows, dep_meta = get_trip_depot_access(db, first_trip, date_str)
    all_rules, rl_meta = get_rules_bound(db, date_str, scenario)
    chain_rules = [r for r in all_rules if int(r["chain_id"]) == int(chain_id)]

    # Annotate transitions between consecutive trips with CAN_FOLLOW properties & top alternatives
    transitions: list[dict[str, Any]] = []
    queries = [st_meta, dep_meta, rl_meta]
    for idx in range(len(steps_rows) - 1):
        a = steps_rows[idx]
        b = steps_rows[idx + 1]
        succs, su_meta = get_trip_successors(db, a["trip_id"], date_str)
        if idx < 3:
            queries.append(su_meta)
        chosen = next((s for s in succs if s["to_trip"] == b["trip_id"]), None)
        alts = [s for s in succs if s["to_trip"] != b["trip_id"]][:3]
        gap_s = int(b["start_s"]) - int(a["end_s"])
        transitions.append(
            {
                "from_trip": a["trip_id"],
                "to_trip": b["trip_id"],
                "gap_s": gap_s,
                "deadhead_s": int(chosen["deadhead_s"]) if chosen else int(b["deadhead_s"] or 0),
                "deadhead_km": float(chosen["deadhead_km"]) if chosen else float(b["deadhead_km"] or 0.0),
                "same_route": bool(chosen["same_route"]) if chosen else (a["route_id"] == b["route_id"]),
                "same_stop": bool(chosen["same_stop"]) if chosen else (a["to_stop"] == b["from_stop"]),
                "can_follow_stored": chosen is not None,
                "unselected_alternatives": [
                    {
                        "to_trip": al["to_trip"],
                        "to_route": al["to_route"],
                        "deadhead_s": int(al["deadhead_s"]),
                        "deadhead_km": float(al["deadhead_km"]),
                    }
                    for al in alts
                ],
            }
        )

    head = steps_rows[0]
    depot_used = head.get("depot_id") or "unspecified"
    rule_summary = (
        ", ".join(f"{r['rule_id']} (+{r['cost_vehicles']} veh)" for r in chain_rules)
        if chain_rules
        else "none directly attributed on BINDS edge"
    )
    explanation = (
        f"Vehicle chain #{chain_id} (`{scenario}`, {date_str}) pulls out from depot `{depot_used}`, "
        f"serves {len(steps_rows)} trip(s) starting with `{first_trip}` ({round(float(head['chain_drive_s'] or 0) / 3600.0, 2)} h drive, "
        f"{head['chain_deadhead_km']} km deadhead, legal={head['legal']}). "
        f"First-trip DEPOT_ACCESS options: {len(dep_rows)}. Bound rules: {rule_summary}."
    )
    return {
        "found": True,
        "chain_id": int(chain_id),
        "depot_id": depot_used,
        "date": date_str,
        "scenario": scenario,
        "accessible_depots": dep_rows,
        "steps": steps_rows,
        "transitions": transitions,
        "bound_rules": chain_rules,
        "explanation": explanation,
        "queries": queries,
    }


def get_entity_neighborhood(
    db: relate.Connection,
    entity_type: str,
    entity_id: Any,
    date_str: str,
    scenario: str = "fleet_min",
) -> dict[str, Any]:
    """Return local Relate graph nodes/edges + executed Cypher trace for the Connected Context UI."""
    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []
    traces: list[dict[str, Any]] = []

    def add_node(nid: str, label: str, caption: str, props: dict[str, Any] | None = None) -> None:
        if nid not in nodes:
            nodes[nid] = {"id": nid, "label": label, "caption": caption, "props": props or {}}

    et = str(entity_type).strip().lower()
    if et == "trip":
        tid = str(entity_id)
        add_node(f"Trip:{tid}", "Trip", f"Trip {tid}")
        preds, mp = get_trip_predecessors(db, tid, date_str)
        succs, ms = get_trip_successors(db, tid, date_str)
        deps, md = get_trip_depot_access(db, tid, date_str)
        mp["meaning"] = f"Incoming CAN_FOLLOW arcs into {tid} on {date_str}"
        ms["meaning"] = f"Outgoing CAN_FOLLOW arcs from {tid} on {date_str}"
        md["meaning"] = f"Depot DEPOT_ACCESS reachability for {tid} on {date_str}"
        traces.extend([mp, ms, md])

        for p in preds[:15]:
            pnid = f"Trip:{p['from_trip']}"
            add_node(pnid, "Trip", f"Trip {p['from_trip']} (R{p['from_route']})", p)
            edges.append({"source": pnid, "target": f"Trip:{tid}", "type": "CAN_FOLLOW", "label": f"{p['deadhead_s']}s / {p['deadhead_km']}km", "props": p})
        for s in succs[:15]:
            snid = f"Trip:{s['to_trip']}"
            add_node(snid, "Trip", f"Trip {s['to_trip']} (R{s['to_route']})", s)
            edges.append({"source": f"Trip:{tid}", "target": snid, "type": "CAN_FOLLOW", "label": f"{s['deadhead_s']}s / {s['deadhead_km']}km", "props": s})
        for d in deps:
            dnid = f"Depot:{d['depot_id']}"
            add_node(dnid, "Depot", f"Depot {d['depot_id']}", d)
            edges.append({"source": dnid, "target": f"Trip:{tid}", "type": "DEPOT_ACCESS", "label": f"{d['deadhead_s']}s ({'ok' if d.get('feasible_roundtrip', True) else 'infeas'})", "props": d})

    elif et == "chain":
        cid = int(entity_id)
        trace = get_chain_decision_trace(db, cid, date_str, scenario=scenario)
        cnid = f"Chain:{cid}"
        add_node(cnid, "Chain", f"Chain #{cid} ({scenario})", {"depot_id": trace.get("depot_id")})
        for q in trace["queries"]:
            q.setdefault("meaning", f"Chain #{cid} Relate trace query")
            traces.append(q)
        for stp in trace["steps"]:
            tnid = f"Trip:{stp['trip_id']}"
            add_node(tnid, "Trip", f"{stp['trip_id']} (seq {stp['seq']})", stp)
            edges.append({"source": cnid, "target": tnid, "type": "CONTAINS", "label": f"seq {stp['seq']} ({stp['deadhead_s']}s)", "props": stp})
        for tr in trace.get("transitions", []):
            edges.append({"source": f"Trip:{tr['from_trip']}", "target": f"Trip:{tr['to_trip']}", "type": "CAN_FOLLOW", "label": f"dh {tr['deadhead_s']}s", "props": tr})
        for br in trace.get("bound_rules", []):
            rnid = f"Rule:{br['rule_id']}"
            add_node(rnid, "Rule", f"{br['rule_id']}", br)
            edges.append({"source": rnid, "target": cnid, "type": "BINDS", "label": f"+{br['cost_vehicles']} veh", "props": br})
        for d in trace.get("accessible_depots", []):
            dnid = f"Depot:{d['depot_id']}"
            add_node(dnid, "Depot", f"Depot {d['depot_id']}", d)
            if trace["steps"]:
                edges.append({"source": dnid, "target": f"Trip:{trace['steps'][0]['trip_id']}", "type": "DEPOT_ACCESS", "label": f"{d['deadhead_s']}s", "props": d})

    elif et == "depot":
        did = str(entity_id)
        dnid = f"Depot:{did}"
        add_node(dnid, "Depot", f"Depot {did}")
        rows, m_d = get_depot_closure_impact(db, did, date_str, scenario=scenario)
        m_d["meaning"] = f"Chains touching Depot {did} via DEPOT_ACCESS & CONTAINS on {date_str}"
        traces.append(m_d)
        for r in rows[:25]:
            cnid = f"Chain:{r['chain_id']}"
            add_node(cnid, "Chain", f"Chain #{r['chain_id']} (dep {r['assigned_depot_id']})", r)
            edges.append({"source": dnid, "target": cnid, "type": "DEPOT_ACCESS", "label": f"{r['accessible_trips_in_chain']} trips (min {r['min_access_km']:.1f}km)", "props": r})

    elif et == "route":
        rid = str(entity_id)
        rnid = f"Route:{rid}"
        add_node(rnid, "Route", f"Route {rid}")
        rows, m_rt = execute_named(db, "route_trips", {"route_id": rid, "date": date_str, "scenario": scenario})
        m_rt["meaning"] = f"Active trips on Route {rid} and owning vehicle Chains ({date_str})"
        traces.append(m_rt)
        for r in rows[:30]:
            tnid = f"Trip:{r['trip_id']}"
            add_node(tnid, "Trip", f"{r['trip_id']}", r)
            edges.append({"source": tnid, "target": rnid, "type": "ON_ROUTE", "label": "", "props": {}})
            if r.get("chain_id") is not None:
                cnid = f"Chain:{r['chain_id']}"
                add_node(cnid, "Chain", f"Chain #{r['chain_id']} (dep {r.get('depot_id')})", r)
                edges.append({"source": cnid, "target": tnid, "type": "CONTAINS", "label": "", "props": {}})

    elif et == "stop":
        sid = str(entity_id)
        snid = f"Stop:{sid}"
        add_node(snid, "Stop", f"Stop {sid}")
        rows, m_st = execute_named(db, "stop_trips", {"stop_id": sid, "date": date_str, "scenario": scenario})
        m_st["meaning"] = f"Trips starting or ending at Stop {sid} ({date_str})"
        traces.append(m_st)
        for r in rows[:30]:
            tnid = f"Trip:{r['trip_id']}"
            add_node(tnid, "Trip", f"{r['trip_id']} (R{r['route_id']})", r)
            rel_t = "STARTS_AT" if r.get("start_stop") == sid else "ENDS_AT"
            edges.append({"source": tnid, "target": snid, "type": rel_t, "label": rel_t, "props": {}})
            if r.get("chain_id") is not None:
                cnid = f"Chain:{r['chain_id']}"
                add_node(cnid, "Chain", f"Chain #{r['chain_id']}", r)
                edges.append({"source": cnid, "target": tnid, "type": "CONTAINS", "label": "", "props": {}})

    elif et == "rule":
        rule_id = str(entity_id)
        rnid = f"Rule:{rule_id}"
        add_node(rnid, "Rule", f"Rule {rule_id}")
        rows, m_rl = get_rules_bound(db, date_str, scenario=scenario)
        m_rl["meaning"] = f"Chains bound by Rule {rule_id} via (:Rule)-[:BINDS]->(:Chain)"
        traces.append(m_rl)
        for r in [x for x in rows if x["rule_id"] == rule_id][:30]:
            cnid = f"Chain:{r['chain_id']}"
            add_node(cnid, "Chain", f"Chain #{r['chain_id']}", r)
            edges.append({"source": rnid, "target": cnid, "type": "BINDS", "label": f"+{r['cost_vehicles']} veh", "props": r})

    elif et == "scenario":
        scen = str(entity_id)
        snid = f"Scenario:{scen}"
        add_node(snid, "Scenario", f"Scenario {scen}")
        rows, m_sc = get_chains_for_scenario(db, date_str, scenario=scen)
        m_sc["meaning"] = f"Chains produced by (:Scenario {scen!r})-[:PRODUCES]->(:Chain)"
        traces.append(m_sc)
        for r in rows[:35]:
            cnid = f"Chain:{r['chain_id']}"
            add_node(cnid, "Chain", f"Chain #{r['chain_id']} ({r['trips']} trips)", r)
            edges.append({"source": snid, "target": cnid, "type": "PRODUCES", "label": f"{r['deadhead_km']} km dh", "props": r})

    return {
        "entity_type": entity_type,
        "entity_id": str(entity_id),
        "nodes": list(nodes.values()),
        "edges": edges,
        "cypher_traces": traces,
    }
