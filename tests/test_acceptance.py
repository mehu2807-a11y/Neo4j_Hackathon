"""Full acceptance test suite T01..T16 (docs/MODEL-SPEC.md §14).

Running pytest on this file executes T01..T16 and writes results/tests/T01..T16.txt and summary.json.
"""

from __future__ import annotations

import copy
import csv
import io
import json
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import pandas as pd
import pytest

from fleetkit.bound import brute_force_concurrency, concurrency_sweep, lower_bound
from fleetkit.check import check_plan
from fleetkit.config import load_config, parse_gtfs_time
from fleetkit.flow import prepare_flow
from fleetkit.graph import load_day_from_store, open_store, persist_graph, persist_ingest, persist_solution
from fleetkit.ilp import exact_ilp_slice
from fleetkit.ingest import active_services, load_gtfs_zip
from fleetkit.metrics import plan_hash
from fleetkit.model import build_context
from fleetkit.optimize import optimize_chains
from fleetkit.pipeline import run_single_date
from fleetkit.repair import make_plan_dict, params_from_cfg, repair_all
from fleetkit.report import duty_sheet_csv, parse_duty_csv, report_markdown
from fleetkit.robust import simulate
from fleetkit.scenario import price_rules

MADISON_ZIP = Path("data/feeds/madison.zip")
KINGSTON_ZIP = Path("data/feeds/kingston.zip")
WEEKDAY = "2026-12-10"

REQUIRED_METRICS_KEYS = [
    "schema_version",
    "score_version",
    "run_id",
    "feed",
    "service_date",
    "day_type",
    "created_utc",
    "config_hash",
    "code_git_sha",
    "trips_total",
    "trips_expanded",
    "trips_covered",
    "chains",
    "vehicles_block_id",
    "vehicles_lb",
    "gap_pct",
    "vehicles_saved",
    "in_service_km",
    "deadhead_km",
    "deadhead_ratio",
    "empty_minutes",
    "rule_violations",
    "uncovered_trips",
    "max_chain_drive_s",
    "drive_balance_stdev",
    "spares_p95",
    "broken_chain_pct",
    "graph_s",
    "solve_s",
    "memory_mb",
    "ilp_slice_trips",
    "ilp_vehicles",
    "ilp_bound",
    "ilp_gap_pct",
    "plan_hash",
    "legal",
    "objective_J",
    "scenarios",
    "notes",
]


def _make_trap_zip(path: Path) -> Path:
    files = {
        "agency.txt": "agency_id,agency_name,agency_timezone\nSYN,Synthia Test,America/Toronto\n",
        "stops.txt": (
            "stop_id,stop_name,stop_lat,stop_lon\n"
            "S1,Central Hub,45.4900,-73.6000\n"
            "S1b,Central Hub,45.4904,-73.6000\n"
            "S2,North End,45.5400,-73.6000\n"
        ),
        "routes.txt": "route_id,route_short_name,route_type\nR1,1,3\nR2,2,3\n",
        "calendar.txt": (
            "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\n"
            "WK,1,1,1,1,1,0,0,20260101,20261231\n"
            "SA,0,0,0,0,0,1,0,20260101,20261231\n"
            "SU,0,0,0,0,0,0,1,20260101,20261231\n"
        ),
        "calendar_dates.txt": "service_id,date,exception_type\nWK,20260518,2\nSU,20260518,1\n",
        "trips.txt": (
            "trip_id,route_id,service_id,direction_id,block_id\n"
            "F_TMPL,R1,WK,0,B1\n"
            "LATE_WK,R2,WK,0,B2\n"
            "SAT_1,R2,SA,0,B3\n"
            "SUN_1,R2,SU,0,B4\n"
        ),
        "stop_times.txt": (
            "trip_id,arrival_time,departure_time,stop_id,stop_sequence\n"
            "F_TMPL,06:00:00,06:00:00,S1,1\n"
            "F_TMPL,06:30:00,06:30:00,S2,2\n"
            "LATE_WK,25:10:00,25:10:00,S2,1\n"
            "LATE_WK,25:40:00,25:40:00,S1b,2\n"
            "SAT_1,09:00:00,09:00:00,S1,1\n"
            "SAT_1,09:30:00,09:30:00,S2,2\n"
            "SUN_1,10:00:00,10:00:00,S1,1\n"
            "SUN_1,10:30:00,10:30:00,S2,2\n"
        ),
        "frequencies.txt": "trip_id,start_time,end_time,headway_secs,exact_times\nF_TMPL,07:00:00,10:00:00,900,1\n",
    }
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fn, body in files.items():
            zf.writestr(fn, body)
    return path


def _make_5000_trip_zip(path: Path) -> Path:
    """Create a deterministic ~5,100-trip GTFS zip by replicating Madison weekday trips with 3-min offsets."""
    with zipfile.ZipFile(MADISON_ZIP, "r") as zin:
        def read_rows(name: str) -> tuple[list[str], list[dict[str, str]]]:
            with zin.open(name) as fp:
                r = csv.DictReader(io.TextIOWrapper(fp, encoding="utf-8-sig"))
                return list(r.fieldnames or []), list(r)

        agency_bytes = zin.read("agency.txt")
        stops_bytes = zin.read("stops.txt")
        routes_bytes = zin.read("routes.txt")
        shapes_bytes = zin.read("shapes.txt")
        cal_cols, cal_rows = read_rows("calendar.txt")
        cald_cols, cald_rows = read_rows("calendar_dates.txt")
        trip_cols, trip_rows = read_rows("trips.txt")
        st_cols, st_rows = read_rows("stop_times.txt")

    svcs = set(active_services(pd.DataFrame(cal_rows), pd.DataFrame(cald_rows), WEEKDAY))
    wk_trips = [t for t in trip_rows if t["service_id"] in svcs]
    wk_ids = {t["trip_id"] for t in wk_trips}
    st_by_t: dict[str, list[dict[str, str]]] = {}
    for row in st_rows:
        if row["trip_id"] in wk_ids:
            st_by_t.setdefault(row["trip_id"], []).append(row)

    new_trips: list[list[str]] = []
    new_st: list[list[str]] = []
    # Replicate 3x (5,112 trips) across 3 shift copies
    from fleetkit.config import fmt_gtfs_time

    for copy_idx in range(3):
        shift = copy_idx * 180
        for t in wk_trips:
            rows = sorted(st_by_t[t["trip_id"]], key=lambda x: int(x["stop_sequence"]))
            if len(rows) < 2:
                continue
            ntid = f"{t['trip_id']}_c{copy_idx}"
            t_copy = dict(t)
            t_copy["trip_id"] = ntid
            new_trips.append([t_copy.get(c, "") for c in trip_cols])
            for r in (rows[0], rows[-1]):
                r_copy = dict(r)
                r_copy["trip_id"] = ntid
                dep = parse_gtfs_time(r["departure_time"] or r["arrival_time"]) + shift
                arr = parse_gtfs_time(r["arrival_time"] or r["departure_time"]) + shift
                r_copy["departure_time"] = fmt_gtfs_time(dep)
                r_copy["arrival_time"] = fmt_gtfs_time(arr)
                new_st.append([r_copy.get(c, "") for c in st_cols])

    def to_csv(cols: list[str], rows: list[list[str]]) -> str:
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(cols)
        w.writerows(rows)
        return buf.getvalue()

    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        zout.writestr("agency.txt", agency_bytes)
        zout.writestr("stops.txt", stops_bytes)
        zout.writestr("routes.txt", routes_bytes)
        zout.writestr("shapes.txt", shapes_bytes)
        zout.writestr("calendar.txt", to_csv(cal_cols, [[r.get(c, "") for c in cal_cols] for r in cal_rows]))
        zout.writestr("calendar_dates.txt", to_csv(cald_cols, [[r.get(c, "") for c in cald_cols] for r in cald_rows]))
        zout.writestr("trips.txt", to_csv(trip_cols, new_trips))
        zout.writestr("stop_times.txt", to_csv(st_cols, new_st))
    return path


@pytest.fixture(scope="module")
def suite_ctx(tmp_path_factory: pytest.TempPathFactory):
    tmp_dir = tmp_path_factory.mktemp("acceptance")
    cfg = load_config()
    data = load_gtfs_zip(MADISON_ZIP, WEEKDAY, cfg=cfg)
    ctx = build_context(data.feed_id, data.service_date, data.day_type, data.trips, data.stops, data.depots, cfg)
    store_path = tmp_dir / "madison.rl"
    db = open_store(store_path)
    try:
        persist_ingest(db, data, cfg=cfg)
        persist_graph(db, ctx, prepare_flow(ctx, cfg, cross_check=False).arcs)
    finally:
        db.close()

    run_dir = tmp_dir / "run_wk"
    bundle = run_single_date(
        store_path=store_path,
        date_str=WEEKDAY,
        cfg=cfg,
        out_dir=run_dir,
        run_id="t_madison_wk",
        ingest_info={
            "raw_active_trips": data.raw_active_trips,
            "frequency_templates": data.frequency_templates,
            "expanded_from_frequencies": data.expanded_from_frequencies,
            "expected_from_frequencies": data.expected_from_frequencies,
            "geometry_check": data.geometry_check,
        },
        persist_to_store=True,
    )
    return {
        "tmp": tmp_dir,
        "cfg": cfg,
        "data": data,
        "ctx": ctx,
        "store_path": store_path,
        "run_dir": run_dir,
        "bundle": bundle,
        "results": [],
    }


def _record(suite_ctx, tid: str, name: str, fn):
    print(f"[RUN] {tid}: {name}...", flush=True)
    t0 = time.perf_counter()
    passed, detail = fn()
    dt = round(time.perf_counter() - t0, 3)
    print(f"[{'PASS' if passed else 'FAIL'}] {tid} ({dt}s): {detail}", flush=True)
    suite_ctx["results"].append({"id": tid, "name": name, "pass": bool(passed), "detail": detail, "seconds": dt})
    assert passed, f"{tid} failed: {detail}"


def test_acceptance_suite_t01_to_t16(suite_ctx):
    cfg = suite_ctx["cfg"]
    data = suite_ctx["data"]
    ctx = suite_ctx["ctx"]
    plan = suite_ctx["bundle"]["plan"]
    chk = suite_ctx["bundle"]["check"]
    metrics = suite_ctx["bundle"]["metrics"]
    store_path = suite_ctx["store_path"]

    # T01: Trip count equals independent manual count after expansion
    def t01():
        with zipfile.ZipFile(MADISON_ZIP) as zf:
            with zf.open("calendar.txt") as fp:
                cal = pd.DataFrame(list(csv.DictReader(io.TextIOWrapper(fp, encoding="utf-8-sig"))))
            with zf.open("calendar_dates.txt") as fp:
                cald = pd.DataFrame(list(csv.DictReader(io.TextIOWrapper(fp, encoding="utf-8-sig"))))
            svcs = set(active_services(cal, cald, WEEKDAY))
            with zf.open("trips.txt") as fp:
                manual_n = sum(1 for t in csv.DictReader(io.TextIOWrapper(fp, encoding="utf-8-sig")) if t["service_id"] in svcs)
        db = open_store(store_path)
        try:
            in_store = list(db.execute("MATCH (t:Trip {service_date: $d}) RETURN count(t) AS n", {"d": WEEKDAY}))[0]["n"]
        finally:
            db.close()
        ok = manual_n == len(data.trips) == in_store
        return ok, f"manual={manual_n}, ingested={len(data.trips)}, store={in_store}"

    # T02: Coverage
    def t02():
        ok = chk["uncovered_trips"] == 0 and chk["duplicated_trips"] == 0
        return ok, f"uncovered={chk['uncovered_trips']}, duplicated={chk['duplicated_trips']}, chains={len(plan['chains'])}"

    # T03: Legality + planted violation caught
    def t03():
        bad = copy.deepcopy(plan)
        for it in bad["chains"][0]["items"]:
            if it["type"] == "trip":
                it["end_s"] += 40000
        planted_ok = check_plan(bad)["ok"]
        ok = chk["ok"] and (not planted_ok)
        return ok, f"violations={len(chk['violations'])}, planted_caught={not planted_ok}"

    # T04: Bound V >= LB and sweep == brute force on 200 trips
    def t04():
        b = lower_bound(plan)
        sub = plan["trips"][:200]
        sw = concurrency_sweep(sub)
        bf = brute_force_concurrency(sub)
        ok = len(plan["chains"]) >= b["lb"] and sw == bf
        return ok, f"V={len(plan['chains'])} >= LB={b['lb']}, 200-trip sweep={sw} == brute={bf}"

    # T05: Two solvers agree (reading arcs from Relate store)
    def t05():
        fs = prepare_flow(ctx, cfg, cross_check=True, store_path=store_path, allow_in_memory=False)
        ok = fs.cross_check is not None and fs.matching.chains == fs.cross_check.chains
        return ok, f"network_simplex={fs.matching.chains} (cost={fs.matching.cost_centi}), assignment={fs.cross_check.chains}"

    # T06: ILP slice gap <= 3%
    def t06():
        ok = float(metrics["ilp_gap_pct"]) <= 3.0
        return ok, f"slice={metrics['ilp_slice_trips']} trips, ilp_vehicles={metrics['ilp_vehicles']}, ilp_bound={metrics['ilp_bound']}, gap={metrics['ilp_gap_pct']}%"

    # T07: Determinism across Relate store retrieval & solve
    def t07():
        fs2 = prepare_flow(ctx, cfg, cross_check=False, store_path=store_path, allow_in_memory=False)
        P = params_from_cfg(cfg)
        rep2 = optimize_chains(ctx, P, fs2.chains, cfg, prebuilt_arcs=fs2.arcs)
        p2 = make_plan_dict(ctx, P, rep2, run_id="t07")
        r1 = simulate(plan, cfg)
        r2 = simulate(p2, cfg)
        ok = plan_hash(plan) == plan_hash(p2) and r1 == r2
        return ok, f"hash={plan_hash(plan)[:23]}, spares_p95={r1['spares_p95']} == {r2['spares_p95']}"

    # T08: Duty sheet CSV round trip
    def t08():
        csv_text = duty_sheet_csv(plan)
        back = parse_duty_csv(csv_text)
        ok = len(back) == len(plan["chains"]) and all(back[c["id"]] == c["trip_ids"] for c in plan["chains"])
        return ok, f"{len(back)} chains round-tripped cleanly via CSV"

    # T09: Frequency trap
    def t09():
        tz = _make_trap_zip(suite_ctx["tmp"] / "trap.zip")
        wk = load_gtfs_zip(tz, "2026-03-02", cfg=cfg)
        ok = wk.frequency_templates == 1 and wk.expanded_from_frequencies == 12 and wk.expected_from_frequencies == 12
        return ok, f"templates={wk.frequency_templates}, expanded={wk.expanded_from_frequencies}, expected={wk.expected_from_frequencies}"

    # T10: Midnight trips 25:10 + calendar_dates exception
    def t10():
        tz = suite_ctx["tmp"] / "trap.zip"
        if not tz.exists():
            _make_trap_zip(tz)
        secs = parse_gtfs_time("25:10:00")
        wk = load_gtfs_zip(tz, "2026-03-02", cfg=cfg)
        sat = load_gtfs_zip(tz, "2026-03-07", cfg=cfg)
        hol = load_gtfs_zip(tz, "2026-05-18", cfg=cfg)
        has_late = any(t.id == "LATE_WK" and t.start_s == 90600 for t in wk.trips)
        sat_no_wk = not any(t.service_id == "WK" for t in sat.trips)
        hol_su = [t.id for t in hol.trips] == ["SUN_1"]
        ok = secs == 90600 and has_late and sat_no_wk and hol_su
        return ok, f"25:10:00={secs}s, late_in_wk={has_late}, sat_clean={sat_no_wk}, holiday_exception_su={hol_su}"

    # T11: Depot rule
    def t11():
        bad = [c for c in plan["chains"] if c["items"][0]["type"] != "pullout" or c["items"][-1]["type"] != "pullin" or not c["depot_id"]]
        ok = len(bad) == 0 and "R2" not in chk["per_rule"] and "R8" not in chk["per_rule"]
        return ok, f"{len(plan['chains']) - len(bad)}/{len(plan['chains'])} chains start/end at own depot"

    # T12: Break & driving limit rules
    def t12():
        max_d = max(c["drive_s"] for c in plan["chains"])
        ok = "R3" not in chk["per_rule"] and "R4" not in chk["per_rule"] and "R5" not in chk["per_rule"] and max_d <= cfg["rules"]["max_drive_day_s"]
        return ok, f"R3/R4/R5 violations=0, max_drive_s={max_d}/{cfg['rules']['max_drive_day_s']}"

    # T13: Speed (~5,000 trips in < 300s)
    def t13():
        t_start = time.perf_counter()
        z5k = _make_5000_trip_zip(suite_ctx["tmp"] / "madison_5k.zip")
        d5k = load_gtfs_zip(z5k, WEEKDAY, cfg=cfg)
        c5k = build_context(d5k.feed_id, d5k.service_date, d5k.day_type, d5k.trips, d5k.stops, d5k.depots, cfg)
        fs5k = prepare_flow(c5k, cfg, cross_check=False)
        P = params_from_cfg(cfg)
        r5k = repair_all(c5k, P, fs5k.chains, policy=str(cfg["model"]["repair_policy"]))
        p5k = make_plan_dict(c5k, P, r5k, run_id="t13_5k")
        c_res = check_plan(p5k)
        elapsed = round(time.perf_counter() - t_start, 2)
        ok = len(d5k.trips) >= 4500 and elapsed < 300.0 and c_res["ok"]
        return ok, f"trips={len(d5k.trips)}, chains={len(p5k['chains'])}, elapsed={elapsed}s (<300s), legal={c_res['ok']}"

    # T14: Rule price stable across 3 runs using Relate-retrieved arcs
    def t14():
        fs = prepare_flow(ctx, cfg, cross_check=False, store_path=store_path, allow_in_memory=False)
        r1 = price_rules(ctx, fs.chains, cfg, plan, prebuilt_arcs=fs.arcs)
        r2 = price_rules(ctx, fs.chains, cfg, plan, prebuilt_arcs=fs.arcs)
        r3 = price_rules(ctx, fs.chains, cfg, plan, prebuilt_arcs=fs.arcs)
        ok = r1 == r2 == r3
        return ok, f"prices={json.dumps([{k: x[k] for k in ('rule', 'cost_vehicles')} for x in r1])}"

    # T15: Store reopen in a brand new subprocess opens .rl with identical counts and Cypher query results
    def t15():
        probe = (
            "import relate, pathlib; "
            f"db = relate.connect(r'{store_path}'); "
            "t = list(db.execute('MATCH (t:Trip) RETURN count(t) AS n'))[0]['n']; "
            "c = list(db.execute(\"MATCH (c:Chain {scenario: 'fleet_min'}) RETURN count(c) AS n\"))[0]['n']; "
            "q = pathlib.Path('cypher/coverage.cypher').read_text(); "
            "cov = [r.to_dict() for r in db.execute(q)]; "
            "db.close(); "
            "import json; print(json.dumps({'trips': t, 'chains': c, 'cov': cov}))"
        )
        out = subprocess.check_output([sys.executable, "-c", probe], text=True).strip()
        parsed = json.loads(out)
        ok = (
            parsed["trips"] == len(data.trips)
            and parsed["chains"] == len(plan["chains"])
            and parsed["cov"][0]["uncovered_trips"] == 0
        )
        return ok, f"reopened subprocess: trips={parsed['trips']}, chains={parsed['chains']}, coverage_uncovered={parsed['cov'][0]['uncovered_trips']}"

    # T16: Report and metrics schema complete, zero nulls/bad tokens
    def t16():
        missing = [
            k for k in REQUIRED_METRICS_KEYS
            if k not in metrics or (metrics[k] is None and k not in ("vehicles_block_id", "vehicles_saved"))
        ]
        md = report_markdown(metrics)
        bad_tokens = any(tok in md for tok in ("None", "NaN", "undefined", "[object"))
        ok = len(missing) == 0 and not bad_tokens and len(md) > 1000
        return ok, f"missing_keys={missing or 'none'}, report_chars={len(md)}, bad_tokens={bad_tokens}"

    tests = [
        ("T01", "Trip count equals independent manual count", t01),
        ("T02", "Every trip in exactly one chain", t02),
        ("T03", "Checker reports 0 violations and catches planted fault", t03),
        ("T04", "V >= LB and sweep equals brute force on 200 trips", t04),
        ("T05", "Flow and assignment solvers give same chain count", t05),
        ("T06", "Exact OR-Tools ILP slice gap under 3 percent", t06),
        ("T07", "Determinism: identical hash and simulation on rerun", t07),
        ("T08", "Duty sheet CSV round trip", t08),
        ("T09", "Frequency trap expansion count correct", t09),
        ("T10", "Midnight trips (25:10) and calendar exceptions", t10),
        ("T11", "Depot rule R2/R8 on every chain", t11),
        ("T12", "Break and daily driving limit rules R3/R4/R5", t12),
        ("T13", "Speed: ~5,000 trips under 300 s", t13),
        ("T14", "Rule price stability across 3 runs", t14),
        ("T15", "New process reopens .rl store with equal counts", t15),
        ("T16", "Report and metrics schema complete with no nulls", t16),
    ]

    try:
        for tid, name, fn in tests:
            _record(suite_ctx, tid, name, fn)
    finally:
        out_dir = Path("results/tests")
        out_dir.mkdir(parents=True, exist_ok=True)
        for r in suite_ctx["results"]:
            (out_dir / f"{r['id']}.txt").write_text(
                f"{r['id']} {'PASS' if r['pass'] else 'FAIL'} {r['name']}\n{r['detail']}\n({r['seconds']:.2f} s)\n",
                encoding="utf-8",
            )
        passed_n = sum(1 for r in suite_ctx["results"] if r["pass"])
        summary = {"passed": passed_n, "total": len(suite_ctx["results"]), "results": suite_ctx["results"]}
        (out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
