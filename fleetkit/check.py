"""Standalone plan legality checker (MODEL-SPEC P4).

Must NOT import any solver, model, flow, repair, or ingest modules.
Reads plan.json / plan dict only and reports every violation with its rule ID.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

import yaml

_EARTH_R_KM = 6371.0088


def _haversine_km(a: list[float] | tuple[float, float], b: list[float] | tuple[float, float]) -> float:
    r = math.pi / 180.0
    dlat = (b[0] - a[0]) * r
    dlon = (b[1] - a[1]) * r
    x = math.sin(dlat / 2.0) ** 2 + math.cos(a[0] * r) * math.cos(b[0] * r) * math.sin(dlon / 2.0) ** 2
    return 2.0 * _EARTH_R_KM * math.asin(min(1.0, math.sqrt(max(0.0, x))))


def check_plan(plan: dict[str, Any], *, expected_rules: dict[str, Any] | None = None) -> dict[str, Any]:
    """Verify R1 through R12 directly from plan.json items and parameters, plus optional locked rule checks."""
    params = plan["params"]
    min_layover_s = int(params["min_layover_s"])
    transfer_stop_s = int(params["transfer_stop_s"])
    max_drive_before_break_s = int(params["max_drive_before_break_s"])
    break_len_s = int(params["break_len_s"])
    max_drive_day_s = int(params["max_drive_day_s"])
    require_depot = bool(params["require_depot"])
    require_same_depot = bool(params["require_same_depot"])
    range_km = float(params["range_km"])
    speed_kmh = float(params["speed_kmh"])
    time_factor = float(params["time_factor"])
    charge_s = int(params.get("charge_s", 0))
    # R10-R12 (model_version 2). Older plans without these keys are checked with them off.
    recovery_s = int(params.get("recovery_s", 0))
    max_spread_s = int(params.get("max_spread_s", 0))
    bw_start = int(params.get("break_window_start_s", 0))
    bw_len = int(params.get("break_window_len_s", 0))

    violations: list[dict[str, Any]] = []

    def add_v(rule: str, chain_id: int, detail: str) -> None:
        violations.append({"rule": rule, "chain": chain_id, "detail": detail})

    if expected_rules is not None:
        rule_pairs = (
            ("min_layover_s", "min_layover_s", int),
            ("transfer_stop_s", "transfer_stop_s", int),
            ("max_drive_before_break_s", "max_drive_before_break_s", int),
            ("break_len_s", "break_len_s", int),
            ("max_drive_day_s", "max_drive_day_s", int),
            ("require_same_depot", "require_same_depot", bool),
            ("recovery_s", "recovery_s", int),
            ("max_spread_s", "max_spread_s", int),
            ("break_window_start_s", "break_window_start_s", int),
            ("break_window_len_s", "break_window_len_s", int),
        )
        for pk, rk, cast in rule_pairs:
            if rk in expected_rules and expected_rules[rk] is not None:
                exp_val = cast(expected_rules[rk])
                if params.get(pk) is None:
                    add_v("R0", 0, f"plan.params['{pk}'] missing; config rule '{rk}'={exp_val!r}")
                    continue
                got_val = cast(params.get(pk))
                if got_val != exp_val:
                    add_v("R0", 0, f"plan.params['{pk}']={got_val!r} differs from config rule '{rk}'={exp_val!r}")
        rk_dep = "require_depot" if "require_depot" in expected_rules else "require_depot_start_end"
        if rk_dep in expected_rules and expected_rules[rk_dep] is not None:
            exp_dep = bool(expected_rules[rk_dep])
            got_dep = bool(params.get("require_depot"))
            if got_dep != exp_dep:
                add_v("R0", 0, f"plan.params['require_depot']={got_dep!r} differs from config rule '{rk_dep}'={exp_dep!r}")
        rk_rng = "vehicle_range_km" if "vehicle_range_km" in expected_rules else "range_km"
        if rk_rng in expected_rules and expected_rules[rk_rng] is not None and charge_s == 0:
            exp_r = float(expected_rules[rk_rng])
            if abs(range_km - exp_r) > 1e-6:
                add_v("R0", 0, f"plan.params['range_km']={range_km} differs from config rule '{rk_rng}'={exp_r}")

    # R1: every non-dropped trip in exactly one chain
    trip_by_id = {t["id"]: t for t in plan["trips"]}
    dropped = set(plan.get("dropped_trip_ids", []))
    counts: dict[str, int] = {}
    for ch in plan["chains"]:
        for tid in ch["trip_ids"]:
            counts[tid] = counts.get(tid, 0) + 1

    uncovered = 0
    duplicated = 0
    for tid in sorted(trip_by_id):
        n = counts.get(tid, 0)
        if tid in dropped:
            if n > 0:
                duplicated += 1
                add_v("R1", 0, f"dropped trip {tid} still appears in {n} chain(s)")
        elif n == 0:
            uncovered += 1
            add_v("R1", 0, f"trip {tid} is in no chain")
        elif n > 1:
            duplicated += 1
            add_v("R1", 0, f"trip {tid} appears in {n} chains")

    for tid in sorted(counts):
        if tid not in trip_by_id:
            add_v("R1", 0, f"chain contains unknown trip {tid}")

    depot_by_id = {d["id"]: d for d in plan.get("depots", [])}

    for ch in plan["chains"]:
        cid = int(ch["id"])
        items = ch.get("items", [])
        if not items:
            add_v("R2", cid, "empty chain")
            continue

        trip_items = [x for x in items if x["type"] == "trip"]
        if [x.get("trip_id") for x in trip_items] != ch["trip_ids"]:
            add_v("R1", cid, "items trip sequence does not match chain.trip_ids")

        for ti in trip_items:
            ref = trip_by_id.get(ti.get("trip_id", ""))
            if ref and (int(ref["start_s"]) != int(ti["start_s"]) or int(ref["end_s"]) != int(ti["end_s"])):
                add_v("R6", cid, f"trip {ti['trip_id']} times differ from plan trips")

        # R2, R8, R9: depot start/end and single-depot consistency
        if require_depot:
            if items[0]["type"] != "pullout":
                add_v("R2", cid, "chain does not start at a depot pullout")
            if items[-1]["type"] != "pullin":
                add_v("R2", cid, "chain does not end at a depot pullin")
            for leg in (items[0], items[-1]):
                if leg["type"] not in ("pullout", "pullin"):
                    continue
                did = leg.get("depot_id")
                dep = depot_by_id.get(did) if did else None
                if dep is None:
                    add_v("R2", cid, f"depot leg references unknown depot {did!r}")
                else:
                    pt = leg["from"] if leg["type"] == "pullout" else leg["to"]
                    if _haversine_km(pt, [dep["lat"], dep["lon"]]) > 0.05:
                        add_v("R2", cid, f"depot leg does not touch depot {did}")
            if int(items[0]["start_s"]) < 0:
                add_v("R2", cid, f"pullout starts before day start ({items[0]['start_s']}s)")

        if require_same_depot:
            dep_ids = {x.get("depot_id") for x in items if x.get("depot_id")}
            if len(dep_ids) > 1:
                add_v("R8", cid, f"chain touches multiple depots ({sorted(dep_ids)})")
                add_v("R9", cid, "chain moves vehicle between two depots")

        # Continuity, deadhead model, R6 layover
        prev_end = -10**9
        prev_loc: list[float] | None = None
        last_trip: dict[str, Any] | None = None
        between: list[dict[str, Any]] = []

        for x in items:
            xs = int(x["start_s"])
            xe = int(x["end_s"])
            if xs < prev_end:
                add_v("R6", cid, f"item at {xs}s starts before previous ends ({prev_end}s)")
            if xe < xs:
                add_v("R6", cid, "item has negative duration")
            if prev_loc is not None and _haversine_km(prev_loc, x["from"]) > 0.05:
                add_v("R6", cid, f"spatial jump of {_haversine_km(prev_loc, x['from']):.2f} km between items")

            xtype = x["type"]
            if xtype in ("pullout", "deadhead", "pullin"):
                d_km = _haversine_km(x["from"], x["to"])
                if x.get("same_name") and d_km <= 0.5:
                    expected_s = transfer_stop_s
                elif d_km < 1e-6:
                    expected_s = 0
                else:
                    expected_s = int(math.ceil((time_factor * d_km / speed_kmh) * 3600.0))
                if (xe - xs) < expected_s - 1:
                    add_v("R6", cid, f"empty leg {xe - xs}s < expected {expected_s}s")
                if float(x["km"]) < d_km * 0.999 - 1e-6:
                    add_v("R6", cid, f"empty leg km {x['km']:.3f} < straight-line {d_km:.3f}")
            elif xtype == "charge":
                if (xe - xs) < charge_s:
                    add_v("R7", cid, f"charge window {xe - xs}s < required {charge_s}s")

            if xtype == "trip":
                if last_trip is not None:
                    last_move_end = between[-1]["end_s"] if between else last_trip["end_s"]
                    if xs - int(last_move_end) < min_layover_s:
                        add_v("R6", cid, f"layover {xs - int(last_move_end)}s < {min_layover_s}s before trip {x.get('trip_id')}")
                    elif xs - int(last_move_end) < min_layover_s + recovery_s:
                        add_v(
                            "R11",
                            cid,
                            f"recovery {xs - int(last_move_end) - min_layover_s}s < {recovery_s}s before trip {x.get('trip_id')}",
                        )
                last_trip = x
                between = []
            elif last_trip is not None and xtype != "pullin":
                between.append(x)

            prev_end = xe
            prev_loc = x["to"]

        # R3, R4, R5, R7: break driving, day driving, range
        since_break = 0
        day_drive = 0
        km_since_charge = 0.0
        last_drive_end: int | None = None
        max_short_idle = 0
        r3_flagged = False
        r7_flagged = False

        idle_spans: list[tuple[int, int]] = []
        for x in items:
            if x["type"] == "charge":
                km_since_charge = 0.0
                # Charging at depot also counts as stationary idle time for driver break if >= break_len_s
                continue
            xs = int(x["start_s"])
            xe = int(x["end_s"])
            if last_drive_end is not None:
                idle = xs - last_drive_end
                if idle > 0:
                    idle_spans.append((last_drive_end, xs))
                if idle >= break_len_s:
                    since_break = 0
                    max_short_idle = 0
                elif idle > max_short_idle:
                    max_short_idle = idle
            dur = xe - xs
            since_break += dur
            day_drive += dur
            km_since_charge += float(x["km"])
            if since_break > max_drive_before_break_s and not r3_flagged:
                r3_flagged = True
                rule_id = "R4" if max_short_idle > 0 else "R3"
                add_v(
                    rule_id,
                    cid,
                    f"{since_break}s driving exceeds {max_drive_before_break_s}s without a {break_len_s}s break (longest pause {max_short_idle}s)",
                )
            if km_since_charge > range_km + 1e-6 and not r7_flagged:
                r7_flagged = True
                add_v("R7", cid, f"{km_since_charge:.2f} km exceeds vehicle range {range_km:.1f} km")
            last_drive_end = xe

        if day_drive > max_drive_day_s:
            add_v("R5", cid, f"daily driving {day_drive}s > limit {max_drive_day_s}s")

        # R10: duty spread from first item start (pullout) to last item end (pullin)
        d_start = int(items[0]["start_s"])
        d_end = int(items[-1]["end_s"])
        if max_spread_s > 0 and d_end - d_start > max_spread_s:
            add_v("R10", cid, f"spread {d_end - d_start}s > limit {max_spread_s}s")

        # R12: a duty spanning the whole meal window needs a >= break_len_s idle period inside it
        if bw_len > 0 and d_start <= bw_start and d_end >= bw_start + bw_len:
            bw_end = bw_start + bw_len
            if not any(min(b, bw_end) - max(a, bw_start) >= break_len_s for a, b in idle_spans):
                add_v("R12", cid, f"no {break_len_s}s break inside window {bw_start}-{bw_end}s")

    per_rule: dict[str, int] = {}
    for v in violations:
        per_rule[v["rule"]] = per_rule.get(v["rule"], 0) + 1
    bad_chains = len({v["chain"] for v in violations if v["chain"] > 0})
    n_chains = len(plan["chains"])

    return {
        "ok": len(violations) == 0,
        "chains": n_chains,
        "violations": violations,
        "per_rule": dict(sorted(per_rule.items())),
        "violating_chains": bad_chains,
        "uncovered_trips": uncovered,
        "duplicated_trips": duplicated,
        "violations_per_chain": round(len(violations) / n_chains, 4) if n_chains else 0.0,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="fleetkit-check", description="Standalone plan legality checker")
    parser.add_argument("--plan", required=True, help="Path to plan.json")
    parser.add_argument("--config", required=False, default=None, help="Optional config.yaml to lock expected rules")
    parser.add_argument("--out", required=True, help="Path to write check.json")
    args = parser.parse_args(argv)

    plan_path = Path(args.plan)
    if not plan_path.exists():
        print(f"ERROR: plan file not found: {plan_path}", file=sys.stderr)
        return 3
    expected_rules: dict[str, Any] | None = None
    if args.config:
        cfg_path = Path(args.config)
        if not cfg_path.exists():
            print(f"ERROR: config file not found: {cfg_path}", file=sys.stderr)
            return 3
        cfg_raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
        expected_rules = dict(cfg_raw.get("rules") or {})
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    res = check_plan(plan, expected_rules=expected_rules)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(res, indent=2), encoding="utf-8")
    return 0 if res["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
