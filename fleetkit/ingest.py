"""GTFS zip reader, service-date selection, frequency expansion, and geometry computation."""

from __future__ import annotations

import datetime as dt
import io
import math
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

from fleetkit.config import day_type_of, haversine_km, parse_gtfs_time


@dataclass
class Stop:
    id: str
    name: str
    lat: float
    lon: float


@dataclass
class Route:
    id: str
    short_name: str
    mode: str


@dataclass
class Depot:
    id: str
    name: str
    lat: float
    lon: float


@dataclass
class Trip:
    id: str
    route_id: str
    dir: int
    start_s: int
    end_s: int
    start_stop: str
    end_stop: str
    km: float
    block_id: str | None
    service_id: str
    seq: int
    rider_weight: float = 1.0


@dataclass
class IngestData:
    feed_id: str
    feed_name: str
    version: str
    licence: str
    tz: str
    service_date: str
    day_type: str
    stops: list[Stop]
    routes: list[Route]
    depots: list[Depot]
    trips: list[Trip]
    raw_active_trips: int
    frequency_templates: int
    expanded_from_frequencies: int
    expected_from_frequencies: int
    geometry_check: dict[str, Any] = field(default_factory=dict)
    has_block_id: bool = True


_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def _read_gtfs_table(zf: zipfile.ZipFile, filename: str, required: bool = True) -> pd.DataFrame:
    names = set(zf.namelist())
    if filename not in names:
        if required:
            raise ValueError(f"GTFS zip missing required file: {filename}")
        return pd.DataFrame()
    with zf.open(filename) as fp:
        raw = fp.read()
    if not raw.strip():
        return pd.DataFrame()
    return pd.read_csv(
        io.BytesIO(raw),
        dtype=str,
        keep_default_na=False,
        encoding="utf-8-sig",
    )


def active_services(calendar_df: pd.DataFrame, cal_dates_df: pd.DataFrame, date_str: str) -> list[str]:
    """Select active service_ids from both calendar.txt and calendar_dates.txt."""
    d = dt.date.fromisoformat(date_str)
    ymd = d.strftime("%Y%m%d")
    dow = _WEEKDAYS[d.weekday()]
    active: set[str] = set()

    if not calendar_df.empty and dow in calendar_df.columns:
        for row in calendar_df.itertuples(index=False):
            sd = str(getattr(row, "start_date", "")).strip()
            ed = str(getattr(row, "end_date", "")).strip()
            flag = str(getattr(row, dow, "0")).strip()
            sid = str(getattr(row, "service_id", "")).strip()
            if sid and sd <= ymd <= ed and flag == "1":
                active.add(sid)

    if not cal_dates_df.empty:
        for row in cal_dates_df.itertuples(index=False):
            if str(getattr(row, "date", "")).strip() != ymd:
                continue
            sid = str(getattr(row, "service_id", "")).strip()
            ex = str(getattr(row, "exception_type", "")).strip()
            if not sid:
                continue
            if ex == "1":
                active.add(sid)
            elif ex == "2":
                active.discard(sid)

    return sorted(active)


def _detect_shape_unit_scale(shapes_df: pd.DataFrame) -> tuple[dict[str, float], dict[str, float], float]:
    """Return (shape_km_map, shape_haversine_km_map, unit_scale) across shapes.txt."""
    if shapes_df.empty:
        return {}, {}, 1.0

    pts_by_shape: dict[str, list[tuple[int, float, float, float | None]]] = {}
    for row in shapes_df.itertuples(index=False):
        sid = str(getattr(row, "shape_id", "")).strip()
        if not sid:
            continue
        seq = int(float(getattr(row, "shape_pt_sequence")))
        lat = float(getattr(row, "shape_pt_lat"))
        lon = float(getattr(row, "shape_pt_lon"))
        raw_dt = str(getattr(row, "shape_dist_traveled", "")).strip()
        dt_val = float(raw_dt) if raw_dt != "" else None
        pts_by_shape.setdefault(sid, []).append((seq, lat, lon, dt_val))

    shape_hav_km: dict[str, float] = {}
    raw_dist: dict[str, float] = {}
    ratios: list[float] = []

    for sid in sorted(pts_by_shape):
        pts = sorted(pts_by_shape[sid], key=lambda x: x[0])
        hkm = 0.0
        for i in range(1, len(pts)):
            hkm += haversine_km(pts[i - 1][1], pts[i - 1][2], pts[i][1], pts[i][2])
        shape_hav_km[sid] = hkm
        if pts[-1][3] is not None:
            dt_end = pts[-1][3]
            raw_dist[sid] = dt_end
            if hkm > 0.1 and dt_end > 0.0:
                ratios.append(dt_end / hkm)

    scale = 1.0
    if ratios:
        ratios.sort()
        med = ratios[len(ratios) // 2]
        if 500.0 <= med <= 1500.0:
            scale = 0.001  # meters -> km
        elif 0.50 <= med <= 0.75:
            scale = 1.609344  # miles -> km

    shape_km: dict[str, float] = {}
    for sid, hkm in shape_hav_km.items():
        if sid in raw_dist and raw_dist[sid] > 0.0:
            shape_km[sid] = raw_dist[sid] * scale
        else:
            shape_km[sid] = hkm
    return shape_km, shape_hav_km, scale


def _choose_depots(trips: list[Trip], stops_by_id: dict[str, Stop], cfg_depots: list[dict[str, Any]] | None) -> list[Depot]:
    """Use configured depots, or derive D1/D2 proxy depots from earliest/latest trips (§6.3 #10)."""
    if cfg_depots:
        depots = [
            Depot(id=str(d["id"]), name=str(d.get("name", d["id"])), lat=float(d["lat"]), lon=float(d["lon"]))
            for d in cfg_depots
        ]
        return sorted(depots, key=lambda d: d.id)

    if not trips:
        raise ValueError("Cannot derive proxy depots from empty trip set")

    earliest = min(trips, key=lambda t: (t.start_s, t.id))
    latest = max(trips, key=lambda t: (t.end_s, t.id))
    s1 = stops_by_id[earliest.start_stop]
    s2 = stops_by_id[latest.end_stop]

    if haversine_km(s1.lat, s1.lon, s2.lat, s2.lon) < 0.5:
        # Pick the active stop farthest from D1 so depot_closed stays meaningful
        active_ids = sorted({t.start_stop for t in trips} | {t.end_stop for t in trips})
        s2 = max(
            (stops_by_id[sid] for sid in active_ids),
            key=lambda s: (haversine_km(s1.lat, s1.lon, s.lat, s.lon), s.id),
        )

    return [
        Depot(id="D1", name=f"Proxy Depot West/Start ({s1.name})", lat=s1.lat, lon=s1.lon),
        Depot(id="D2", name=f"Proxy Depot East/End ({s2.name})", lat=s2.lat, lon=s2.lon),
    ]


def city_centre_depot(feed_path: str | Path) -> list[dict[str, Any]]:
    """Return a single default depot placed at the mean stop coordinate (city centre)."""
    p = Path(feed_path)
    try:
        with _validate_gtfs_zip_open(p) as zf:
            stops_df = _read_gtfs_table(zf, "stops.txt", required=True)
    except (zipfile.BadZipFile, OSError, EOFError) as exc:
        raise ValueError(f"Invalid GTFS zip file ({p.name}): {exc}") from exc
    lats = pd.to_numeric(stops_df.get("stop_lat", pd.Series(dtype=float)), errors="coerce").dropna()
    lons = pd.to_numeric(stops_df.get("stop_lon", pd.Series(dtype=float)), errors="coerce").dropna()
    if lats.empty or lons.empty:
        raise ValueError(f"GTFS stops.txt in {p.name} has no valid stop coordinates.")
    return [
        {
            "id": "D_CENTER",
            "name": "City Centre Depot (assumed)",
            "lat": round(float(lats.mean()), 6),
            "lon": round(float(lons.mean()), 6),
        }
    ]


def _rider_weight_for_trip(
    stop_coords: list[tuple[float, float]],
    clat: float,
    clon: float,
    start_s: int,
) -> float:
    """Deterministic spatial-temporal ridership proxy (no external GHSL required)."""
    pop = 0.0
    for lat, lon in stop_coords:
        d = haversine_km(lat, lon, clat, clon)
        pop += math.exp(-(d * d) / (2.0 * 5.0 * 5.0))
    hour = start_s / 3600.0
    if (6.5 <= hour < 9.0) or (15.5 <= hour < 18.5):
        tod = 1.0
    elif 9.0 <= hour < 15.5:
        tod = 0.55
    else:
        tod = 0.25
    return round(pop * tod * 8.0, 3)


def load_gtfs_zip(
    feed_path: str | Path,
    date_str: str,
    cfg: dict[str, Any] | None = None,
    licence_override: str | None = None,
) -> IngestData:
    """Read a GTFS zip with pandas, select service date, expand frequencies, and compute trip km."""
    p = Path(feed_path)
    if not p.exists():
        raise FileNotFoundError(f"GTFS feed zip not found: {p}")

    # Validate ISO date format
    dt.date.fromisoformat(date_str)

    with _validate_gtfs_zip_open(p) as zf:
        agency_df = _read_gtfs_table(zf, "agency.txt", required=True)
        stops_df = _read_gtfs_table(zf, "stops.txt", required=True)
        routes_df = _read_gtfs_table(zf, "routes.txt", required=True)
        trips_df = _read_gtfs_table(zf, "trips.txt", required=True)
        stop_times_df = _read_gtfs_table(zf, "stop_times.txt", required=True)
        calendar_df = _read_gtfs_table(zf, "calendar.txt", required=False)
        cal_dates_df = _read_gtfs_table(zf, "calendar_dates.txt", required=False)
        shapes_df = _read_gtfs_table(zf, "shapes.txt", required=False)
        freqs_df = _read_gtfs_table(zf, "frequencies.txt", required=False)
        feed_info_df = _read_gtfs_table(zf, "feed_info.txt", required=False)

    if calendar_df.empty and cal_dates_df.empty:
        raise ValueError("GTFS feed must provide calendar.txt or calendar_dates.txt")

    services = active_services(calendar_df, cal_dates_df, date_str)
    if not services:
        raise ValueError(f"No active services found in {p.name} for date {date_str}")
    service_set = set(services)

    # Agency / feed metadata
    agency_name = str(agency_df.iloc[0].get("agency_name", p.stem)).strip() if not agency_df.empty else p.stem
    tz = str(agency_df.iloc[0].get("agency_timezone", "UTC")).strip() if not agency_df.empty else "UTC"
    version = (
        str(feed_info_df.iloc[0].get("feed_version", date_str)).strip()
        if not feed_info_df.empty and str(feed_info_df.iloc[0].get("feed_version", "")).strip()
        else date_str
    )
    licence = licence_override or "Open GTFS schedule feed (see data/SOURCES.md)"
    feed_id = p.stem

    # Stops (sorted by stop_id)
    stops: list[Stop] = []
    for row in stops_df.itertuples(index=False):
        sid = str(getattr(row, "stop_id")).strip()
        if not sid:
            continue
        stops.append(
            Stop(
                id=sid,
                name=str(getattr(row, "stop_name", sid)).strip() or sid,
                lat=float(getattr(row, "stop_lat")),
                lon=float(getattr(row, "stop_lon")),
            )
        )
    stops.sort(key=lambda s: s.id)
    stops_by_id = {s.id: s for s in stops}
    clat = sum(s.lat for s in stops) / max(1, len(stops))
    clon = sum(s.lon for s in stops) / max(1, len(stops))

    # Routes (sorted by route_id)
    routes: list[Route] = []
    for row in routes_df.itertuples(index=False):
        rid = str(getattr(row, "route_id")).strip()
        if not rid:
            continue
        sname = str(getattr(row, "route_short_name", "")).strip() or str(getattr(row, "route_long_name", "")).strip() or rid
        mode = str(getattr(row, "route_type", "3")).strip() or "3"
        routes.append(Route(id=rid, short_name=sname, mode=mode))
    routes.sort(key=lambda r: r.id)
    route_ids = {r.id for r in routes}

    # Active trips filter before reading all stop_times
    trips_df = trips_df[trips_df["service_id"].isin(service_set) & trips_df["route_id"].isin(route_ids)].copy()
    active_trip_ids = set(trips_df["trip_id"].astype(str).str.strip())

    # Filter stop_times for active trips
    stop_times_df = stop_times_df[stop_times_df["trip_id"].isin(active_trip_ids)].copy()
    st_groups: dict[str, list[tuple[int, str, str, str, float | None]]] = {}
    has_st_dist = "shape_dist_traveled" in stop_times_df.columns
    for row in stop_times_df.itertuples(index=False):
        tid = str(getattr(row, "trip_id")).strip()
        seq = int(float(getattr(row, "stop_sequence")))
        sid = str(getattr(row, "stop_id")).strip()
        arr = str(getattr(row, "arrival_time", "")).strip()
        dep = str(getattr(row, "departure_time", "")).strip()
        dt_val: float | None = None
        if has_st_dist:
            raw_d = str(getattr(row, "shape_dist_traveled", "")).strip()
            if raw_d != "":
                dt_val = float(raw_d)
        st_groups.setdefault(tid, []).append((seq, sid, arr, dep, dt_val))

    # Frequencies map
    freq_by_trip: dict[str, list[tuple[int, int, int, list[str]]]] = {}
    freq_template_ids: set[str] = set()
    if not freqs_df.empty:
        for row in freqs_df.itertuples(index=False):
            tid = str(getattr(row, "trip_id", "")).strip()
            if tid not in active_trip_ids:
                continue
            freq_template_ids.add(tid)
            fs = parse_gtfs_time(str(getattr(row, "start_time")))
            fe = parse_gtfs_time(str(getattr(row, "end_time")))
            hw = int(float(getattr(row, "headway_secs")))
            if hw <= 0:
                raise ValueError(f"Non-positive headway_secs for {tid}: {hw}")
            raw_bids = str(getattr(row, "block_ids", "")).strip()
            bids = raw_bids.split("|") if raw_bids else []
            freq_by_trip.setdefault(tid, []).append((fs, fe, hw, bids))

    # Shapes
    shape_km, shape_hav_km, unit_scale = _detect_shape_unit_scale(shapes_df)

    # Expand trips and compute geometry comparison over 50 trips
    expanded_trips: list[Trip] = []
    raw_active_count = 0
    expanded_from_freq = 0
    expected_from_freq = 0
    geom_pairs: list[tuple[float, float, float | None]] = []  # (shape_km, stop_km, shape_hav_km)

    trip_rows = sorted(
        trips_df.itertuples(index=False),
        key=lambda r: str(getattr(r, "trip_id")).strip(),
    )

    for row in trip_rows:
        tid = str(getattr(row, "trip_id")).strip()
        sts = st_groups.get(tid)
        if not sts or len(sts) < 2:
            continue
        sts.sort(key=lambda x: x[0])

        # Find first valid departure and last valid arrival
        dep0_str = sts[0][3] or sts[0][2]
        arrN_str = sts[-1][2] or sts[-1][3]
        if not dep0_str or not arrN_str:
            continue
        first_s = parse_gtfs_time(dep0_str)
        last_s = parse_gtfs_time(arrN_str)
        if last_s < first_s:
            continue

        start_stop = sts[0][1]
        end_stop = sts[-1][1]
        if start_stop not in stops_by_id or end_stop not in stops_by_id:
            continue

        raw_active_count += 1
        stop_coords = [
            (stops_by_id[s[1]].lat, stops_by_id[s[1]].lon)
            for s in sts
            if s[1] in stops_by_id
        ]
        stop_km = 0.0
        for i in range(1, len(stop_coords)):
            stop_km += haversine_km(
                stop_coords[i - 1][0], stop_coords[i - 1][1],
                stop_coords[i][0], stop_coords[i][1],
            )

        sh_id = str(getattr(row, "shape_id", "")).strip()
        s_km = shape_km.get(sh_id)
        if sts[0][4] is not None and sts[-1][4] is not None and sts[-1][4] > sts[0][4]:
            raw_st_span = sts[-1][4] - sts[0][4]
            if not shapes_df.empty:
                s_km = raw_st_span * unit_scale
            elif stop_km > 0.1:
                ratio = raw_st_span / stop_km
                if 500.0 <= ratio <= 1500.0:
                    s_km = raw_st_span * 0.001
                elif 0.50 <= ratio <= 0.75:
                    s_km = raw_st_span * 1.609344
                elif ratio <= 5.0:
                    s_km = raw_st_span
        s_hkm = shape_hav_km.get(sh_id)
        km = s_km if (s_km is not None and s_km > 0.0) else stop_km

        if s_km is not None and s_km > 0.0 and len(geom_pairs) < 50:
            geom_pairs.append((s_km, stop_km, s_hkm))

        rid = str(getattr(row, "route_id")).strip()
        svc_id = str(getattr(row, "service_id")).strip()
        dir_raw = str(getattr(row, "direction_id", "")).strip()
        dir_val = int(float(dir_raw)) if dir_raw != "" else 0
        blk_raw = str(getattr(row, "block_id", "")).strip()
        blk = blk_raw if blk_raw else None

        if tid in freq_by_trip:
            for fs, fe, hw, bids in freq_by_trip[tid]:
                expected_from_freq += math.ceil(max(0, fe - fs) / hw) if fe > fs else 0
                k = 0
                cur = fs
                while cur < fe:
                    shift = cur - first_s
                    t_start = first_s + shift
                    t_end = last_s + shift
                    bid = bids[k] if k < len(bids) and bids[k] else None
                    expanded_trips.append(
                        Trip(
                            id=f"{tid}#{k}",
                            route_id=rid,
                            dir=dir_val,
                            start_s=t_start,
                            end_s=t_end,
                            start_stop=start_stop,
                            end_stop=end_stop,
                            km=km,
                            block_id=bid,
                            service_id=svc_id,
                            seq=0,
                            rider_weight=_rider_weight_for_trip(stop_coords, clat, clon, t_start),
                        )
                    )
                    expanded_from_freq += 1
                    k += 1
                    cur += hw
        else:
            expanded_trips.append(
                Trip(
                    id=tid,
                    route_id=rid,
                    dir=dir_val,
                    start_s=first_s,
                    end_s=last_s,
                    start_stop=start_stop,
                    end_stop=end_stop,
                    km=km,
                    block_id=blk,
                    service_id=svc_id,
                    seq=0,
                    rider_weight=_rider_weight_for_trip(stop_coords, clat, clon, first_s),
                )
            )

    if expanded_from_freq != expected_from_freq:
        raise AssertionError(
            f"Frequency expansion mismatch: expanded {expanded_from_freq} != expected {expected_from_freq}"
        )

    # Sort deterministically before assigning seq
    expanded_trips.sort(key=lambda t: (t.start_s, t.end_s, t.id))
    for i, t in enumerate(expanded_trips):
        t.seq = i

    if freq_template_ids:
        print(
            f"[ingest] Expanded {len(freq_template_ids)} frequency templates -> "
            f"{expanded_from_freq} trips (expected {expected_from_freq})"
        )

    # Geometry check summary (P2 evidence)
    diffs_vs_stops = [
        abs(skm - stkm) / max(skm, 1e-9) * 100.0
        for skm, stkm, _ in geom_pairs
        if skm > 0.1
    ]
    diffs_vs_shape_hav = [
        abs(skm - shkm) / max(shkm, 1e-9) * 100.0
        for skm, _, shkm in geom_pairs
        if shkm is not None and shkm > 0.1
    ]
    max_hav_diff = round(max(diffs_vs_shape_hav, default=0.0), 3)
    geometry_check = {
        "sample": len(geom_pairs),
        "shape_unit_scale_to_km": unit_scale,
        "mean_abs_diff_vs_stops_pct": round(sum(diffs_vs_stops) / max(1, len(diffs_vs_stops)), 3),
        "max_abs_diff_vs_stops_pct": round(max(diffs_vs_stops, default=0.0), 3),
        "mean_abs_diff_vs_shape_haversine_pct": round(
            sum(diffs_vs_shape_hav) / max(1, len(diffs_vs_shape_hav)), 3
        ),
        "max_abs_diff_vs_shape_haversine_pct": max_hav_diff,
        "within_5pct_shape_haversine": all(d <= 5.0 for d in diffs_vs_shape_hav),
        "within_10pct_shape_haversine": all(d <= 10.0 for d in diffs_vs_shape_hav),
        "tolerance_note": (
            f"shape_dist_traveled vs spherical polyline haversine max={max_hav_diff}% "
            "(10% tolerance used to absorb GTFS rounding and WGS84 vs sphere differences)."
        ),
    }

    cfg_depots = (cfg or {}).get("depots") if cfg else None
    depots = _choose_depots(expanded_trips, stops_by_id, cfg_depots)
    has_block_id = any(t.block_id is not None for t in expanded_trips)

    return IngestData(
        feed_id=feed_id,
        feed_name=agency_name,
        version=version,
        licence=licence,
        tz=tz,
        service_date=date_str,
        day_type=day_type_of(date_str),
        stops=stops,
        routes=routes,
        depots=depots,
        trips=expanded_trips,
        raw_active_trips=raw_active_count,
        frequency_templates=len(freq_template_ids),
        expanded_from_frequencies=expanded_from_freq,
        expected_from_frequencies=expected_from_freq,
        geometry_check=geometry_check,
        has_block_id=has_block_id,
    )


def _validate_gtfs_zip_open(feed_path: str | Path) -> zipfile.ZipFile:
    p = Path(feed_path)
    if not p.exists():
        raise ValueError(f"GTFS zip file not found: {p.name}")
    try:
        return zipfile.ZipFile(p, "r")
    except (zipfile.BadZipFile, OSError, EOFError) as exc:
        raise ValueError(f"Not a valid zip archive ({p.name}): {exc}") from exc


def _extract_gtfs_date_bounds(
    calendar_df: pd.DataFrame, cal_dates_df: pd.DataFrame
) -> tuple[dt.date, dt.date]:
    raw_dates: list[str] = []
    if not calendar_df.empty:
        for col in ("start_date", "end_date"):
            if col in calendar_df.columns:
                raw_dates.extend(
                    s.strip() for s in calendar_df[col].astype(str) if len(s.strip()) == 8 and s.strip().isdigit()
                )
    if not cal_dates_df.empty and "date" in cal_dates_df.columns:
        added = cal_dates_df[cal_dates_df.get("exception_type", "1").astype(str).str.strip() != "2"]
        raw_dates.extend(s.strip() for s in added["date"].astype(str) if len(s.strip()) == 8 and s.strip().isdigit())
        if not raw_dates:
            raw_dates.extend(
                s.strip() for s in cal_dates_df["date"].astype(str) if len(s.strip()) == 8 and s.strip().isdigit()
            )
    if not raw_dates:
        raise ValueError("GTFS calendar.txt and calendar_dates.txt contain no valid YYYYMMDD service dates.")
    parsed = [dt.datetime.strptime(s, "%Y%m%d").date() for s in raw_dates]
    return min(parsed), max(parsed)


def _trip_counts_by_service(trips_df: pd.DataFrame, freqs_df: pd.DataFrame) -> dict[str, int]:
    """Estimate expanded trip count per service_id using frequencies.txt when present."""
    svc_map = dict(
        zip(trips_df["trip_id"].astype(str).str.strip(), trips_df["service_id"].astype(str).str.strip())
    )
    freq_extra: dict[str, int] = {}
    freq_tids: set[str] = set()
    if not freqs_df.empty and {"trip_id", "start_time", "end_time", "headway_secs"} <= set(freqs_df.columns):
        for row in freqs_df.itertuples(index=False):
            tid = str(getattr(row, "trip_id", "")).strip()
            if tid not in svc_map:
                continue
            freq_tids.add(tid)
            try:
                fs = parse_gtfs_time(str(getattr(row, "start_time")))
                fe = parse_gtfs_time(str(getattr(row, "end_time")))
                hw = int(float(getattr(row, "headway_secs")))
                n = math.ceil(max(0, fe - fs) / hw) if (hw > 0 and fe > fs) else 0
            except (ValueError, TypeError):
                n = 0
            freq_extra[tid] = freq_extra.get(tid, 0) + n
    counts: dict[str, int] = {}
    for tid, sid in svc_map.items():
        if not sid:
            continue
        counts[sid] = counts.get(sid, 0) + (freq_extra.get(tid, 0) if tid in freq_tids else 1)
    return counts


def inspect_gtfs_zip(feed_path: str | Path, licence_override: str | None = None) -> dict[str, Any]:
    """Validate a GTFS zip cleanly and return metadata, date range, and sample day-type dates."""
    p = Path(feed_path)
    with _validate_gtfs_zip_open(p) as zf:
        names = set(zf.namelist())
        for req in ("agency.txt", "stops.txt", "routes.txt", "trips.txt", "stop_times.txt"):
            if req not in names:
                raise ValueError(f"GTFS zip is missing required file: {req}")
            if zf.getinfo(req).file_size == 0:
                raise ValueError(f"GTFS zip has empty required file: {req}")
        try:
            agency_df = _read_gtfs_table(zf, "agency.txt", required=True)
            stops_df = _read_gtfs_table(zf, "stops.txt", required=True)
            routes_df = _read_gtfs_table(zf, "routes.txt", required=True)
            trips_df = _read_gtfs_table(zf, "trips.txt", required=True)
            calendar_df = _read_gtfs_table(zf, "calendar.txt", required=False)
            cal_dates_df = _read_gtfs_table(zf, "calendar_dates.txt", required=False)
            freqs_df = _read_gtfs_table(zf, "frequencies.txt", required=False)
            feed_info_df = _read_gtfs_table(zf, "feed_info.txt", required=False)
        except Exception as exc:
            raise ValueError(f"Failed parsing GTFS tables in {p.name}: {exc}") from exc

    if stops_df.empty or not {"stop_id", "stop_lat", "stop_lon"} <= set(stops_df.columns):
        raise ValueError("GTFS stops.txt must contain non-empty stop_id, stop_lat, and stop_lon columns.")
    if trips_df.empty or not {"trip_id", "route_id", "service_id"} <= set(trips_df.columns):
        raise ValueError("GTFS trips.txt must contain non-empty trip_id, route_id, and service_id columns.")
    if calendar_df.empty and cal_dates_df.empty:
        raise ValueError("GTFS feed must provide calendar.txt or calendar_dates.txt.")

    min_d, max_d = _extract_gtfs_date_bounds(calendar_df, cal_dates_df)
    svc_counts = _trip_counts_by_service(trips_df, freqs_df)

    # Search for a valid active date per day type (prefer midpoint of feed range, fallback scan)
    sample_dates: dict[str, str] = {}
    date_trip_counts: dict[str, int] = {}
    span_days = (max_d - min_d).days
    step = 1 if span_days <= 45 else max(1, span_days // 45)
    probe_dates: list[dt.date] = [min_d + dt.timedelta(days=offset) for offset in range(0, span_days + 1, step)]
    if max_d not in probe_dates:
        probe_dates.append(max_d)
    # Include the first 14 days from min_d so weekday/saturday/sunday are always tested cleanly
    for off in range(min(14, span_days + 1)):
        cand = min_d + dt.timedelta(days=off)
        if cand not in probe_dates:
            probe_dates.append(cand)
    probe_dates = sorted(set(probe_dates))

    best_by_dt: dict[str, tuple[int, str]] = {}
    for d in probe_dates:
        ds = d.isoformat()
        act = active_services(calendar_df, cal_dates_df, ds)
        n_tr = sum(svc_counts.get(sid, 0) for sid in act)
        if n_tr > 0:
            date_trip_counts[ds] = n_tr
            dt_name = day_type_of(ds)
            prev = best_by_dt.get(dt_name)
            if prev is None or n_tr > prev[0]:
                best_by_dt[dt_name] = (n_tr, ds)
    for dt_name, (_, ds) in best_by_dt.items():
        sample_dates[dt_name] = ds

    agency_name = str(agency_df.iloc[0].get("agency_name", p.stem)).strip() if not agency_df.empty else p.stem
    version = (
        str(feed_info_df.iloc[0].get("feed_version", "")).strip()
        if not feed_info_df.empty and str(feed_info_df.iloc[0].get("feed_version", "")).strip()
        else min_d.isoformat()
    )
    licence = (
        licence_override
        or (
            str(feed_info_df.iloc[0].get("feed_publisher_name", "")).strip()
            if not feed_info_df.empty
            else ""
        )
        or "Open GTFS schedule feed (see data/SOURCES.md)"
    )
    lats = pd.to_numeric(stops_df["stop_lat"], errors="coerce").dropna()
    lons = pd.to_numeric(stops_df["stop_lon"], errors="coerce").dropna()
    center = [round(float(lats.mean()), 6), round(float(lons.mean()), 6)] if not lats.empty else [0.0, 0.0]

    return {
        "feed_id": p.stem,
        "feed_name": agency_name,
        "version": version,
        "licence": licence,
        "trip_count": int(len(trips_df)),
        "stop_count": int(len(stops_df)),
        "route_count": int(len(routes_df)),
        "min_date": min_d.isoformat(),
        "max_date": max_d.isoformat(),
        "sample_dates": sample_dates,
        "date_trip_counts": date_trip_counts,
        "center": center,
    }


def count_trips_for_date(feed_path: str | Path, date_str: str) -> int:
    """Return active expanded trip count in a GTFS zip for a specific ISO date."""
    with _validate_gtfs_zip_open(feed_path) as zf:
        trips_df = _read_gtfs_table(zf, "trips.txt", required=True)
        calendar_df = _read_gtfs_table(zf, "calendar.txt", required=False)
        cal_dates_df = _read_gtfs_table(zf, "calendar_dates.txt", required=False)
        freqs_df = _read_gtfs_table(zf, "frequencies.txt", required=False)
    act = set(active_services(calendar_df, cal_dates_df, date_str))
    if not act:
        return 0
    svc_counts = _trip_counts_by_service(trips_df, freqs_df)
    return int(sum(svc_counts.get(sid, 0) for sid in act))


def propose_depots_for_date(feed_path: str | Path, date_str: str) -> list[dict[str, Any]]:
    """Propose D1/D2 proxy depots from earliest/latest active trips on date_str."""
    data = load_gtfs_zip(feed_path, date_str, cfg=None)
    return [
        {"id": d.id, "name": d.name, "lat": round(d.lat, 6), "lon": round(d.lon, 6)}
        for d in data.depots
    ]


def load_route_shapes(feed_path: str | Path, date_str: str | None = None, max_points_per_shape: int = 80) -> list[dict[str, Any]]:
    """Extract representative route polylines ([lat, lon] pairs) for mapping."""
    with _validate_gtfs_zip_open(feed_path) as zf:
        trips_df = _read_gtfs_table(zf, "trips.txt", required=True)
        stops_df = _read_gtfs_table(zf, "stops.txt", required=True)
        shapes_df = _read_gtfs_table(zf, "shapes.txt", required=False)
        calendar_df = _read_gtfs_table(zf, "calendar.txt", required=False)
        cal_dates_df = _read_gtfs_table(zf, "calendar_dates.txt", required=False)
        stop_times_df = _read_gtfs_table(zf, "stop_times.txt", required=False) if shapes_df.empty else pd.DataFrame()

    if date_str:
        act = set(active_services(calendar_df, cal_dates_df, date_str))
        if act:
            trips_df = trips_df[trips_df["service_id"].isin(act)]

    polylines: list[dict[str, Any]] = []
    if not shapes_df.empty and "shape_id" in trips_df.columns:
        seen_shapes: dict[str, list[str]] = {}
        for row in trips_df.itertuples(index=False):
            rid = str(getattr(row, "route_id", "")).strip()
            shid = str(getattr(row, "shape_id", "")).strip()
            if rid and shid and shid not in seen_shapes.get(rid, []):
                lst = seen_shapes.setdefault(rid, [])
                if len(lst) < 2:
                    lst.append(shid)
        wanted_shapes = {s for lst in seen_shapes.values() for s in lst}
        pts_by_shape: dict[str, list[tuple[int, float, float]]] = {}
        for row in shapes_df.itertuples(index=False):
            sid = str(getattr(row, "shape_id", "")).strip()
            if sid not in wanted_shapes:
                continue
            pts_by_shape.setdefault(sid, []).append(
                (int(float(getattr(row, "shape_pt_sequence"))), float(getattr(row, "shape_pt_lat")), float(getattr(row, "shape_pt_lon")))
            )
        for rid, sids in sorted(seen_shapes.items()):
            for sid in sids:
                pts = sorted(pts_by_shape.get(sid, []), key=lambda x: x[0])
                if len(pts) < 2:
                    continue
                if len(pts) > max_points_per_shape:
                    stride = max(1, len(pts) // max_points_per_shape)
                    sampled = pts[::stride]
                    if sampled[-1] != pts[-1]:
                        sampled.append(pts[-1])
                    pts = sampled
                polylines.append({"route_id": rid, "shape_id": sid, "coords": [[lat, lon] for _, lat, lon in pts]})
        return polylines

    # Fallback when shapes.txt is absent: build ordered stop coordinate path per route
    stop_ll = {
        str(getattr(r, "stop_id")).strip(): [float(getattr(r, "stop_lat")), float(getattr(r, "stop_lon"))]
        for r in stops_df.itertuples(index=False)
    }
    rep_trip: dict[str, str] = {}
    for row in trips_df.itertuples(index=False):
        rid = str(getattr(row, "route_id", "")).strip()
        tid = str(getattr(row, "trip_id", "")).strip()
        if rid and tid and rid not in rep_trip:
            rep_trip[rid] = tid
    wanted_tids = set(rep_trip.values())
    st_by_tid: dict[str, list[tuple[int, str]]] = {}
    if not stop_times_df.empty:
        sub = stop_times_df[stop_times_df["trip_id"].isin(wanted_tids)]
        for row in sub.itertuples(index=False):
            st_by_tid.setdefault(str(getattr(row, "trip_id")).strip(), []).append(
                (int(float(getattr(row, "stop_sequence"))), str(getattr(row, "stop_id")).strip())
            )
    for rid, tid in sorted(rep_trip.items()):
        seq = sorted(st_by_tid.get(tid, []), key=lambda x: x[0])
        coords = [stop_ll[sid] for _, sid in seq if sid in stop_ll]
        if len(coords) >= 2:
            polylines.append({"route_id": rid, "shape_id": tid, "coords": coords})
    return polylines
