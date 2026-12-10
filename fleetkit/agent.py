"""Deterministic Relate Cypher question router (`fleetkit ask`) with strict read-only guard (Phase 6)."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

import relate

from fleetkit.graphrepo import (
    compare_scenarios,
    execute_named,
    get_chain_decision_trace,
    get_chains_for_scenario,
    get_depot_closure_impact,
    get_graph_stats,
    get_service_day_context,
    get_trip_connectivity_gaps,
    load_cypher,
)

SUPPORTED_QUESTION_TYPES = [
    "Fleet size / why a service day needs N vehicles (e.g. 'Why does the weekday plan need 153 vehicles?')",
    "Binding rule costs / hardest constraint (e.g. 'Which rule costs the most vehicles?')",
    "Depot closure impact (e.g. 'What happens if Depot D2 closes?')",
    "Coverage & trip connectivity gaps (e.g. 'Are there uncovered trips or connectivity gaps?')",
    "Worst empty deadheads (e.g. 'Which transitions have the worst deadhead km?')",
    "Chain duty trace (e.g. 'Explain vehicle chain 1')",
]

_WRITE_KEYWORDS = re.compile(
    r"\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|ALTER|CALL|LOAD\s+CSV)\b",
    re.IGNORECASE,
)


def validate_readonly_cypher(db: relate.Connection, stmt: str, params: dict[str, Any] | None = None) -> None:
    """Enforce read-only Cypher via Relate classify() plus write-clause keyword rejection."""
    cleaned = stmt.strip()
    if not cleaned:
        raise ValueError("Cypher statement is empty.")
    if _WRITE_KEYWORDS.search(cleaned):
        raise ValueError("Write/schema Cypher clause rejected: only read-only MATCH/RETURN queries are allowed.")
    summary = db.classify(cleaned, params or {})
    qtype = getattr(summary, "query_type", None)
    if qtype is not None and str(qtype).lower() != "r":
        raise ValueError(f"Non-read-only Cypher rejected by Relate classifier (query_type={qtype!r}).")


def execute_readonly_cypher(
    db: relate.Connection,
    stmt: str,
    params: dict[str, Any] | None = None,
    *,
    max_rows: int = 50,
    question: str = "",
) -> dict[str, Any]:
    """Execute a validated read-only Cypher statement with bounded row limit."""
    validate_readonly_cypher(db, stmt, params)
    rows_all = [r.to_dict() for r in db.execute(stmt, params or {})]
    rows = rows_all[: max(1, min(int(max_rows), 50))]
    return {
        "question": question,
        "supported": True,
        "cypher_name": "custom_readonly.cypher",
        "cypher": stmt.strip(),
        "parameters": dict(params or {}),
        "row_count": len(rows),
        "rows": rows,
        "answer": f"Executed read-only Cypher query safely ({len(rows)} row(s) returned, capped at {max_rows}).",
        "evidence_ids": [],
        "limits": "Read-only Cypher only (`db.classify() == 'r'`), row output capped at 50 rows.",
    }


def _infer_date(db: relate.Connection, q_low: str, default_date: str | None) -> str:
    stats = get_graph_stats(db)
    sdays = stats.get("service_days") or []
    if not sdays:
        return default_date or "2026-12-10"
    m_iso = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", q_low)
    if m_iso:
        return m_iso.group(1)
    for dt_kind in ("weekday", "saturday", "sunday"):
        if dt_kind in q_low:
            for sd in sdays:
                if str(sd.get("day_type", "")).lower() == dt_kind:
                    return str(sd["date"])
    if default_date:
        return default_date
    for sd in sdays:
        if str(sd.get("day_type", "")).lower() == "weekday":
            return str(sd["date"])
    return str(sdays[0]["date"])


def ask_store(
    db: relate.Connection,
    question: str,
    *,
    date_str: str | None = None,
    scenario: str = "fleet_min",
    max_rows: int = 25,
) -> dict[str, Any]:
    """Deterministically map a planner question to parameterized Cypher over Relate (no LLM required)."""
    q = str(question or "").strip()
    q_low = q.lower()
    target_date = _infer_date(db, q_low, date_str)
    limit_n = max(1, min(int(max_rows), 50))
    limits_note = (
        "Deterministic router covers 6 supported planner question types over Relate Cypher; "
        "unrelated questions return an explicit unsupported notice rather than guessing."
    )

    # 1. Binding rule / cost question
    if any(k in q_low for k in ("rule", "cost", "binds", "price", "blame", "restrict", "constraint")):
        cypher_name = "binding_rule.cypher"
        stmt = load_cypher(cypher_name)
        validate_readonly_cypher(db, stmt, {})
        rows, _ = execute_named(db, cypher_name, {})
        rows = rows[:limit_n]
        ev_ids = [str(r["rule_id"]) for r in rows if r.get("rule_id")]
        if rows:
            top = rows[0]
            ans = (
                f"Rule `{top['rule_id']}` ({top.get('rule_text', '')}) costs the most: "
                f"**{top['cost_vehicles']} vehicles** (~USD {int(float(top['cost_usd_per_year'] or 0)):,}/yr, "
                f"illustrative using configurable assumptions), bound across {top['chains_bound']} chain link(s)."
            )
        else:
            ans = "No non-zero rule pricing bindings were persisted in this store."
        return {
            "question": q,
            "supported": True,
            "intent": "rule_cost",
            "cypher_name": cypher_name,
            "cypher": stmt,
            "parameters": {},
            "row_count": len(rows),
            "rows": rows,
            "answer": ans,
            "evidence_ids": ev_ids,
            "limits": limits_note,
        }

    # 2. Depot closure impact
    if "depot" in q_low or "close" in q_low:
        dep_match = re.search(r"\b(D[A-Za-z0-9_]+)\b", q)
        dep_rows = [r.to_dict() for r in db.execute("MATCH (d:Depot) RETURN d.id AS id ORDER BY d.id")]
        avail = [str(d["id"]) for d in dep_rows]
        depot_id = dep_match.group(1) if dep_match and dep_match.group(1) in avail else (avail[-1] if avail else "D2")
        cypher_name = "depot_closure_impact.cypher"
        stmt = load_cypher(cypher_name)
        params = {"depot_id": depot_id, "date": target_date, "scenario": scenario}
        validate_readonly_cypher(db, stmt, params)
        rows, _ = get_depot_closure_impact(db, depot_id, target_date, scenario=scenario)
        sc_rows, _ = compare_scenarios(db)
        dc_sc = next((s for s in sc_rows if s.get("scenario") == "depot_closed"), None)
        rows_trim = rows[:limit_n]
        affected = [r for r in rows if int(r.get("assigned_to_closed_depot") or 0) > 0]
        ev_ids = [f"Chain:{r['chain_id']}" for r in (affected[:10] or rows_trim[:10])]
        sc_note = (
            f" Stored `depot_closed` scenario reported **{dc_sc['reported_vehicles']} vehicles** "
            f"(closed=`{dc_sc['changes']}`)."
            if dc_sc
            else ""
        )
        ans = (
            f"Depot `{depot_id}` accesses trips on {len(rows)} chain(s) on `{target_date}`, "
            f"and **{len(affected)} chain(s)** directly pull out/in at `{depot_id}` under `{scenario}`.{sc_note}"
        )
        return {
            "question": q,
            "supported": True,
            "intent": "depot_closure",
            "cypher_name": cypher_name,
            "cypher": stmt,
            "parameters": params,
            "row_count": len(rows_trim),
            "rows": rows_trim,
            "answer": ans,
            "evidence_ids": ev_ids,
            "limits": limits_note,
        }

    # 3. Chain decision trace by integer ID
    m_chain = re.search(r"\b(?:chain|vehicle|duty)\s*#?\s*(\d+)\b", q_low)
    if m_chain:
        cid = int(m_chain.group(1))
        trace = get_chain_decision_trace(db, cid, target_date, scenario=scenario)
        stmt = load_cypher("chain_trace")
        params = {"chain_id": cid, "date": target_date, "scenario": scenario}
        validate_readonly_cypher(db, stmt, params)
        rows = (trace.get("steps") or [])[:limit_n]
        ev_ids = [f"Chain:{cid}"] + [str(r["trip_id"]) for r in rows[:10]]
        return {
            "question": q,
            "supported": True,
            "intent": "chain_trace",
            "cypher_name": "chain_trace.cypher",
            "cypher": stmt,
            "parameters": params,
            "row_count": len(rows),
            "rows": rows,
            "answer": trace["explanation"],
            "evidence_ids": ev_ids,
            "limits": limits_note,
        }

    # 4. Worst deadheads
    if "deadhead" in q_low or "empty" in q_low:
        cypher_name = "worst_deadheads.cypher"
        stmt = load_cypher(cypher_name)
        validate_readonly_cypher(db, stmt, {})
        rows, _ = execute_named(db, cypher_name, {})
        rows = rows[:limit_n]
        ev_ids = [f"Chain:{r['chain_id']}:{r['trip_id']}" for r in rows[:10]]
        if rows:
            top = rows[0]
            ans = (
                f"Worst deadhead leg enters `{top['trip_id']}` on chain #{top['chain_id']} ({top['service_date']}): "
                f"**{top['km']} km** ({top['deadhead_s']} s)."
            )
        else:
            ans = "No non-zero deadhead legs stored for `fleet_min`."
        return {
            "question": q,
            "supported": True,
            "intent": "worst_deadheads",
            "cypher_name": cypher_name,
            "cypher": stmt,
            "parameters": {},
            "row_count": len(rows),
            "rows": rows,
            "answer": ans,
            "evidence_ids": ev_ids,
            "limits": limits_note,
        }

    # 5. Coverage / connectivity gaps
    if any(k in q_low for k in ("uncovered", "coverage", "disconnect", "gap", "predecessor", "successor")):
        cypher_name = "coverage.cypher"
        stmt = load_cypher(cypher_name)
        validate_readonly_cypher(db, stmt, {})
        cov_rows, _ = execute_named(db, "coverage", {})
        gap_rows, _ = get_trip_connectivity_gaps(db, target_date)
        rows = cov_rows[:limit_n]
        ev_ids = [str(r["date"]) for r in cov_rows] + [str(g["trip_id"]) for g in gap_rows[:8]]
        day_cov = next((r for r in cov_rows if str(r["date"]) == target_date), cov_rows[0] if cov_rows else None)
        ans = (
            f"Service date `{target_date}` has **{day_cov['total_trips']}** active trips and "
            f"**{day_cov['uncovered_trips']}** uncovered trips (`{scenario}`); "
            f"{len(gap_rows)} trips lack a stored predecessor or successor edge."
            if day_cov
            else "No service-day coverage records found."
        )
        return {
            "question": q,
            "supported": True,
            "intent": "coverage_gaps",
            "cypher_name": cypher_name,
            "cypher": stmt,
            "parameters": {},
            "row_count": len(rows),
            "rows": rows,
            "answer": ans,
            "evidence_ids": ev_ids,
            "limits": limits_note,
        }

    # 6. Why N vehicles / fleet size question
    if any(k in q_low for k in ("how many", "why", "need", "vehicle", "bus", "fleet", "weekday", "saturday", "sunday", "plan")):
        cypher_name = "service_day_context.cypher"
        stmt = load_cypher(cypher_name)
        params = {"date": target_date}
        validate_readonly_cypher(db, stmt, params)
        ctx_row, _ = get_service_day_context(db, target_date)
        chains_rows, _ = get_chains_for_scenario(db, target_date, scenario=scenario)
        rule_rows, _ = execute_named(db, "binding_rule", {})
        ev_ids = [f"ServiceDay:{target_date}"] + [f"Chain:{c['chain_id']}" for c in chains_rows[:8]]
        rows = chains_rows[:limit_n]
        if ctx_row:
            n_veh = int(ctx_row["chain_count"])
            n_tr = int(ctx_row["trip_count"])
            top_rule_txt = (
                f" Top priced constraint: `{rule_rows[0]['rule_id']}` ({rule_rows[0]['cost_vehicles']} vehicles)."
                if rule_rows and int(rule_rows[0].get("cost_vehicles") or 0) > 0
                else ""
            )
            ans = (
                f"`{ctx_row['feed_id']}` on `{target_date}` ({ctx_row['day_type']}) requires "
                f"**{n_veh} vehicles** across **{n_tr} active trips** under `{scenario}`.{top_rule_txt}"
            )
        else:
            ans = f"No persisted plan context found for service date `{target_date}`."
        return {
            "question": q,
            "supported": True,
            "intent": "fleet_size",
            "cypher_name": cypher_name,
            "cypher": stmt,
            "parameters": params,
            "row_count": len(rows),
            "rows": rows,
            "answer": ans,
            "evidence_ids": ev_ids,
            "limits": limits_note,
        }

    # Unsupported intent: honest boundary notice
    return {
        "question": q,
        "supported": False,
        "intent": "unsupported",
        "cypher_name": None,
        "cypher": None,
        "parameters": {},
        "row_count": 0,
        "rows": [],
        "answer": (
            "This question is outside the supported deterministic Cypher templates. "
            "Supported questions: fleet size / why N vehicles, binding rule cost, depot closure impact, "
            "coverage/connectivity gaps, worst deadheads, and chain duty traces."
        ),
        "evidence_ids": [],
        "supported_question_types": SUPPORTED_QUESTION_TYPES,
        "limits": limits_note,
    }


def optional_llm_cypher_available() -> bool:
    """Return True only if optional local Gemini API key or Relate MCP server env is configured."""
    return bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("RELATE_MCP_URL"))
