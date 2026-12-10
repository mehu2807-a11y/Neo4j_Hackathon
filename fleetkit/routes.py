"""Convert suggested corridors to candidate GTFS-style trips and guard add-to-plan."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from fleetkit.check import check_plan
from fleetkit.config import DEFAULT_CONFIG, load_config
from fleetkit.coverage import compute_coverage
from fleetkit.flow import prepare_flow
from fleetkit.graph import load_day_from_store, open_store
from fleetkit.ingest import Stop, Trip
from fleetkit.model import build_context
from fleetkit.optimize import optimize_chains
from fleetkit.repair import make_plan_dict, params_from_cfg


def corridors_to_trips(
    corridors: list[dict[str, Any]],
    *,
    headway_min: float = 15.0,
    speed_kmh: float = 20.0,
    service_start_s: int = 6 * 3600,
    service_end_s: int = 21 * 3600,
    existing_stops: list[Stop] | None = None,
) -> tuple[list[Stop], list[Trip]]:
    """Build synthetic outbound/inbound stops and integer-second headway trips for corridors."""
    stops_out: list[Stop] = list(existing_stops or [])
    existing_ids = {s.id for s in stops_out}
    trips_out: list[Trip] = []
    hw_s = max(60, int(round(float(headway_min) * 60.0)))

    for c_idx, c in enumerate(corridors, start=1):
        c_stops = c.get("stops") or []
        if len(c_stops) < 2:
            continue
        length_km = float(c.get("length_km") or 5.0)
        run_s = max(300, int(round(length_km / max(float(speed_kmh), 1e-6) * 3600.0)))
        s_start = c_stops[0]
        s_end = c_stops[-1]
        cid = str(c.get("corridor_id") or c.get("id") or f"C{c_idx}")
        sid_a = f"SUG_{cid}_A"
        sid_b = f"SUG_{cid}_B"
        if sid_a not in existing_ids:
            stops_out.append(Stop(id=sid_a, name=str(c.get("start_stop_name") or sid_a), lat=float(s_start["lat"]), lon=float(s_start["lon"])))
            existing_ids.add(sid_a)
        if sid_b not in existing_ids:
            stops_out.append(Stop(id=sid_b, name=str(c.get("end_stop_name") or sid_b), lat=float(s_end["lat"]), lon=float(s_end["lon"])))
            existing_ids.add(sid_b)

        route_id = f"NEW_{cid}"
        k = 0
        t0 = int(service_start_s)
        while t0 <= int(service_end_s):
            trips_out.append(
                Trip(
                    id=f"SUG_{cid}_OUT_{k}",
                    route_id=route_id,
                    dir=0,
                    start_s=t0,
                    end_s=t0 + run_s,
                    start_stop=sid_a,
                    end_stop=sid_b,
                    km=round(length_km, 3),
                    block_id=None,
                    service_id=f"SUG_SVC_{cid}",
                    seq=0,
                    rider_weight=float(c.get("gain") or 10.0) / max(1, (service_end_s - service_start_s) // hw_s),
                )
            )
            trips_out.append(
                Trip(
                    id=f"SUG_{cid}_IN_{k}",
                    route_id=route_id,
                    dir=1,
                    start_s=t0,
                    end_s=t0 + run_s,
                    start_stop=sid_b,
                    end_stop=sid_a,
                    km=round(length_km, 3),
                    block_id=None,
                    service_id=f"SUG_SVC_{cid}",
                    seq=0,
                    rider_weight=float(c.get("gain") or 10.0) / max(1, (service_end_s - service_start_s) // hw_s),
                )
            )
            k += 1
            t0 += hw_s

    trips_out.sort(key=lambda t: (t.start_s, t.end_s, t.id))
    return stops_out, trips_out


def add_corridors_to_plan(
    *,
    loaded: dict[str, Any],
    base_plan: dict[str, Any] | None,
    coverage_res: dict[str, Any],
    cfg: dict[str, Any] | None = None,
    out_dir: str | Path | None = None,
    run_id: str = "with_routes",
) -> dict[str, Any]:
    """Guarded add-to-plan: solve combined trips without modifying the base plan."""
    cfg_use = cfg or DEFAULT_CONFIG
    corridors = coverage_res.get("corridors") or []
    old_v = len(base_plan["chains"]) if base_plan and "chains" in base_plan else None
    if not corridors:
        return {
            "ok": False,
            "error": "No corridors selected to add to the plan.",
            "old_vehicles": old_v,
            "new_vehicles": old_v,
            "vehicles_delta": 0,
            "kept_as_scenario": True,
        }

    params = coverage_res.get("params") or {}
    headway_min = float(params.get("headway_min", 15.0))
    speed_kmh = float(params.get("speed_kmh", 20.0))

    base_stops: list[Stop] = list(loaded["stops"])
    base_trips: list[Trip] = list(loaded["trips"])
    depots = list(loaded["depots"])
    feed_id = str(loaded["feed"]["id"])
    service_date = str(loaded["day"]["date"])
    day_type = str(loaded["day"]["day_type"])

    comb_stops, new_trips = corridors_to_trips(
        corridors,
        headway_min=headway_min,
        speed_kmh=speed_kmh,
        existing_stops=base_stops,
    )
    all_trips = sorted(base_trips + new_trips, key=lambda t: (t.start_s, t.end_s, t.id))
    for i, t in enumerate(all_trips):
        t.seq = i

    try:
        ctx = build_context(feed_id, service_date, day_type, all_trips, comb_stops, depots, cfg_use)
        fs = prepare_flow(ctx, cfg_use, cross_check=False)
        P = params_from_cfg(cfg_use)
        rep = optimize_chains(ctx, P, fs.chains, cfg_use, budget_s=10.0)
        sc_plan = make_plan_dict(ctx, P, rep, run_id=f"{run_id}_with_routes", scenario="with_new_routes")
        chk = check_plan(sc_plan)
        if not chk["ok"]:
            raise ValueError(
                f"Combined plan failed legality checks with {len(chk['violations'])} violations."
            )
    except Exception as exc:
        err_payload = {
            "ok": False,
            "error": str(exc),
            "old_vehicles": old_v,
            "new_vehicles": None,
            "vehicles_delta": None,
            "added_trips": len(new_trips),
            "kept_as_scenario": True,
        }
        if out_dir:
            p_out = Path(out_dir)
            p_out.mkdir(parents=True, exist_ok=True)
            (p_out / "scenario_with_routes.json").write_text(json.dumps(err_payload, indent=2), encoding="utf-8")
        return err_payload

    new_v = len(sc_plan["chains"])
    res = {
        "ok": True,
        "old_vehicles": old_v,
        "new_vehicles": new_v,
        "vehicles_delta": (new_v - old_v) if old_v is not None else None,
        "added_trips": len(new_trips),
        "added_corridors": len(corridors),
        "estimated_corridor_vehicles": sum(int(c["vehicles"]) for c in corridors),
        "legal": True,
        "kept_as_scenario": True,
        "plan": sc_plan,
    }
    if out_dir:
        p_out = Path(out_dir)
        p_out.mkdir(parents=True, exist_ok=True)
        # Keep separate scenario_with_routes outputs so base plan.json is never overwritten
        (p_out / "plan_with_routes.json").write_text(json.dumps(sc_plan, indent=2), encoding="utf-8")
        summary = {k: v for k, v in res.items() if k != "plan"}
        (p_out / "scenario_with_routes.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return res


def run_routes_cli(
    coverage_dir: str | Path,
    *,
    budget_vehicles: int = 5,
    max_routes: int = 3,
    headway_min: float = 15.0,
    speed_kmh: float = 20.0,
    cfg_path: str | Path | None = None,
    out_dir: str | Path,
) -> dict[str, Any]:
    """CLI entrypoint for `fleetkit routes`: compute/reselect corridors & convert to trips."""
    c_dir = Path(coverage_dir)
    cov_file = c_dir / "coverage.json"
    if not cov_file.exists():
        raise FileNotFoundError(f"coverage.json not found in {c_dir}; run `fleetkit coverage` first.")
    cov_data = json.loads(cov_file.read_text(encoding="utf-8"))
    meta = cov_data.get("meta") or {}
    store_path = meta.get("store_path")
    service_date = meta.get("service_date")
    demand_spec = meta.get("demand_spec")
    feed_path = meta.get("feed_path")
    cfg = load_config(cfg_path) if cfg_path else load_config()

    if store_path and Path(store_path).exists():
        db = open_store(store_path)
        try:
            loaded = load_day_from_store(db, service_date)
        finally:
            db.close()
        cov_res = compute_coverage(
            loaded["stops"],
            loaded["trips"],
            demand_spec=demand_spec,
            feed_path=feed_path,
            service_date=loaded["day"]["date"],
            walk_radius_m=float(cov_data.get("params", {}).get("walk_radius_m", 400)),
            stop_spacing_m=float(cov_data.get("params", {}).get("stop_spacing_m", 400)),
            budget_vehicles=int(budget_vehicles),
            max_routes=int(max_routes),
            headway_min=float(headway_min),
            speed_kmh=float(speed_kmh),
            cfg=cfg,
        )
        corridors = cov_res["corridors"]
        comb_stops, new_trips = corridors_to_trips(
            corridors,
            headway_min=headway_min,
            speed_kmh=speed_kmh,
            existing_stops=loaded["stops"],
        )
    else:
        cov_res = cov_data
        corridors = cov_res.get("corridors") or []
        comb_stops, new_trips = corridors_to_trips(corridors, headway_min=headway_min, speed_kmh=speed_kmh)

    p_out = Path(out_dir)
    p_out.mkdir(parents=True, exist_ok=True)
    routes_payload = {
        "coverage": cov_res["coverage"],
        "routes": cov_res["routes"],
        "corridors": corridors,
        "generated_trips": len(new_trips),
        "generated_stops": len(comb_stops),
        "trips_preview": [
            {
                "id": t.id,
                "route_id": t.route_id,
                "dir": t.dir,
                "start_s": t.start_s,
                "end_s": t.end_s,
                "km": t.km,
            }
            for t in new_trips[:50]
        ],
    }
    (p_out / "routes.json").write_text(json.dumps(routes_payload, indent=2), encoding="utf-8")
    return routes_payload
