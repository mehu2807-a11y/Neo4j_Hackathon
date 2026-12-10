"""Phase P1 tests: T01 (trip count), T09 (frequency trap), T10 (midnight trips & calendar), and idempotent ingest."""

from __future__ import annotations

import csv
import io
import zipfile
from pathlib import Path

from fleetkit.config import load_config, parse_gtfs_time
from fleetkit.graph import load_day_from_store, open_store, persist_ingest
from fleetkit.ingest import active_services, load_gtfs_zip

MADISON_ZIP = Path("data/feeds/madison.zip")


def _make_trap_gtfs_zip(path: Path) -> Path:
    """Create a deterministic synthetic GTFS zip exercising frequencies.txt, 25:10, and calendar_dates exceptions."""
    files = {
        "agency.txt": "agency_id,agency_name,agency_timezone\nSYN,Synthia Test,America/Toronto\n",
        "stops.txt": (
            "stop_id,stop_name,stop_lat,stop_lon\n"
            "S1,Central Hub,45.4900,-73.6000\n"
            "S1b,Central Hub,45.4904,-73.6000\n"
            "S2,North End,45.5400,-73.6000\n"
        ),
        "routes.txt": (
            "route_id,route_short_name,route_type\n"
            "R1,1,3\n"
            "R2,2,3\n"
        ),
        "calendar.txt": (
            "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\n"
            "WK,1,1,1,1,1,0,0,20260101,20261231\n"
            "SA,0,0,0,0,0,1,0,20260101,20261231\n"
            "SU,0,0,0,0,0,0,1,20260101,20261231\n"
        ),
        "calendar_dates.txt": (
            "service_id,date,exception_type\n"
            "WK,20260518,2\n"
            "SU,20260518,1\n"
        ),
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
        "frequencies.txt": (
            "trip_id,start_time,end_time,headway_secs,exact_times\n"
            "F_TMPL,07:00:00,10:00:00,900,1\n"
        ),
    }
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fn, body in files.items():
            zf.writestr(fn, body)
    return path


def test_t01_real_feed_trip_count_and_idempotent_store(tmp_path: Path):
    cfg = load_config()
    date_str = "2026-12-10"
    data = load_gtfs_zip(MADISON_ZIP, date_str, cfg=cfg)

    # Independent manual count directly from zip CSVs
    with zipfile.ZipFile(MADISON_ZIP) as zf:
        def rc(name):
            with zf.open(name) as fp:
                return list(csv.DictReader(io.TextIOWrapper(fp, encoding="utf-8-sig")))
        import pandas as pd
        cal = pd.DataFrame(rc("calendar.txt"))
        cald = pd.DataFrame(rc("calendar_dates.txt"))
        svcs = set(active_services(cal, cald, date_str))
        manual_trips = [t for t in rc("trips.txt") if t["service_id"] in svcs]

    assert len(data.trips) == len(manual_trips) == 1704

    store_path = tmp_path / "madison.rl"
    db = open_store(store_path)
    try:
        persist_ingest(db, data, cfg=cfg)
        # Run a second time to verify idempotency (no duplicate nodes)
        persist_ingest(db, data, cfg=cfg)
        loaded = load_day_from_store(db, date_str)
        cnt_trips = list(db.execute("MATCH (t:Trip {service_date: $d}) RETURN count(t) AS n", {"d": date_str}))[0]["n"]
        cnt_stops = list(db.execute("MATCH (s:Stop) RETURN count(s) AS n"))[0]["n"]
        assert cnt_trips == len(data.trips) == 1704
        assert len(loaded["trips"]) == 1704
        assert cnt_stops == len(data.stops)
    finally:
        db.close()


def test_t09_frequency_expansion_and_t10_midnight_calendar(tmp_path: Path):
    zip_path = _make_trap_gtfs_zip(tmp_path / "trap.zip")
    cfg = load_config()

    # T09: 07:00 to 10:00 at 900s headway = 12 trips + 1 LATE_WK = 13 weekday trips
    wk = load_gtfs_zip(zip_path, "2026-03-02", cfg=cfg)
    assert wk.frequency_templates == 1
    assert wk.expanded_from_frequencies == 12
    assert wk.expected_from_frequencies == 12
    assert len(wk.trips) == 13

    # T10: 25:10:00 = 90600 integer seconds on weekday, NOT on Saturday
    assert parse_gtfs_time("25:10:00") == 90600
    late = [t for t in wk.trips if t.id == "LATE_WK"]
    assert len(late) == 1 and late[0].start_s == 90600

    sat = load_gtfs_zip(zip_path, "2026-03-07", cfg=cfg)
    assert [t.id for t in sat.trips] == ["SAT_1"]

    # Holiday exception 2026-05-18 removes WK and adds SU
    holiday = load_gtfs_zip(zip_path, "2026-05-18", cfg=cfg)
    assert [t.id for t in holiday.trips] == ["SUN_1"]
