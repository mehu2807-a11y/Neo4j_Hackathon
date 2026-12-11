"""Configuration loading, locked-rule verification, and core time/geo utilities."""

from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
import math
from pathlib import Path
from typing import Any

import yaml

EARTH_RADIUS_KM = 6371.0088

DEFAULT_CONFIG: dict[str, Any] = {
    "rules": {
        "min_layover_s": 300,
        "transfer_stop_s": 120,
        "max_drive_before_break_s": 16200,
        "break_len_s": 2700,
        "max_drive_day_s": 32400,
        "require_depot_start_end": True,
        "require_same_depot": True,
        "vehicle_range_km": 400,
        "spare_percentile": 95,
        "max_spread_s": 46800,
        "recovery_s": 300,
        "break_window_start_s": 39600,
        "break_window_len_s": 0,
    },
    "model": {
        "deadhead_speed_kmh": 24,
        "time_factor": 1.2,
        "max_deadhead_s": 3600,
        "km_to_s": 95,
        "alpha": 0.72,
        "same_route_bonus": 0.12,
        "same_stop_bonus": 0.08,
        "pair_bucket_min": 15,
        "repair_policy": "split_first_break",
        "flow_solver": "network_simplex",
        "ilp_time_limit_s": 60,
        "ilp_trip_cap": 250,
        "ilp_slice_routes": 4,
        "break_bonus_s": 480,
        "cross_peak_bonus_s": 240,
        "same_stop_flow_bonus_s": 240,
        "depot_saving_weight": 0.52,
        "slack_reg_weight": 0.10,
        "slack_target_s": 300,
        "cluster_lns_rounds": 3,
        "polish_work_budget": 1200000,
        "optimize_work_budget": 16.5,
        "use_osrm": False,
    },
    "sim": {
        "delay_mu": 4.5,
        "delay_sigma": 0.6,
        "n_sim": 200,
        "seed": 42,
    },
    "cost": {
        "vehicle_year_usd": 300000,
        "driver_hour_usd": 35,
        "fuel_km_usd": 0.45,
    },
    "electric": {
        "range_km": 220,
        "charge_min": 60,
        "charge_start_fraction": 0.35,
    },
    "scenario": {
        "cut_k": 5,
        "closed_depot": "auto",
    },
    "coverage": {
        "demand_files": {},
    },
    "experiment": {
        "determinism_recheck": True,
    },
}

RULES_TABLE: list[dict[str, Any]] = [
    {"id": "R1", "text": "Every trip is in exactly one chain", "kind": "policy", "unit": "bool", "key": "", "locked": True},
    {"id": "R2", "text": "A chain starts at a depot and ends at a depot", "kind": "policy", "unit": "bool", "key": "require_depot_start_end", "locked": True},
    {"id": "R3", "text": "Driving time in a chain is at most 4.5 hours before a break", "kind": "legal", "unit": "s", "key": "max_drive_before_break_s", "locked": True},
    {"id": "R4", "text": "A break of at least 45 minutes is taken after the driving limit", "kind": "legal", "unit": "s", "key": "break_len_s", "locked": True},
    {"id": "R5", "text": "Total driving in a day is at most 9 hours", "kind": "legal", "unit": "s", "key": "max_drive_day_s", "locked": True},
    {"id": "R6", "text": "Time between two trips is at least the deadhead plus 5 minutes", "kind": "policy", "unit": "s", "key": "min_layover_s", "locked": True},
    {"id": "R7", "text": "A vehicle covers at most its range in a day", "kind": "physical", "unit": "km", "key": "vehicle_range_km", "locked": True},
    {"id": "R8", "text": "A chain must return to its own depot", "kind": "policy", "unit": "bool", "key": "require_same_depot", "locked": True},
    {"id": "R9", "text": "No chain moves a vehicle between two depots", "kind": "policy", "unit": "bool", "key": "require_same_depot", "locked": True},
    {"id": "R10", "text": "Duty spread (pullout start to pullin end) is at most 13 hours", "kind": "legal", "unit": "s", "key": "max_spread_s", "locked": True},
    {"id": "R11", "text": "Recovery time of 5 minutes at the terminus after each trip, on top of the R6 margin", "kind": "policy", "unit": "s", "key": "recovery_s", "locked": True},
    {"id": "R12", "text": "Optional meal-break window: a duty spanning the window takes its break inside it (off when length is 0)", "kind": "policy", "unit": "s", "key": "break_window_len_s", "locked": True},
]

# Bumped whenever the rule set itself changes (R10-R12 added in model_version 2).
MODEL_VERSION = 2


def turn_margin_s(rules: dict[str, Any]) -> int:
    """Minimum idle between one trip's arrival (plus deadhead) and the next departure: R6 margin + R11 recovery."""
    return int(rules.get("min_layover_s", 300)) + int(rules.get("recovery_s", 0))


def locked_rules_hash(cfg: dict[str, Any]) -> str:
    """SHA-256 over the locked rules block (R1-R12 values) plus MODEL_VERSION."""
    payload = json.dumps({"model_version": MODEL_VERSION, "rules": cfg.get("rules", {})}, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _deep_merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(out.get(k), dict) and isinstance(v, dict):
            out[k] = _deep_merge(out[k], v)
        elif v is not None:
            out[k] = copy.deepcopy(v)
    return out


def load_config(path: str | Path | None = None, overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    """Load config.yaml merged on top of spec §16 defaults."""
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    cfg_path = Path(path) if path is not None else Path("config.yaml")
    if cfg_path.exists():
        raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
        if not isinstance(raw, dict):
            raise ValueError(f"Invalid config YAML at {cfg_path}")
        cfg = _deep_merge(cfg, raw)
    elif path is not None:
        raise FileNotFoundError(f"Config file not found: {cfg_path}")
    if overrides:
        cfg = _deep_merge(cfg, overrides)
    return cfg


def locked_rule_diffs(cfg: dict[str, Any]) -> list[str]:
    """Return any locked keys under rules.* or sim.seed that differ from defaults."""
    diffs: list[str] = []
    for k, default_val in DEFAULT_CONFIG["rules"].items():
        if cfg["rules"].get(k) != default_val:
            diffs.append(f"rules.{k}")
    if cfg["sim"].get("seed") != DEFAULT_CONFIG["sim"]["seed"]:
        diffs.append("sim.seed")
    return sorted(diffs)


def config_hash(cfg: dict[str, Any]) -> str:
    """Deterministic SHA-256 over canonicalized config JSON."""
    payload = json.dumps(cfg, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def parse_gtfs_time(text: str) -> int:
    """Convert GTFS HH:MM:SS (HH may exceed 23) to integer seconds."""
    s = str(text).strip()
    parts = s.split(":")
    if len(parts) != 3:
        raise ValueError(f"Invalid GTFS time: {text!r}")
    h, m, sec = int(parts[0]), int(parts[1]), int(parts[2])
    if h < 0 or m < 0 or m >= 60 or sec < 0 or sec >= 60:
        raise ValueError(f"Invalid GTFS time components: {text!r}")
    return h * 3600 + m * 60 + sec


def fmt_gtfs_time(seconds: int) -> str:
    """Format non-negative integer seconds as HH:MM:SS."""
    s = max(0, int(seconds))
    h = s // 3600
    m = (s % 3600) // 60
    sec = s % 60
    return f"{h:02d}:{m:02d}:{sec:02d}"


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in kilometers."""
    r = math.pi / 180.0
    dlat = (lat2 - lat1) * r
    dlon = (lon2 - lon1) * r
    a = (
        math.sin(dlat / 2.0) ** 2
        + math.cos(lat1 * r) * math.cos(lat2 * r) * math.sin(dlon / 2.0) ** 2
    )
    return 2.0 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(max(0.0, a))))


def day_type_of(date_str: str) -> str:
    """Return weekday, saturday, or sunday for YYYY-MM-DD."""
    d = dt.date.fromisoformat(date_str)
    wd = d.weekday()
    if wd == 5:
        return "saturday"
    if wd == 6:
        return "sunday"
    return "weekday"
