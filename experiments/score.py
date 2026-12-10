"""Compute score_v1 objective J from metrics.json (spec §12.6)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from fleetkit.metrics import score_v1


def score_metrics_payload(data: dict[str, Any]) -> list[dict[str, Any]]:
    runs = data["runs"] if "runs" in data and isinstance(data["runs"], list) else [data]
    out: list[dict[str, Any]] = []
    for m in runs:
        j = score_v1(
            vehicles=int(m["chains"]),
            lb=int(m["vehicles_lb"]),
            deadhead_km=float(m["deadhead_km"]),
            in_service_km=float(m["in_service_km"]),
            spares_p95=int(m["spares_p95"]),
            solve_s=float(m["solve_s"]),
            legal=bool(m["legal"]),
        )
        out.append({"run_id": m["run_id"], "objective_J": j, "legal": bool(m["legal"])})
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score a metrics.json file using score_v1")
    parser.add_argument("--metrics", required=True, help="Path to metrics.json")
    args = parser.parse_args(argv)

    data = json.loads(Path(args.metrics).read_text(encoding="utf-8"))
    for row in score_metrics_payload(data):
        print(f"{row['run_id']}: score_v1 J = {row['objective_J']:.3f} (legal={row['legal']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
