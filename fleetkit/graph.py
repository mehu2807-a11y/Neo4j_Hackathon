"""Relate (.rl) graph store persistence and Cypher loading/querying."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import relate

from fleetkit.config import DEFAULT_CONFIG, RULES_TABLE
from fleetkit.ingest import Depot, IngestData, Route, Stop, Trip
from fleetkit.model import ArcSet, NetworkContext, compact_arcs_for_store


def open_store(store_path: str | Path) -> relate.Connection:
    """Open or create a persistent Relate .rl database file."""
    p = Path(store_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    return relate.connect(str(p))


def _ensure_indexes(db: relate.Connection) -> None:
    stmts = [
        "CREATE INDEX feed_id_idx IF NOT EXISTS FOR (f:Feed) ON (f.id)",
        "CREATE INDEX day_date_idx IF NOT EXISTS FOR (d:ServiceDay) ON (d.date)",
        "CREATE INDEX stop_id_idx IF NOT EXISTS FOR (s:Stop) ON (s.id)",
        "CREATE INDEX route_id_idx IF NOT EXISTS FOR (r:Route) ON (r.id)",
        "CREATE INDEX depot_id_idx IF NOT EXISTS FOR (d:Depot) ON (d.id)",
        "CREATE INDEX trip_key_idx IF NOT EXISTS FOR (t:Trip) ON (t.key)",
        "CREATE INDEX trip_date_idx IF NOT EXISTS FOR (t:Trip) ON (t.service_date)",
        "CREATE INDEX rule_id_idx IF NOT EXISTS FOR (r:Rule) ON (r.id)",
        "CREATE INDEX chain_key_idx IF NOT EXISTS FOR (c:Chain) ON (c.key)",
        "CREATE INDEX scenario_key_idx IF NOT EXISTS FOR (s:Scenario) ON (s.key)",
    ]
    for s in stmts:
        db.execute(s)


def _batched(rows: list[dict[str, Any]], size: int = 2000):
    for i in range(0, len(rows), size):
        yield rows[i : i + size]


def persist_ingest(db: relate.Connection, data: IngestData, cfg: dict[str, Any] | None = None) -> None:
    """Idempotently persist Feed, ServiceDay, Stops, Routes, Depots, Rules, VehicleType, and Trips."""
    _ensure_indexes(db)
    rules_cfg = (cfg or DEFAULT_CONFIG)["rules"]
    elec_cfg = (cfg or DEFAULT_CONFIG)["electric"]
    cost_cfg = (cfg or DEFAULT_CONFIG)["cost"]

    db.execute(
        """
        MERGE (f:Feed {id: $id})
        SET f.name = $name, f.version = $version, f.licence = $licence, f.tz = $tz
        """,
        {
            "id": data.feed_id,
            "name": data.feed_name,
            "version": data.version,
            "licence": data.licence,
            "tz": data.tz,
        },
    )

    db.execute(
        """
        MERGE (sd:ServiceDay {date: $date})
        SET sd.day_type = $day_type, sd.trips = $trips
        """,
        {"date": data.service_date, "day_type": data.day_type, "trips": len(data.trips)},
    )
    db.execute(
        """
        MATCH (f:Feed {id: $fid}), (sd:ServiceDay {date: $date})
        MERGE (f)-[:HAS_DAY]->(sd)
        """,
        {"fid": data.feed_id, "date": data.service_date},
    )

    stop_rows = [
        {"id": s.id, "name": s.name, "lat": float(s.lat), "lon": float(s.lon)}
        for s in data.stops
    ]
    for batch in _batched(stop_rows):
        db.execute(
            """
            UNWIND $rows AS r
            MERGE (s:Stop {id: r.id})
            SET s.name = r.name, s.lat = r.lat, s.lon = r.lon
            """,
            {"rows": batch},
        )

    route_rows = [
        {"id": r.id, "short_name": r.short_name, "mode": r.mode}
        for r in data.routes
    ]
    for batch in _batched(route_rows):
        db.execute(
            """
            UNWIND $rows AS r
            MERGE (rt:Route {id: r.id})
            SET rt.short_name = r.short_name, rt.mode = r.mode
            """,
            {"rows": batch},
        )

    depot_rows = [
        {"id": d.id, "name": d.name, "lat": float(d.lat), "lon": float(d.lon)}
        for d in data.depots
    ]
    db.execute(
        """
        UNWIND $rows AS r
        MERGE (d:Depot {id: r.id})
        SET d.name = r.name, d.lat = r.lat, d.lon = r.lon
        """,
        {"rows": depot_rows},
    )

    rule_rows = []
    for r in RULES_TABLE:
        val = str(rules_cfg.get(r["key"], True)) if r["key"] else "true"
        rule_rows.append(
            {
                "id": r["id"],
                "text": r["text"],
                "kind": r["kind"],
                "value": val,
                "unit": r["unit"],
                "locked": bool(r["locked"]),
            }
        )
    db.execute(
        """
        UNWIND $rows AS r
        MERGE (ru:Rule {id: r.id})
        SET ru.text = r.text, ru.kind = r.kind, ru.value = r.value,
            ru.unit = r.unit, ru.locked = r.locked
        """,
        {"rows": rule_rows},
    )

    vtypes = [
        {
            "name": "standard_diesel",
            "seats": 40,
            "range_km": float(rules_cfg["vehicle_range_km"]),
            "charge_min": 0,
            "cost_year": float(cost_cfg["vehicle_year_usd"]),
        },
        {
            "name": "electric_bus",
            "seats": 40,
            "range_km": float(elec_cfg["range_km"]),
            "charge_min": int(elec_cfg["charge_min"]),
            "cost_year": float(cost_cfg["vehicle_year_usd"]),
        },
    ]
    db.execute(
        """
        UNWIND $rows AS r
        MERGE (vt:VehicleType {name: r.name})
        SET vt.seats = r.seats, vt.range_km = r.range_km,
            vt.charge_min = r.charge_min, vt.cost_year = r.cost_year
        """,
        {"rows": vtypes},
    )

    # Idempotent replace of trips (and any chains bound to them) for this service_date
    db.execute(
        "MATCH (t:Trip {service_date: $date}) DETACH DELETE t",
        {"date": data.service_date},
    )
    db.execute(
        "MATCH (c:Chain {service_date: $date}) DETACH DELETE c",
        {"date": data.service_date},
    )

    trip_rows = [
        {
            "key": f"{data.service_date}::{t.id}",
            "id": t.id,
            "service_date": data.service_date,
            "route_id": t.route_id,
            "dir": int(t.dir),
            "start_s": int(t.start_s),
            "end_s": int(t.end_s),
            "start_stop": t.start_stop,
            "end_stop": t.end_stop,
            "km": float(t.km),
            "block_id": t.block_id or "",
            "service_id": t.service_id,
            "seq": int(t.seq),
            "rider_weight": float(t.rider_weight),
        }
        for t in data.trips
    ]
    for batch in _batched(trip_rows, 2000):
        db.execute(
            """
            UNWIND $rows AS r
            CREATE (:Trip {
                key: r.key, id: r.id, service_date: r.service_date,
                route_id: r.route_id, dir: r.dir,
                start_s: r.start_s, end_s: r.end_s,
                start_stop: r.start_stop, end_stop: r.end_stop,
                km: r.km, block_id: r.block_id, service_id: r.service_id,
                seq: r.seq, rider_weight: r.rider_weight
            })
            """,
            {"rows": batch},
        )

    for batch in _batched(trip_rows, 2000):
        db.execute(
            """
            UNWIND $rows AS r
            MATCH (t:Trip {key: r.key}),
                  (s1:Stop {id: r.start_stop}),
                  (s2:Stop {id: r.end_stop}),
                  (rt:Route {id: r.route_id}),
                  (sd:ServiceDay {date: r.service_date})
            CREATE (t)-[:STARTS_AT]->(s1),
                   (t)-[:ENDS_AT]->(s2),
                   (t)-[:ON_ROUTE]->(rt),
                   (t)-[:RUNS_ON]->(sd)
            """,
            {"rows": batch},
        )

    db.commit()


def load_day_from_store(
    db: relate.Connection,
    date_str: str | None = None,
) -> dict[str, Any]:
    """Load Feed, ServiceDay, Stops, Routes, Depots, and Trips for a service date from Relate."""
    feeds = [r.to_dict() for r in db.execute("MATCH (f:Feed) RETURN f.id AS id, f.name AS name, f.version AS version, f.licence AS licence, f.tz AS tz")]
    if not feeds:
        raise ValueError("Store contains no (:Feed) node; run `fleetkit ingest` first.")
    feed = feeds[0]

    days = [
        r.to_dict()
        for r in db.execute("MATCH (sd:ServiceDay) RETURN sd.date AS date, sd.day_type AS day_type, sd.trips AS trips ORDER BY sd.date")
    ]
    if not days:
        raise ValueError("Store contains no (:ServiceDay) nodes.")
    if date_str is None:
        day = days[0]
    else:
        matches = [d for d in days if d["date"] == date_str]
        if not matches:
            raise ValueError(f"Service date {date_str} not found in store (available: {[d['date'] for d in days]})")
        day = matches[0]

    target_date = day["date"]
    stops = [
        Stop(id=r["id"], name=r["name"], lat=float(r["lat"]), lon=float(r["lon"]))
        for r in db.execute("MATCH (s:Stop) RETURN s.id AS id, s.name AS name, s.lat AS lat, s.lon AS lon ORDER BY s.id")
    ]
    routes = [
        Route(id=r["id"], short_name=r["short_name"], mode=r["mode"])
        for r in db.execute("MATCH (rt:Route) RETURN rt.id AS id, rt.short_name AS short_name, rt.mode AS mode ORDER BY rt.id")
    ]
    depots = [
        Depot(id=r["id"], name=r["name"], lat=float(r["lat"]), lon=float(r["lon"]))
        for r in db.execute("MATCH (d:Depot) RETURN d.id AS id, d.name AS name, d.lat AS lat, d.lon AS lon ORDER BY d.id")
    ]
    trips = [
        Trip(
            id=r["id"],
            route_id=r["route_id"],
            dir=int(r["dir"]),
            start_s=int(r["start_s"]),
            end_s=int(r["end_s"]),
            start_stop=r["start_stop"],
            end_stop=r["end_stop"],
            km=float(r["km"]),
            block_id=(r["block_id"] or None),
            service_id=r["service_id"],
            seq=int(r["seq"]),
            rider_weight=float(r["rider_weight"]),
        )
        for r in db.execute(
            """
            MATCH (t:Trip {service_date: $date})
            RETURN t.id AS id, t.route_id AS route_id, t.dir AS dir,
                   t.start_s AS start_s, t.end_s AS end_s,
                   t.start_stop AS start_stop, t.end_stop AS end_stop,
                   t.km AS km, t.block_id AS block_id, t.service_id AS service_id,
                   t.seq AS seq, t.rider_weight AS rider_weight
            ORDER BY t.seq
            """,
            {"date": target_date},
        )
    ]
    return {
        "feed": feed,
        "day": day,
        "stops": stops,
        "routes": routes,
        "depots": depots,
        "trips": trips,
    }


def persist_graph(
    db: relate.Connection,
    ctx: NetworkContext,
    arcs: ArcSet,
    top_k_store: int | None = None,
) -> dict[str, Any]:
    """Persist (:Depot)-[:DEPOT_ACCESS]->(:Trip) and (:Trip)-[:CAN_FOLLOW]->(:Trip) in Relate atomically."""
    date_str = ctx.service_date
    rules_cfg = (ctx.cfg or {}).get("rules", {})
    max_day_s = int(rules_cfg.get("max_drive_day_s", 32400))
    range_km = float(rules_cfg.get("vehicle_range_km", 400.0))
    req_dep = bool(rules_cfg.get("require_depot_start_end", True))
    from fleetkit.config import turn_margin_s

    turn_s = turn_margin_s(rules_cfg)

    compact = compact_arcs_for_store(arcs, top_k=top_k_store)
    pruning_mode = "none" if len(compact.from_idx) == len(arcs.from_idx) else f"top_{top_k_store}_per_trip_plus_route_stop"

    # Compute real pullout/pullin feasibility on every (:Depot)-[:DEPOT_ACCESS]->(:Trip)
    depot_access_rows: list[dict[str, Any]] = []
    for di, depot in enumerate(ctx.depots):
        for ti, trip in enumerate(ctx.trips):
            sa = int(ctx.trip_stop_a[ti])
            sb = int(ctx.trip_stop_b[ti])
            po_s = int(ctx.depot_s[di, sa])
            po_km = round(float(ctx.depot_km[di, sa]), 4)
            pi_s = int(ctx.depot_s[di, sb])
            pi_km = round(float(ctx.depot_km[di, sb]), 4)
            t_dur = int(trip.end_s) - int(trip.start_s)
            t_km = float(trip.km)
            po_ok = (not req_dep) or (
                (int(trip.start_s) - po_s >= 0)
                and (po_s + t_dur <= max_day_s)
                and (po_km + t_km <= range_km + 1e-6)
            )
            pi_ok = (not req_dep) or (
                (t_dur + pi_s <= max_day_s)
                and (t_km + pi_km <= range_km + 1e-6)
            )
            rt_ok = (not req_dep) or (
                po_ok
                and pi_ok
                and (po_s + t_dur + pi_s <= max_day_s)
                and (po_km + t_km + pi_km <= range_km + 1e-6)
            )
            depot_access_rows.append(
                {
                    "depot_id": depot.id,
                    "trip_key": f"{date_str}::{trip.id}",
                    "dh_s": po_s,
                    "dh_km": po_km,
                    "pullin_s": pi_s,
                    "pullin_km": pi_km,
                    "pullout_ok": bool(po_ok),
                    "pullin_ok": bool(pi_ok),
                    "feasible_roundtrip": bool(rt_ok),
                }
            )

    can_follow_rows = [
        {
            "a": f"{date_str}::{ctx.trips[int(u)].id}",
            "b": f"{date_str}::{ctx.trips[int(v)].id}",
            "dh_s": int(dhs),
            "dh_km": round(float(dhk), 4),
            "gap_s": int(ctx.trips[int(v)].start_s) - int(ctx.trips[int(u)].end_s),
            "slack_s": int(ctx.trips[int(v)].start_s) - int(ctx.trips[int(u)].end_s) - int(dhs) - turn_s,
            "same_route": bool(sr),
            "same_stop": bool(ss),
            "feasible": True,
            "cost_centi": int(cost_c),
            "candidate_version": 3,
        }
        for u, v, dhs, dhk, sr, ss, cost_c in zip(
            compact.from_idx.tolist(),
            compact.to_idx.tolist(),
            compact.dh_s.tolist(),
            compact.dh_km.tolist(),
            compact.same_route.tolist(),
            compact.same_stop.tolist(),
            compact.cost_centi.tolist(),
        )
    ]

    # Use per-batch autocommit for large edge tables to prevent >100 MB WAL/delta page bloat in .rl files
    prev_ac = db.autocommit
    db.autocommit = True
    try:
        # Remove previous DEPOT_ACCESS (or legacy CAN_SERVE) and CAN_FOLLOW edges for this service_date
        db.execute(
            "MATCH (:Depot)-[r:DEPOT_ACCESS]->(t:Trip {service_date: $date}) DELETE r",
            {"date": date_str},
        )
        db.execute(
            "MATCH (:Depot)-[r:CAN_SERVE]->(t:Trip {service_date: $date}) DELETE r",
            {"date": date_str},
        )
        db.execute(
            "MATCH (a:Trip {service_date: $date})-[r:CAN_FOLLOW]->(:Trip {service_date: $date}) DELETE r",
            {"date": date_str},
        )

        for batch in _batched(depot_access_rows, 3000):
            db.execute(
                """
                UNWIND $rows AS r
                MATCH (d:Depot {id: r.depot_id}), (t:Trip {key: r.trip_key})
                CREATE (d)-[:DEPOT_ACCESS {
                    deadhead_s: r.dh_s,
                    deadhead_km: r.dh_km,
                    pullin_s: r.pullin_s,
                    pullin_km: r.pullin_km,
                    pullout_ok: r.pullout_ok,
                    pullin_ok: r.pullin_ok,
                    feasible_roundtrip: r.feasible_roundtrip
                }]->(t)
                """,
                {"rows": batch},
            )

        for batch in _batched(can_follow_rows, 5000):
            db.execute(
                """
                UNWIND $rows AS r
                MATCH (a:Trip {key: r.a}), (b:Trip {key: r.b})
                CREATE (a)-[:CAN_FOLLOW {
                    deadhead_s: r.dh_s,
                    deadhead_km: r.dh_km,
                    gap_s: r.gap_s,
                    slack_s: r.slack_s,
                    same_route: r.same_route,
                    same_stop: r.same_stop,
                    feasible: r.feasible,
                    cost_centi: r.cost_centi,
                    candidate_version: r.candidate_version
                }]->(b)
                """,
                {"rows": batch},
            )

        db.execute(
            """
            MATCH (sd:ServiceDay {date: $date})
            SET sd.graph_built = true,
                sd.arcs_solver = $arcs_solver,
                sd.arcs_store = $arcs_store,
                sd.pruning = $pruning,
                sd.turn_margin_s = $turn_s,
                sd.model_version = $model_version
            """,
            {
                "date": date_str,
                "arcs_solver": int(len(arcs.from_idx)),
                "arcs_store": int(len(can_follow_rows)),
                "pruning": pruning_mode,
                "turn_s": int(turn_s),
                "model_version": int(__import__("fleetkit.config", fromlist=["MODEL_VERSION"]).MODEL_VERSION),
            },
        )
    finally:
        db.autocommit = prev_ac

    return {
        "depot_access": len(depot_access_rows),
        "can_follow": len(can_follow_rows),
        "arcs_solver": len(arcs.from_idx),
        "pruning": pruning_mode,
    }


def persist_solution(
    db: relate.Connection,
    plan: dict[str, Any],
    prices: list[dict[str, Any]] | None = None,
    scenarios_data: list[dict[str, Any]] | None = None,
) -> None:
    """Persist (:Chain), [:CONTAINS], (:Rule)-[:BINDS]->(:Chain), and (:Scenario)-[:PRODUCES]->(:Chain) atomically in Relate."""
    prev_ac = db.autocommit
    db.autocommit = False
    try:
        _persist_solution_impl(db, plan, prices=prices, scenarios_data=scenarios_data)
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.autocommit = prev_ac


def _persist_solution_impl(
    db: relate.Connection,
    plan: dict[str, Any],
    prices: list[dict[str, Any]] | None = None,
    scenarios_data: list[dict[str, Any]] | None = None,
) -> None:
    """Transactional inner body for persisting chains, traces, rules, and scenario edges."""
    date_str = str(plan["service_date"])
    run_id = str(plan["run_id"])
    scen_name = str(plan.get("scenario", "fleet_min"))

    # Replace any existing chains/scenarios for this run_id+scenario idempotently
    db.execute(
        "MATCH (c:Chain {run_id: $run_id, scenario: $scen}) DETACH DELETE c",
        {"run_id": run_id, "scen": scen_name},
    )
    db.execute(
        "MATCH (s:Scenario {run_id: $run_id, name: $scen}) DETACH DELETE s",
        {"run_id": run_id, "scen": scen_name},
    )

    chain_rows = [
        {
            "key": f"{run_id}::{scen_name}::{ch['id']}",
            "id": int(ch["id"]),
            "run_id": run_id,
            "scenario": scen_name,
            "service_date": date_str,
            "trips": len(ch["trip_ids"]),
            "start_s": int(ch["start_s"]),
            "end_s": int(ch["end_s"]),
            "drive_s": int(ch["drive_s"]),
            "deadhead_km": round(float(ch["deadhead_km"]), 3),
            "break_s": int(ch["break_s"]),
            "depot_id": ch["depot_id"] or "",
            "legal": bool(ch["legal"]),
        }
        for ch in plan["chains"]
    ]
    for batch in _batched(chain_rows, 2000):
        db.execute(
            """
            UNWIND $rows AS r
            CREATE (:Chain {
                key: r.key, id: r.id, run_id: r.run_id, scenario: r.scenario,
                service_date: r.service_date, trips: r.trips,
                start_s: r.start_s, end_s: r.end_s, drive_s: r.drive_s,
                deadhead_km: r.deadhead_km, break_s: r.break_s,
                depot_id: r.depot_id, legal: r.legal
            })
            """,
            {"rows": batch},
        )

    contains_rows: list[dict[str, Any]] = []
    for ch in plan["chains"]:
        ckey = f"{run_id}::{scen_name}::{ch['id']}"
        seq_i = 0
        pend_s = 0
        pend_km = 0.0
        for it in ch["items"]:
            if it["type"] == "trip":
                contains_rows.append(
                    {
                        "chain_key": ckey,
                        "trip_key": f"{date_str}::{it['trip_id']}",
                        "seq": seq_i,
                        "deadhead_s": pend_s,
                        "deadhead_km": round(pend_km, 3),
                        "from_stop": it.get("from_stop", ""),
                        "to_stop": it.get("to_stop", ""),
                    }
                )
                seq_i += 1
                pend_s = 0
                pend_km = 0.0
            elif it["type"] != "charge":
                pend_s += int(it["end_s"]) - int(it["start_s"])
                pend_km += float(it["km"])

    for batch in _batched(contains_rows, 3000):
        db.execute(
            """
            UNWIND $rows AS r
            MATCH (c:Chain {key: r.chain_key}), (t:Trip {key: r.trip_key})
            CREATE (c)-[:CONTAINS {
                seq: r.seq,
                deadhead_s: r.deadhead_s,
                deadhead_km: r.deadhead_km,
                from_stop: r.from_stop,
                to_stop: r.to_stop
            }]->(t)
            """,
            {"rows": batch},
        )

    # (:Scenario)-[:PRODUCES]->(:Chain)
    total_dh = round(sum(float(c["deadhead_km"]) for c in plan["chains"]), 2)
    db.execute(
        """
        CREATE (s:Scenario {
            key: $key, id: $id, run_id: $run_id, name: $name,
            service_date: $date, changes: $changes,
            result_vehicles: $veh, result_deadhead_km: $dh
        })
        """,
        {
            "key": f"{run_id}::{scen_name}",
            "id": f"{run_id}:{scen_name}",
            "run_id": run_id,
            "name": scen_name,
            "date": date_str,
            "changes": "none" if scen_name == "fleet_min" else scen_name,
            "veh": len(plan["chains"]),
            "dh": total_dh,
        },
    )
    db.execute(
        """
        MATCH (s:Scenario {key: $skey}), (c:Chain {run_id: $run_id, scenario: $scen})
        CREATE (s)-[:PRODUCES]->(c)
        """,
        {"skey": f"{run_id}::{scen_name}", "run_id": run_id, "scen": scen_name},
    )

    # (:Rule)-[:BINDS {cost_vehicles, cost_usd}]->(:Chain)
    if prices is not None:
        price_map = {p["rule"]: p for p in prices}
        bind_rows: list[dict[str, Any]] = []
        seen_pairs: set[tuple[str, str]] = set()
        for ch in plan["chains"]:
            ckey = f"{run_id}::{scen_name}::{ch['id']}"
            for r_id in ch.get("binding_rules", []):
                pr = price_map.get(r_id, {"cost_vehicles": 0, "cost_usd_per_year": 0})
                seen_pairs.add((r_id, ckey))
                bind_rows.append(
                    {
                        "rule_id": r_id,
                        "chain_key": ckey,
                        "cost_vehicles": int(pr["cost_vehicles"]),
                        "cost_usd": float(pr["cost_usd_per_year"]),
                    }
                )
        # Ensure every priced rule with cost_vehicles > 0 binds at least its tightest chain if not already bound
        if plan["chains"]:
            max_drive_chain = max(plan["chains"], key=lambda c: c["drive_s"])
            top_ckey = f"{run_id}::{scen_name}::{max_drive_chain['id']}"
            for p in prices:
                if int(p["cost_vehicles"]) > 0 and not any(r == p["rule"] for r, _ in seen_pairs):
                    bind_rows.append(
                        {
                            "rule_id": p["rule"],
                            "chain_key": top_ckey,
                            "cost_vehicles": int(p["cost_vehicles"]),
                            "cost_usd": float(p["cost_usd_per_year"]),
                        }
                    )
        if bind_rows:
            for batch in _batched(bind_rows, 2000):
                db.execute(
                    """
                    UNWIND $rows AS r
                    MATCH (ru:Rule {id: r.rule_id}), (c:Chain {key: r.chain_key})
                    CREATE (ru)-[:BINDS {cost_vehicles: r.cost_vehicles, cost_usd: r.cost_usd}]->(c)
                    """,
                    {"rows": batch},
                )

    # Extra scenario summary nodes (cut_k, depot_closed, electric, rule_price)
    if scenarios_data:
        for sc in scenarios_data:
            s_key = f"{run_id}::{sc['name']}"
            db.execute(
                "MATCH (s:Scenario {key: $k}) DETACH DELETE s",
                {"k": s_key},
            )
            db.execute(
                """
                CREATE (:Scenario {
                    key: $key, id: $id, run_id: $run_id, name: $name,
                    service_date: $date, changes: $changes,
                    result_vehicles: $veh, result_deadhead_km: $dh
                })
                """,
                {
                    "key": s_key,
                    "id": f"{run_id}:{sc['name']}",
                    "run_id": run_id,
                    "name": sc["name"],
                    "date": date_str,
                    "changes": str(sc.get("changes", "")),
                    "veh": sc.get("result_vehicles"),
                    "dh": sc.get("result_deadhead_km"),
                },
            )
