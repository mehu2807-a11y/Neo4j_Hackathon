"""Screening-level transit coverage analysis and submodular corridor suggestion."""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from scipy.spatial import cKDTree
from sklearn.cluster import DBSCAN, KMeans

from fleetkit.config import DEFAULT_CONFIG, haversine_km
from fleetkit.ingest import Stop, Trip, load_route_shapes

CELL_SIZE_M = 250.0
_LOGGER = logging.getLogger(__name__)


@dataclass
class TangentProj:
    """Local flat-earth projection centered at (lat0, lon0) returning coordinates in meters."""

    lat0: float
    lon0: float
    m_per_deg_lat: float = 111_320.0

    @property
    def m_per_deg_lon(self) -> float:
        return 111_320.0 * math.cos(math.radians(self.lat0))

    def to_xy(self, lats: np.ndarray, lons: np.ndarray) -> np.ndarray:
        x = (lons - self.lon0) * self.m_per_deg_lon
        y = (lats - self.lat0) * self.m_per_deg_lat
        return np.column_stack([x, y])

    def point_to_xy(self, lat: float, lon: float) -> np.ndarray:
        return np.array(
            [(lon - self.lon0) * self.m_per_deg_lon, (lat - self.lat0) * self.m_per_deg_lat],
            dtype=float,
        )

    def to_latlon(self, x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        lats = self.lat0 + y / self.m_per_deg_lat
        lons = self.lon0 + x / max(self.m_per_deg_lon, 1e-6)
        return lats, lons

    def point_to_latlon(self, x: float, y: float) -> tuple[float, float]:
        return (
            round(self.lat0 + y / self.m_per_deg_lat, 6),
            round(self.lon0 + x / max(self.m_per_deg_lon, 1e-6), 6),
        )


def corridor_vehicles(
    length_km: float,
    speed_kmh: float = 20.0,
    headway_min: float = 15.0,
    terminus_dwell_min: float = 5.0,
) -> tuple[int, float]:
    """Compute required vehicles and round-trip minutes from Part 3 Step 5."""
    rt_min = 2.0 * float(length_km) / max(float(speed_kmh), 1e-6) * 60.0 + 2.0 * float(terminus_dwell_min)
    vehicles = max(1, int(math.ceil(rt_min / max(float(headway_min), 1e-6))))
    return vehicles, round(rt_min, 2)


def corridor_gain(
    corridor_stop_xy: np.ndarray,
    uncovered_cell_xy: np.ndarray,
    uncovered_weights: np.ndarray,
    already_covered_mask: np.ndarray,
    walk_radius_m: float,
) -> tuple[float, np.ndarray]:
    """Compute marginal gain(c | S) over uncovered grid cells within walk_radius_m."""
    if len(corridor_stop_xy) == 0 or len(uncovered_cell_xy) == 0:
        return 0.0, np.zeros(len(uncovered_cell_xy), dtype=bool)
    tree = cKDTree(corridor_stop_xy)
    dists, _ = tree.query(uncovered_cell_xy, k=1)
    reach = dists <= float(walk_radius_m)
    marginal_mask = reach & (~already_covered_mask)
    gain = float(uncovered_weights[marginal_mask].sum())
    return gain, reach


def _pick_col(df: pd.DataFrame, candidates: list[str]) -> str | None:
    lower_map = {str(c).strip().lower(): c for c in df.columns}
    for cand in candidates:
        if cand in lower_map:
            return lower_map[cand]
    return None


def _parse_demand_csv(path: Path) -> list[tuple[float, float, float]]:
    if not path.exists():
        raise FileNotFoundError(f"Demand CSV not found: {path}")
    df = pd.read_csv(path)
    if df.empty:
        raise ValueError(f"Demand CSV is empty: {path.name}")
    lat_col = _pick_col(df, ["latitude", "lat", "stop_lat", "y"])
    lon_col = _pick_col(df, ["longitude", "lon", "lng", "stop_lon", "x"])
    w_col = _pick_col(df, ["weight", "demand", "population", "pop", "jobs", "trips", "value"])
    if not lat_col or not lon_col or not w_col:
        raise ValueError(
            f"Demand CSV {path.name} must contain latitude, longitude, and weight columns "
            f"(found: {list(df.columns)})"
        )
    sub = df[[lat_col, lon_col, w_col]].copy()
    for col in (lat_col, lon_col, w_col):
        sub[col] = pd.to_numeric(sub[col], errors="coerce")
    sub = sub.dropna()
    sub = sub[sub[w_col] > 0.0]
    if sub.empty:
        raise ValueError(f"Demand CSV {path.name} has no positive numeric demand rows.")
    return [
        (float(r[0]), float(r[1]), float(r[2]))
        for r in sub.itertuples(index=False, name=None)
    ]


def _find_ghsl_file(data_dir: Path) -> Path | None:
    if not data_dir.exists():
        return None
    for pattern in ("ghsl*.csv", "*ghsl*.csv", "*population*.csv"):
        matches = sorted(data_dir.glob(pattern))
        if matches:
            return matches[0]
    return None


def load_demand_points(
    demand_spec: str | Path | None = None,
    data_dir: str | Path = "data",
) -> tuple[list[tuple[float, float, float]], str, str]:
    """Resolve demand source in priority order: CSV -> GHSL in data/ -> stop-density proxy."""
    d_dir = Path(data_dir)
    spec_str = "" if demand_spec is None else str(demand_spec).strip()
    low = spec_str.lower()

    if spec_str and low not in ("none", "proxy", "ghsl", "auto"):
        p = Path(spec_str)
        pts = _parse_demand_csv(p)
        try:
            cols = {c.strip().lower() for c in pd.read_csv(p, nrows=0).columns}
        except Exception:  # pragma: no cover - header already parsed above
            cols = set()
        if "population" in cols or "pop" in cols:
            return pts, "population", f"Residential population file ({p.name}, {len(pts)} points)"
        return pts, "csv", f"CSV demand file ({p.name}, {len(pts)} points)"

    if low == "ghsl":
        ghsl_path = _find_ghsl_file(d_dir)
        if ghsl_path is None:
            raise FileNotFoundError(
                f"No GHSL demand file found in {d_dir}/ (expected ghsl*.csv). "
                "Provide a demand CSV or use proxy mode."
            )
        pts = _parse_demand_csv(ghsl_path)
        return pts, "ghsl", f"GHSL grid CSV ({ghsl_path.name}; free public dataset)"

    if low in ("", "auto"):
        ghsl_path = _find_ghsl_file(d_dir)
        if ghsl_path is not None:
            pts = _parse_demand_csv(ghsl_path)
            return pts, "ghsl", f"GHSL grid CSV ({ghsl_path.name}; free public dataset)"

    return [], "proxy", "Stop-density proxy (no CSV or GHSL uploaded)"


def _served_stop_ids(
    stops: list[Stop],
    trips: list[Trip],
    feed_path: str | Path | None,
    service_date: str | None,
    warnings_out: list[str] | None = None,
) -> set[str]:
    """Identify every stop with at least one active trip on the chosen date."""
    served = {t.start_stop for t in trips} | {t.end_stop for t in trips}
    if feed_path and Path(feed_path).exists() and service_date:
        import zipfile
        from fleetkit.ingest import _read_gtfs_table, active_services

        try:
            with zipfile.ZipFile(feed_path, "r") as zf:
                trips_df = _read_gtfs_table(zf, "trips.txt", required=True)
                cal_df = _read_gtfs_table(zf, "calendar.txt", required=False)
                cd_df = _read_gtfs_table(zf, "calendar_dates.txt", required=False)
                st_df = _read_gtfs_table(zf, "stop_times.txt", required=True)
            act_svc = set(active_services(cal_df, cd_df, service_date))
            act_tids = set(
                trips_df[trips_df["service_id"].isin(act_svc)]["trip_id"].astype(str).str.strip()
            )
            if act_tids:
                served |= set(st_df[st_df["trip_id"].isin(act_tids)]["stop_id"].astype(str).str.strip())
        except Exception as exc:
            msg = (
                f"coverage: GTFS intermediate-stop lookup failed for {feed_path} ({exc}); "
                "using active trip endpoint stops only (covered share reflects terminal/endpoint stops)."
            )
            _LOGGER.warning(msg)
            if warnings_out is not None:
                warnings_out.append(msg)
    elif feed_path:
        msg = (
            f"coverage: feed zip {feed_path} not found for intermediate-stop lookup; "
            "using active trip endpoint stops only."
        )
        _LOGGER.warning(msg)
        if warnings_out is not None:
            warnings_out.append(msg)
    valid_ids = {s.id for s in stops}
    return served & valid_ids


def _build_grid_and_demand(
    proj: TangentProj,
    all_stop_xy: np.ndarray,
    served_stop_xy: np.ndarray,
    demand_pts: list[tuple[float, float, float]],
    demand_source: str,
    walk_radius_m: float,
) -> dict[str, Any]:
    """Step 2: cut city bbox into 250 m cells, store demand d_i and nearest served stop distance."""
    pts_xy = [all_stop_xy]
    if demand_pts:
        d_arr = np.array(demand_pts, dtype=float)
        d_xy = proj.to_xy(d_arr[:, 0], d_arr[:, 1])
        d_w = d_arr[:, 2]
        pts_xy.append(d_xy)
    else:
        d_xy = np.zeros((0, 2), dtype=float)
        d_w = np.zeros(0, dtype=float)

    stacked = np.vstack(pts_xy)
    min_x, min_y = stacked.min(axis=0) - CELL_SIZE_M
    max_x, max_y = stacked.max(axis=0) + CELL_SIZE_M

    if demand_source == "proxy":
        nx = int(math.ceil((max_x - min_x) / CELL_SIZE_M))
        ny = int(math.ceil((max_y - min_y) / CELL_SIZE_M))
        # Guard extremely wide outliers by limiting proxy grid around urban stop core
        if nx * ny > 25_000:
            q_low = np.quantile(all_stop_xy, 0.01, axis=0) - 1000.0
            q_hi = np.quantile(all_stop_xy, 0.99, axis=0) + 1000.0
            min_x, min_y = float(q_low[0]), float(q_low[1])
            max_x, max_y = float(q_hi[0]), float(q_hi[1])
        xs = np.arange(min_x + 0.5 * CELL_SIZE_M, max_x, CELL_SIZE_M)
        ys = np.arange(min_y + 0.5 * CELL_SIZE_M, max_y, CELL_SIZE_M)
        gx, gy = np.meshgrid(xs, ys)
        cand_xy = np.column_stack([gx.ravel(), gy.ravel()])

        # Proxy demand: Gaussian stop-density surface (bridges corridors up to ~1.8 km)
        all_tree = cKDTree(all_stop_xy)
        near_d, _ = all_tree.query(cand_xy, k=1)
        urban_mask = near_d <= 1800.0
        cand_xy = cand_xy[urban_mask]

        # Count neighbor stops within 1.5 km with Gaussian kernel sigma=700m
        sigma = 700.0
        dists_to_stops = all_tree.query_ball_point(cand_xy, r=1800.0)
        weights = np.zeros(len(cand_xy), dtype=float)
        for idx, nbrs in enumerate(dists_to_stops):
            if nbrs:
                diffs = all_stop_xy[nbrs] - cand_xy[idx]
                sq = np.sum(diffs * diffs, axis=1)
                weights[idx] = float(np.sum(np.exp(-sq / (2.0 * sigma * sigma)))) * 100.0
        keep = weights > 5.0
        cell_xy = cand_xy[keep]
        cell_w = weights[keep]
    else:
        # Bin CSV/GHSL points into exact 250 m cells
        bins: dict[tuple[int, int], float] = {}
        for i in range(len(d_xy)):
            ix = int(math.floor((d_xy[i, 0] - min_x) / CELL_SIZE_M))
            iy = int(math.floor((d_xy[i, 1] - min_y) / CELL_SIZE_M))
            bins[(ix, iy)] = bins.get((ix, iy), 0.0) + float(d_w[i])
        keys = sorted(bins.keys())
        cell_xy = np.array(
            [
                [min_x + (ix + 0.5) * CELL_SIZE_M, min_y + (iy + 0.5) * CELL_SIZE_M]
                for ix, iy in keys
            ],
            dtype=float,
        )
        cell_w = np.array([bins[k] for k in keys], dtype=float)

    served_tree = cKDTree(served_stop_xy)
    dist_served, _ = served_tree.query(cell_xy, k=1)
    covered = (cell_w > 0.0) & (dist_served <= float(walk_radius_m))

    total_d = float(cell_w.sum())
    cov_d = float(cell_w[covered].sum())
    cov_share = cov_d / max(total_d, 1e-9)
    lats, lons = proj.to_latlon(cell_xy[:, 0], cell_xy[:, 1])

    return {
        "cell_xy": cell_xy,
        "cell_lat": lats,
        "cell_lon": lons,
        "cell_w": cell_w,
        "dist_served": dist_served,
        "covered": covered,
        "demand_total": total_d,
        "demand_covered": cov_d,
        "covered_share": cov_share,
    }


def _sample_polyline_stops(poly_xy: np.ndarray, spacing_m: float) -> list[np.ndarray]:
    """Sample stops deterministically every spacing_m meters along a polyline."""
    if len(poly_xy) < 2:
        return []
    pts: list[np.ndarray] = [poly_xy[0].copy()]
    accum = 0.0
    for i in range(len(poly_xy) - 1):
        a = poly_xy[i]
        b = poly_xy[i + 1]
        seg = b - a
        seg_len = float(np.linalg.norm(seg))
        if seg_len < 1e-6:
            continue
        u = seg / seg_len
        pos = spacing_m - accum
        while pos <= seg_len + 1e-6:
            pts.append(a + u * min(pos, seg_len))
            pos += spacing_m
        leftover = seg_len - (pos - spacing_m)
        accum = max(0.0, leftover)
    if float(np.linalg.norm(pts[-1] - poly_xy[-1])) > 0.35 * spacing_m:
        pts.append(poly_xy[-1].copy())
    return pts


def _cluster_uncovered(
    uncov_xy: np.ndarray,
    uncov_w: np.ndarray,
    method: str = "kmeans",
) -> list[np.ndarray]:
    """Cluster uncovered cells via KMeans (k=15 default) or DBSCAN; return index arrays."""
    n = len(uncov_xy)
    if n == 0:
        return []
    if n <= 3:
        return [np.arange(n)]

    m = method.lower().strip()
    if m == "dbscan":
        labels = DBSCAN(eps=900.0, min_samples=3).fit_predict(uncov_xy)
        clusters = [np.where(labels == lbl)[0] for lbl in sorted(set(labels)) if lbl != -1]
        if clusters:
            return clusters

    k = min(15, max(1, n // 3))
    km = KMeans(n_clusters=k, random_state=42, n_init=10)
    labels = km.fit_predict(uncov_xy, sample_weight=uncov_w)
    return [np.where(labels == lbl)[0] for lbl in range(k) if np.any(labels == lbl)]


def _build_candidates(
    proj: TangentProj,
    clusters: list[np.ndarray],
    uncov_xy: np.ndarray,
    uncov_w: np.ndarray,
    served_stops: list[Stop],
    served_xy: np.ndarray,
    endpoint_xy: np.ndarray,
    endpoint_names: list[str],
    existing_route_xy: np.ndarray,
    stop_spacing_m: float,
    walk_radius_m: float,
    speed_kmh: float,
    headway_min: float,
    terminus_dwell_min: float,
    veh_year_usd: float,
) -> list[dict[str, Any]]:
    """Step 3: generate principal-axis and feeder corridors, filter by length and overlap."""
    existing_ref = existing_route_xy if len(existing_route_xy) > 0 else served_xy
    overlap_tree = cKDTree(existing_ref)
    served_tree = cKDTree(served_xy)

    candidates: list[dict[str, Any]] = []
    seen_geom: set[tuple[int, int, int, int]] = set()
    cid_num = 0

    def _add_candidate(kind: str, poly_xy: np.ndarray, ep_a: str, ep_b: str) -> None:
        nonlocal cid_num
        sampled = _sample_polyline_stops(poly_xy, float(stop_spacing_m))
        if len(sampled) < 3:
            return
        stop_xy = np.vstack(sampled)
        lats, lons = proj.to_latlon(stop_xy[:, 0], stop_xy[:, 1])
        length_km = sum(
            haversine_km(float(lats[i - 1]), float(lons[i - 1]), float(lats[i]), float(lons[i]))
            for i in range(1, len(lats))
        )
        if length_km < 4.0 or length_km > 25.0:
            return

        ov_dists, _ = overlap_tree.query(stop_xy, k=1)
        overlap_share = float(np.mean(ov_dists <= 200.0))
        if overlap_share > 0.60:
            return

        # Deduplicate near-identical corridors
        sig = (
            int(round(stop_xy[0, 0] / 300.0)),
            int(round(stop_xy[0, 1] / 300.0)),
            int(round(stop_xy[-1, 0] / 300.0)),
            int(round(stop_xy[-1, 1] / 300.0)),
        )
        sig_rev = (sig[2], sig[3], sig[0], sig[1])
        if sig in seen_geom or sig_rev in seen_geom:
            return
        seen_geom.add(sig)

        served_d, _ = served_tree.query(stop_xy, k=1)
        gain_solo, mask = corridor_gain(
            stop_xy,
            uncov_xy,
            uncov_w,
            np.zeros(len(uncov_xy), dtype=bool),
            walk_radius_m,
        )
        if gain_solo <= 0.0:
            return

        cid_num += 1
        vehs, rt_min = corridor_vehicles(length_km, speed_kmh, headway_min, terminus_dwell_min)
        cost_yr = float(vehs) * float(veh_year_usd)
        truly_new = int(np.sum(served_d > float(walk_radius_m)))

        stop_rows = [
            {
                "stop_id": f"NEW_C{cid_num}_{idx + 1}",
                "lat": round(float(lats[idx]), 6),
                "lon": round(float(lons[idx]), 6),
                "dist_to_existing_m": round(float(served_d[idx]), 1),
                "is_new": bool(served_d[idx] > float(walk_radius_m)),
            }
            for idx in range(len(lats))
        ]
        candidates.append(
            {
                "id": f"C{cid_num}",
                "kind": kind,
                "endpoints": f"{ep_a} <-> {ep_b}",
                "start_stop_name": ep_a,
                "end_stop_name": ep_b,
                "length_km": round(length_km, 2),
                "round_trip_min": rt_min,
                "new_stops": len(stop_rows),
                "truly_new_stops": truly_new,
                "overlap_share": round(overlap_share, 3),
                "demand_covered": round(gain_solo, 1),
                "vehicles": vehs,
                "cost_year_usd": round(cost_yr, 0),
                "stops": stop_rows,
                "coords": [[float(lats[i]), float(lons[i])] for i in range(len(lats))],
                "_mask": mask,
            }
        )

    for idxs in clusters:
        pts = uncov_xy[idxs]
        ws = uncov_w[idxs]
        wsum = max(float(ws.sum()), 1e-9)
        mu = np.sum(pts * ws[:, None], axis=0) / wsum
        centered = pts - mu
        if len(pts) >= 2:
            cov = (centered * ws[:, None]).T @ centered / wsum
            eigvals, eigvecs = np.linalg.eigh(cov)
            u = eigvecs[:, int(np.argmax(eigvals))]
        else:
            u = np.array([1.0, 0.0], dtype=float)
        if np.linalg.norm(u) < 1e-9:
            u = np.array([1.0, 0.0], dtype=float)
        u = u / np.linalg.norm(u)

        proj_u = centered @ u
        p_min = mu + float(np.min(proj_u)) * u
        p_max = mu + float(np.max(proj_u)) * u

        # Nearest existing stops along opposing sides of principal axis
        s_rel = served_xy - mu
        s_proj = s_rel @ u
        neg_idx = np.where(s_proj <= -300.0)[0]
        pos_idx = np.where(s_proj >= 300.0)[0]
        if len(neg_idx) > 0 and len(pos_idx) > 0:
            s_a_idx = int(neg_idx[np.argmin(np.linalg.norm(served_xy[neg_idx] - p_min, axis=1))])
            s_b_idx = int(pos_idx[np.argmin(np.linalg.norm(served_xy[pos_idx] - p_max, axis=1))])
            if s_a_idx != s_b_idx:
                poly_pa = np.vstack([served_xy[s_a_idx], p_min, mu, p_max, served_xy[s_b_idx]])
                _add_candidate(
                    "principal_axis",
                    poly_pa,
                    served_stops[s_a_idx].name,
                    served_stops[s_b_idx].name,
                )

                # If shortest stop span < 4.5 km, also build an extended crosstown line through mu
                span_km = float(np.linalg.norm(served_xy[s_b_idx] - served_xy[s_a_idx])) / 1000.0
                if span_km < 5.0 and len(neg_idx) > 1 and len(pos_idx) > 1:
                    far_neg = np.where(s_proj <= -2500.0)[0]
                    far_pos = np.where(s_proj >= 2500.0)[0]
                    sa2 = int(far_neg[np.argmin(np.linalg.norm(served_xy[far_neg] - p_min, axis=1))]) if len(far_neg) else s_a_idx
                    sb2 = int(far_pos[np.argmin(np.linalg.norm(served_xy[far_pos] - p_max, axis=1))]) if len(far_pos) else s_b_idx
                    if sa2 != sb2 and (sa2 != s_a_idx or sb2 != s_b_idx):
                        poly_ext = np.vstack([served_xy[sa2], p_min, mu, p_max, served_xy[sb2]])
                        _add_candidate(
                            "principal_axis",
                            poly_ext,
                            served_stops[sa2].name,
                            served_stops[sb2].name,
                        )

        # Direct feeder from cluster farthest point to nearest existing route endpoint
        far_pt = pts[int(np.argmax(np.linalg.norm(pts - mu, axis=1)))]
        ep_idx = int(np.argmin(np.linalg.norm(endpoint_xy - far_pt, axis=1)))
        ep_xy = endpoint_xy[ep_idx]
        vec_ep = far_pt - ep_xy
        dist_ep = float(np.linalg.norm(vec_ep))
        if dist_ep >= 1500.0:
            if dist_ep < 4200.0:
                far_pt = ep_xy + (vec_ep / dist_ep) * 4500.0
            lat_f, lon_f = proj.point_to_latlon(float(far_pt[0]), float(far_pt[1]))
            poly_fd = np.vstack([ep_xy, mu if dist_ep > 4500.0 else 0.5 * (ep_xy + far_pt), far_pt])
            _add_candidate(
                "feeder",
                poly_fd,
                endpoint_names[ep_idx],
                f"Cluster ({lat_f:.3f}, {lon_f:.3f})",
            )

    return candidates


def greedy_select_corridors(
    candidates: list[dict[str, Any]],
    uncov_weights: np.ndarray,
    budget_vehicles: int = 5,
    max_routes: int = 3,
    min_gain_floor: float = 1e-6,
    local_search: bool = True,
) -> list[dict[str, Any]]:
    """Step 6: Submodular greedy gain/vehicle within budget + 1-pass swap local search."""
    if not candidates or budget_vehicles <= 0 or max_routes <= 0:
        return []

    n_cells = len(uncov_weights)
    chosen_idx: list[int] = []
    covered = np.zeros(n_cells, dtype=bool)
    rem_budget = int(budget_vehicles)

    while len(chosen_idx) < int(max_routes) and rem_budget > 0:
        best_i: int | None = None
        best_score = (-1.0, -1.0, 0, "")
        for i, c in enumerate(candidates):
            if i in chosen_idx or c["vehicles"] > rem_budget:
                continue
            marg_mask = c["_mask"] & (~covered)
            g = float(uncov_weights[marg_mask].sum())
            if g <= min_gain_floor:
                continue
            score = (g / float(c["vehicles"]), g, -int(c["vehicles"]), c["id"])
            if score > best_score:
                best_score = score
                best_i = i
        if best_i is None:
            break
        chosen_idx.append(best_i)
        covered |= candidates[best_i]["_mask"]
        rem_budget -= int(candidates[best_i]["vehicles"])

    if not chosen_idx:
        return []

    def _eval_set(indices: list[int]) -> tuple[float, int]:
        m = np.zeros(n_cells, dtype=bool)
        v = 0
        for idx in indices:
            m |= candidates[idx]["_mask"]
            v += int(candidates[idx]["vehicles"])
        return float(uncov_weights[m].sum()), v

    if local_search and len(candidates) > len(chosen_idx):
        cur_gain, cur_veh = _eval_set(chosen_idx)
        cur_ratio = cur_gain / max(cur_veh, 1)
        improved = False
        best_swap: tuple[int, int] | None = None
        best_swap_ratio = cur_ratio

        chosen_set = set(chosen_idx)
        for pos, out_i in enumerate(chosen_idx):
            avail_budget = rem_budget + int(candidates[out_i]["vehicles"])
            for in_i, cand in enumerate(candidates):
                if in_i in chosen_set or int(cand["vehicles"]) > avail_budget:
                    continue
                trial = list(chosen_idx)
                trial[pos] = in_i
                t_gain, t_veh = _eval_set(trial)
                t_ratio = t_gain / max(t_veh, 1)
                if t_ratio > best_swap_ratio + 1e-9:
                    best_swap_ratio = t_ratio
                    best_swap = (pos, in_i)
                    improved = True
        if improved and best_swap is not None:
            chosen_idx[best_swap[0]] = best_swap[1]

    # Compute sequential marginal gains in final selected order
    out: list[dict[str, Any]] = []
    running_cov = np.zeros(n_cells, dtype=bool)
    for rank, idx in enumerate(chosen_idx, start=1):
        c = dict(candidates[idx])
        c.pop("_mask", None)
        marg_mask = candidates[idx]["_mask"] & (~running_cov)
        gain_val = float(uncov_weights[marg_mask].sum())
        running_cov |= candidates[idx]["_mask"]
        c["rank"] = rank
        c["corridor_id"] = f"R{rank}"
        c["gain"] = round(gain_val, 1)
        c["gain_per_vehicle"] = round(gain_val / max(int(c["vehicles"]), 1), 1)
        c["cost_per_1k_reached"] = (
            round(float(c["cost_year_usd"]) / (gain_val / 1000.0), 0)
            if gain_val > 1e-6
            else None
        )
        out.append(c)
    return out


def exact_select_corridors(
    candidates: list[dict[str, Any]],
    uncov_weights: np.ndarray,
    budget_vehicles: int = 5,
    max_routes: int = 3,
    min_gain_floor: float = 1e-6,
    time_limit_s: float = 5.0,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Select optimal subset of candidate corridors under budget/count caps via exact CP-SAT (single worker)."""
    if not candidates or budget_vehicles <= 0 or max_routes <= 0:
        return [], {
            "method": "exact_cpsat",
            "solver_status": "OPTIMAL",
            "optimal_within_candidate_set": True,
            "objective": 0.0,
        }

    # Large-instance fallback strictly labeled as non-exact greedy
    if len(candidates) > 200 or len(uncov_weights) > 25000:
        chosen_g = greedy_select_corridors(
            candidates,
            uncov_weights,
            budget_vehicles=budget_vehicles,
            max_routes=max_routes,
            min_gain_floor=min_gain_floor,
        )
        obj_g = float(sum(float(c.get("gain", 0.0)) for c in chosen_g))
        return chosen_g, {
            "method": "greedy_large_instance_fallback",
            "solver_status": "HEURISTIC",
            "optimal_within_candidate_set": False,
            "objective": round(obj_g, 2),
        }

    from ortools.sat.python import cp_model

    n_cand = len(candidates)
    n_cells = len(uncov_weights)
    if n_cells == 0:
        return [], {
            "method": "exact_cpsat",
            "solver_status": "OPTIMAL",
            "optimal_within_candidate_set": True,
            "objective": 0.0,
        }

    # Compress demand cells with identical covering-corridor subsets (exact bitmask aggregation)
    cover_mat = np.column_stack([np.asarray(c["_mask"], dtype=bool) for c in candidates])
    group_weights: dict[tuple[int, ...], float] = {}
    for cell_idx in range(n_cells):
        w = float(uncov_weights[cell_idx])
        if w <= 0.0:
            continue
        cov_cands = tuple(int(c_i) for c_i in np.flatnonzero(cover_mat[cell_idx]))
        if cov_cands:
            group_weights[cov_cands] = group_weights.get(cov_cands, 0.0) + w

    if not group_weights:
        return [], {
            "method": "exact_cpsat",
            "solver_status": "OPTIMAL",
            "optimal_within_candidate_set": True,
            "objective": 0.0,
        }

    model = cp_model.CpModel()
    x = [model.NewBoolVar(f"x_{c}") for c in range(n_cand)]
    for c_idx, c_obj in enumerate(candidates):
        if int(c_obj["vehicles"]) > int(budget_vehicles) or float(uncov_weights[c_obj["_mask"]].sum()) <= min_gain_floor:
            model.Add(x[c_idx] == 0)

    model.Add(sum(int(candidates[c]["vehicles"]) * x[c] for c in range(n_cand)) <= int(budget_vehicles))
    model.Add(sum(x) <= int(max_routes))

    scale = 100.0
    obj_terms = []
    for g_idx, (cov_tup, gw) in enumerate(sorted(group_weights.items())):
        y_g = model.NewBoolVar(f"y_{g_idx}")
        model.Add(y_g <= sum(x[c] for c in cov_tup))
        w_int = max(1, int(round(gw * scale)))
        obj_terms.append(w_int * y_g)

    model.Maximize(sum(obj_terms))
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = 1
    solver.parameters.max_deterministic_time = float(time_limit_s)
    solver.parameters.random_seed = 42
    status = solver.Solve(model)
    status_name = solver.StatusName(status)

    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return [], {
            "method": "exact_cpsat",
            "solver_status": status_name,
            "optimal_within_candidate_set": False,
            "objective": 0.0,
        }

    chosen_idx = [c for c in range(n_cand) if solver.Value(x[c]) == 1]
    # Order chosen corridors deterministically by solo covered demand descending
    chosen_idx.sort(
        key=lambda ci: (
            -float(uncov_weights[candidates[ci]["_mask"]].sum()),
            int(candidates[ci]["vehicles"]),
            str(candidates[ci].get("id", ci)),
        )
    )
    out: list[dict[str, Any]] = []
    running_cov = np.zeros(n_cells, dtype=bool)
    for rank, ci in enumerate(chosen_idx, start=1):
        c = dict(candidates[ci])
        c.pop("_mask", None)
        marg_mask = candidates[ci]["_mask"] & (~running_cov)
        gain_val = float(uncov_weights[marg_mask].sum())
        running_cov |= candidates[ci]["_mask"]
        c["rank"] = rank
        c["corridor_id"] = f"R{rank}"
        c["gain"] = round(gain_val, 1)
        c["gain_per_vehicle"] = round(gain_val / max(int(c["vehicles"]), 1), 1)
        c["cost_per_1k_reached"] = (
            round(float(c["cost_year_usd"]) / (gain_val / 1000.0), 0)
            if gain_val > 1e-6
            else None
        )
        out.append(c)

    exact_obj = float(uncov_weights[running_cov].sum()) if chosen_idx else 0.0
    sel_meta = {
        "method": "exact_cpsat",
        "solver_status": status_name,
        "optimal_within_candidate_set": bool(status == cp_model.OPTIMAL),
        "objective": round(exact_obj, 2),
    }
    return out, sel_meta


POPULATION_SOURCES: dict[str, str] = {
    "madison_census2020_blocks.csv": (
        "US Census Bureau, 2020 Decennial Census (P.L. 94-171) block POP100 via TIGERweb "
        "tigerWMS_Census2020 layer 10 (public domain); see data/SOURCES.md"
    ),
}


def compute_coverage(
    stops: list[Stop],
    trips: list[Trip],
    *,
    demand_spec: str | Path | None = None,
    feed_path: str | Path | None = None,
    service_date: str | None = None,
    walk_radius_m: float = 400.0,
    stop_spacing_m: float = 400.0,
    budget_vehicles: int = 5,
    max_routes: int = 3,
    headway_min: float = 15.0,
    speed_kmh: float = 20.0,
    cfg: dict[str, Any] | None = None,
    data_dir: str | Path = "data",
    cluster_method: str = "kmeans",
    served_stop_ids_override: set[str] | None = None,
) -> dict[str, Any]:
    """Run full Part 3 coverage evaluation + greedy/local-search corridor suggestion."""
    if not stops:
        raise ValueError("Cannot compute coverage without stops.")
    cfg_use = cfg or DEFAULT_CONFIG
    veh_year_usd = float(cfg_use.get("cost", {}).get("vehicle_year_usd", 300_000))
    dwell_min = (
        float(cfg_use.get("rules", {}).get("min_layover_s", 300)) + float(cfg_use.get("rules", {}).get("recovery_s", 0))
    ) / 60.0

    cov_warnings: list[str] = []
    demand_pts, demand_source, demand_note = load_demand_points(demand_spec, data_dir=data_dir)
    served_ids = (
        set(served_stop_ids_override)
        if served_stop_ids_override is not None
        else _served_stop_ids(stops, trips, feed_path, service_date, warnings_out=cov_warnings)
    )
    served_stops = [s for s in stops if s.id in served_ids] or list(stops)

    clat = sum(s.lat for s in stops) / len(stops)
    clon = sum(s.lon for s in stops) / len(stops)
    proj = TangentProj(lat0=clat, lon0=clon)

    all_stop_xy = proj.to_xy(
        np.array([s.lat for s in stops], dtype=float),
        np.array([s.lon for s in stops], dtype=float),
    )
    served_xy = proj.to_xy(
        np.array([s.lat for s in served_stops], dtype=float),
        np.array([s.lon for s in served_stops], dtype=float),
    )

    clip_note = None
    if demand_pts:
        # Clip population to the transit service area: stop-network bounding box + 1.5 km.
        d_arr = np.array(demand_pts, dtype=float)
        d_xy = proj.to_xy(d_arr[:, 0], d_arr[:, 1])
        lo = all_stop_xy.min(axis=0) - 1500.0
        hi = all_stop_xy.max(axis=0) + 1500.0
        keep = np.all((d_xy >= lo) & (d_xy <= hi), axis=1)
        tot_all = float(d_arr[:, 2].sum())
        demand_pts = [tuple(map(float, r)) for r in d_arr[keep]]
        clip_note = (
            f"clipped to stop bounding box + 1.5 km: {int(keep.sum())}/{len(keep)} points, "
            f"{float(d_arr[keep, 2].sum()):,.0f} of {tot_all:,.0f} weight"
        )

    grid = _build_grid_and_demand(
        proj,
        all_stop_xy,
        served_xy,
        demand_pts,
        demand_source,
        walk_radius_m,
    )
    # Always also compute the stop-density proxy share, reported as stop_access_share (never as people).
    if demand_source == "proxy":
        stop_access_share = round(float(grid["covered_share"]), 4)
    else:
        stop_access_share = round(
            float(_build_grid_and_demand(proj, all_stop_xy, served_xy, [], "proxy", walk_radius_m)["covered_share"]), 4
        )

    # Existing route polylines & route endpoints for feeder grounding and overlap filtering
    existing_routes: list[dict[str, Any]] = []
    if feed_path and Path(feed_path).exists():
        try:
            existing_routes = load_route_shapes(feed_path, date_str=service_date, max_points_per_shape=60)
        except Exception as exc:
            msg = f"coverage: route shape load failed for {feed_path} ({exc}); overlap filtering used served stop points."
            _LOGGER.warning(msg)
            cov_warnings.append(msg)
            existing_routes = []

    if existing_routes:
        flat_ll = [pt for rt in existing_routes for pt in rt["coords"]]
        existing_route_xy = proj.to_xy(
            np.array([p[0] for p in flat_ll], dtype=float),
            np.array([p[1] for p in flat_ll], dtype=float),
        )
    else:
        existing_route_xy = served_xy

    stop_by_id = {s.id: s for s in stops}
    ep_ids = sorted({t.start_stop for t in trips} | {t.end_stop for t in trips})
    ep_stops = [stop_by_id[sid] for sid in ep_ids if sid in stop_by_id] or served_stops
    endpoint_xy = proj.to_xy(
        np.array([s.lat for s in ep_stops], dtype=float),
        np.array([s.lon for s in ep_stops], dtype=float),
    )
    endpoint_names = [s.name for s in ep_stops]

    uncov_mask = (~grid["covered"]) & (grid["cell_w"] > 0.0)
    uncov_xy = grid["cell_xy"][uncov_mask]
    uncov_w = grid["cell_w"][uncov_mask]

    clusters = _cluster_uncovered(uncov_xy, uncov_w, method=cluster_method)
    candidates = _build_candidates(
        proj=proj,
        clusters=clusters,
        uncov_xy=uncov_xy,
        uncov_w=uncov_w,
        served_stops=served_stops,
        served_xy=served_xy,
        endpoint_xy=endpoint_xy,
        endpoint_names=endpoint_names,
        existing_route_xy=existing_route_xy,
        stop_spacing_m=stop_spacing_m,
        walk_radius_m=walk_radius_m,
        speed_kmh=speed_kmh,
        headway_min=headway_min,
        terminus_dwell_min=dwell_min,
        veh_year_usd=veh_year_usd,
    )

    chosen, sel_meta = exact_select_corridors(
        candidates=candidates,
        uncov_weights=uncov_w,
        budget_vehicles=budget_vehicles,
        max_routes=max_routes,
    )

    demand_added = sum(float(c["gain"]) for c in chosen)
    vehicles_added = sum(int(c["vehicles"]) for c in chosen)
    total_d = float(grid["demand_total"])
    cov_before = float(grid["demand_covered"])
    cov_share_before = round(float(grid["covered_share"]), 4)
    cov_share_after = round(min(1.0, (cov_before + demand_added) / max(total_d, 1e-9)), 4)
    gpv = round(demand_added / max(vehicles_added, 1), 2) if vehicles_added > 0 else 0.0

    # Downsample grid cells cleanly for lightweight JSON + PyDeck rendering
    uncov_lats = grid["cell_lat"][uncov_mask]
    uncov_lons = grid["cell_lon"][uncov_mask]
    uncov_ws = grid["cell_w"][uncov_mask]
    order = np.argsort(-uncov_ws)[:1500]
    uncovered_cells = [
        {
            "lat": round(float(uncov_lats[i]), 6),
            "lon": round(float(uncov_lons[i]), 6),
            "weight": round(float(uncov_ws[i]), 2),
        }
        for i in order
    ]

    clean_candidates = []
    for c in candidates:
        cc = dict(c)
        cc.pop("_mask", None)
        clean_candidates.append(cc)

    coverage_metrics = {
        "demand_total": round(total_d, 1),
        "demand_covered": round(cov_before, 1),
        "covered_share": cov_share_before,
        "walk_radius_m": int(round(walk_radius_m)),
        "demand_source": demand_source,
        "resolution_m": int(CELL_SIZE_M),
        "source_url": POPULATION_SOURCES.get(Path(str(demand_spec)).name) if demand_spec else None,
        "covered_share_population": cov_share_before if demand_source == "population" else None,
        "stop_access_share": stop_access_share,
        "demand_clip": clip_note,
        "metric_name": "covered_share_population" if demand_source == "population" else "stop_access_share",
    }
    routes_metrics = {
        "candidates": len(candidates),
        "chosen": len(chosen),
        "vehicles_added": int(vehicles_added),
        "coverage_share_after": cov_share_after,
        "gain_per_vehicle": gpv,
        "selection": sel_meta,
    }

    return {
        "coverage": coverage_metrics,
        "routes": routes_metrics,
        "demand_note": demand_note,
        "warnings": cov_warnings,
        "params": {
            "walk_radius_m": int(round(walk_radius_m)),
            "stop_spacing_m": int(round(stop_spacing_m)),
            "budget_vehicles": int(budget_vehicles),
            "max_routes": int(max_routes),
            "headway_min": float(headway_min),
            "speed_kmh": float(speed_kmh),
            "terminus_dwell_min": round(dwell_min, 2),
            "cluster_method": cluster_method,
        },
        "center": [round(clat, 6), round(clon, 6)],
        "served_stops": [
            {"id": s.id, "name": s.name, "lat": round(s.lat, 6), "lon": round(s.lon, 6)}
            for s in served_stops
        ],
        "existing_routes": existing_routes[:150],
        "uncovered_cells": uncovered_cells,
        "corridors": chosen,
        "all_candidates": clean_candidates,
    }
