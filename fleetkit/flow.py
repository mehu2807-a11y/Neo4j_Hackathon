"""Minimum path cover by min-cost flow and assignment cross-check (spec §9.4)."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import networkx as nx
import numpy as np
from ortools.graph.python import min_cost_flow
from scipy.optimize import linear_sum_assignment

from fleetkit.model import ArcSet, NetworkContext, build_arcs, compact_arcs_for_store


@dataclass
class MatchingResult:
    next_idx: np.ndarray  # (n,) int32, next trip index or -1
    matched: int
    chains: int
    cost_centi: int
    seconds: float
    solver: str


def solve_min_cost_flow(arcs: ArcSet) -> MatchingResult:
    """Fast bipartite min-cost path cover via OR-Tools SimpleMinCostFlow (network simplex/cost-scaling)."""
    t0 = time.perf_counter()
    n = arcs.n
    if n == 0:
        return MatchingResult(np.zeros(0, dtype=np.int32), 0, 0, 0, 0.0, "network_simplex")

    max_c = int(arcs.cost_centi.max()) if len(arcs.cost_centi) else 0
    big_cost = (max_c + 1) * n + 1000
    smcf = min_cost_flow.SimpleMinCostFlow()
    src, sink = 0, 2 * n + 1

    for i in range(n):
        smcf.add_arc_with_capacity_and_unit_cost(src, 1 + i, 1, 0)
        smcf.add_arc_with_capacity_and_unit_cost(1 + i, sink, 1, big_cost)
        smcf.add_arc_with_capacity_and_unit_cost(1 + n + i, sink, 1, 0)

    arc_start = smcf.num_arcs()
    for u, v, c in zip(arcs.from_idx.tolist(), arcs.to_idx.tolist(), arcs.cost_centi.tolist()):
        smcf.add_arc_with_capacity_and_unit_cost(1 + u, 1 + n + v, 1, c)

    smcf.set_node_supply(src, n)
    smcf.set_node_supply(sink, -n)
    status = smcf.solve()
    if status != smcf.OPTIMAL:
        raise RuntimeError(f"SimpleMinCostFlow failed with status={status}")

    next_idx = np.full(n, -1, dtype=np.int32)
    matched = 0
    total_cost = 0
    for a in range(arc_start, smcf.num_arcs()):
        if smcf.flow(a) > 0:
            u = smcf.tail(a) - 1
            v = smcf.head(a) - 1 - n
            next_idx[u] = v
            matched += 1
            total_cost += int(smcf.unit_cost(a))

    return MatchingResult(
        next_idx=next_idx,
        matched=matched,
        chains=n - matched,
        cost_centi=total_cost,
        seconds=round(time.perf_counter() - t0, 4),
        solver="network_simplex",
    )


def solve_networkx_flow(arcs: ArcSet) -> MatchingResult:
    """Reference NetworkX min_cost_flow solver for bipartite path cover."""
    t0 = time.perf_counter()
    n = arcs.n
    if n == 0:
        return MatchingResult(np.zeros(0, dtype=np.int32), 0, 0, 0, 0.0, "networkx_min_cost_flow")

    max_c = int(arcs.cost_centi.max()) if len(arcs.cost_centi) else 0
    big_cost = (max_c + 1) * n + 1000
    g = nx.DiGraph()
    g.add_node("S", demand=-n)
    g.add_node("T", demand=n)
    g.add_edges_from([("S", f"L{i}", {"capacity": 1, "weight": 0}) for i in range(n)])
    g.add_edges_from([(f"L{i}", "T", {"capacity": 1, "weight": big_cost}) for i in range(n)])
    g.add_edges_from([(f"R{j}", "T", {"capacity": 1, "weight": 0}) for j in range(n)])
    g.add_edges_from(
        [(f"L{u}", f"R{v}", {"capacity": 1, "weight": c}) for u, v, c in zip(arcs.from_idx.tolist(), arcs.to_idx.tolist(), arcs.cost_centi.tolist())]
    )
    flow_dict = nx.min_cost_flow(g)
    next_idx = np.full(n, -1, dtype=np.int32)
    matched = 0
    total_cost = 0
    for i in range(n):
        for dst, fl in flow_dict[f"L{i}"].items():
            if fl == 1 and dst != "T":
                j = int(dst[1:])
                next_idx[i] = j
                matched += 1
                total_cost += int(g[f"L{i}"][dst]["weight"])
    return MatchingResult(
        next_idx=next_idx,
        matched=matched,
        chains=n - matched,
        cost_centi=total_cost,
        seconds=round(time.perf_counter() - t0, 4),
        solver="networkx_min_cost_flow",
    )


def solve_assignment(arcs: ArcSet) -> MatchingResult:
    """Second solver: scipy.optimize.linear_sum_assignment cross-check (T05)."""
    t0 = time.perf_counter()
    n = arcs.n
    if n == 0:
        return MatchingResult(np.zeros(0, dtype=np.int32), 0, 0, 0, 0.0, "assignment")

    max_c = int(arcs.cost_centi.max()) if len(arcs.cost_centi) else 0
    big_cost = (max_c + 1) * n + 1000
    mat = np.full((n, n), big_cost, dtype=np.int64)
    mat[arcs.from_idx, arcs.to_idx] = arcs.cost_centi
    r_ind, c_ind = linear_sum_assignment(mat)
    next_idx = np.full(n, -1, dtype=np.int32)
    matched = 0
    total_cost = 0
    for r, c in zip(r_ind.tolist(), c_ind.tolist()):
        val = int(mat[r, c])
        if val < big_cost:
            next_idx[r] = c
            matched += 1
            total_cost += val
    return MatchingResult(
        next_idx=next_idx,
        matched=matched,
        chains=n - matched,
        cost_centi=total_cost,
        seconds=round(time.perf_counter() - t0, 4),
        solver="assignment",
    )


def max_bipartite_matching(arcs: ArcSet) -> int:
    """Pure cardinality Hopcroft-Karp maximum matching (used by path-cover lower bound)."""
    n = arcs.n
    if n == 0 or len(arcs.from_idx) == 0:
        return 0
    g = nx.Graph()
    left_nodes = [f"L{i}" for i in range(n)]
    right_nodes = [f"R{j}" for j in range(n)]
    g.add_nodes_from(left_nodes, bipartite=0)
    g.add_nodes_from(right_nodes, bipartite=1)
    g.add_edges_from([(f"L{u}", f"R{v}") for u, v in zip(arcs.from_idx.tolist(), arcs.to_idx.tolist())])
    matching = nx.bipartite.hopcroft_karp_matching(g, top_nodes=left_nodes)
    return sum(1 for k in left_nodes if k in matching)


def chains_from_matching(next_idx: np.ndarray) -> list[list[int]]:
    """Extract time-ordered trip chains from successor array next_idx."""
    n = len(next_idx)
    has_prev = np.zeros(n, dtype=bool)
    for nxt in next_idx.tolist():
        if nxt >= 0:
            has_prev[nxt] = True
    chains: list[list[int]] = []
    for i in range(n):
        if has_prev[i]:
            continue
        chain: list[int] = []
        k = i
        while k >= 0:
            chain.append(int(k))
            k = int(next_idx[k])
        chains.append(chain)
    return chains


@dataclass
class FlowState:
    ctx: NetworkContext
    arcs: ArcSet
    matching: MatchingResult
    chains: list[list[int]]
    cross_check: MatchingResult | None
    graph_seconds: float
    solve_seconds: float
    graph_meta: dict[str, Any] | None = None


def prepare_flow(
    ctx: NetworkContext,
    cfg: dict[str, Any],
    cross_check: bool = False,
    *,
    store_path: str | Path | None = None,
    db: Any | None = None,
    allow_in_memory: bool = True,
) -> FlowState:
    """Retrieve candidate arcs from Relate store (default when store/db provided) or explicit in-memory fallback, then solve path cover."""
    t0 = time.perf_counter()
    graph_meta: dict[str, Any] = {}
    if db is not None or store_path is not None:
        from fleetkit.graph import open_store
        from fleetkit.graphrepo import get_candidate_arcs_as_arcset

        own_conn = False
        conn = db
        if conn is None:
            conn = open_store(store_path)  # type: ignore[arg-type]
            own_conn = True
        try:
            arcs, dep_sum, repo_meta = get_candidate_arcs_as_arcset(conn, ctx, ctx.service_date)
        finally:
            if own_conn:
                conn.close()
        graph_meta = {**repo_meta, **dep_sum}
    else:
        if not allow_in_memory:
            raise RuntimeError("Relate store/db required when allow_in_memory=False (no silent fallback).")
        # For very large timetables (>2500 trips), cap wait at 1h and compact top-60 arcs/trip for O(n) memory & speed
        if len(ctx.trips) > 2500:
            arcs = compact_arcs_for_store(build_arcs(ctx, max_wait_s=3600), top_k=60)
        else:
            arcs = build_arcs(ctx)
        graph_meta = {
            "source": "in_memory_explicit",
            "arcs_store": len(arcs.from_idx),
            "arcs_used": len(arcs.from_idx),
            "nodes_queried": 0,
            "rels_queried": 0,
            "query_s": 0.0,
        }
    graph_s = round(time.perf_counter() - t0, 4)

    solver_name = str(cfg["model"].get("flow_solver", "network_simplex"))
    if solver_name == "assignment":
        matching = solve_assignment(arcs)
        cc = solve_min_cost_flow(arcs) if cross_check else None
    else:
        matching = solve_min_cost_flow(arcs)
        cc = solve_assignment(arcs) if cross_check else None

    if cc is not None and cc.chains != matching.chains:
        raise AssertionError(f"Flow solver mismatch: {matching.solver}={matching.chains} vs {cc.solver}={cc.chains}")

    return FlowState(
        ctx=ctx,
        arcs=arcs,
        matching=matching,
        chains=chains_from_matching(matching.next_idx),
        cross_check=cc,
        graph_seconds=graph_s,
        solve_seconds=matching.seconds,
        graph_meta=graph_meta,
    )
