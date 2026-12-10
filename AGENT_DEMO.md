# FleetKit Agent & Cypher Q&A Guide

FleetKit provides a lightweight, offline-safe natural-language query router over the embedded Relate (`.rl`) store, plus strict read-only Cypher execution safeguards.

## 1. Deterministic Planner Q&A CLI (`fleetkit ask`)

No LLM API key or external service is required. Six planner intents map deterministically to parameterized read-only `.cypher` scripts in `cypher/`:

```bash
# Fleet size explanation
fleetkit ask "Why does the weekday plan need 153 vehicles?" --store stores/madison.rl --date 2026-12-10

# Highest-cost binding operating rule
fleetkit ask "Which rule costs the most vehicles?" --store stores/madison.rl --date 2026-12-10

# Depot closure impact traversal
fleetkit ask "What happens if Depot D2 closes?" --store stores/madison.rl --date 2026-12-10

# Trip coverage and connectivity gaps
fleetkit ask "Are there uncovered trips or connectivity gaps?" --store stores/madison.rl --date 2026-12-10
```

Each response returns structured JSON containing:
- `question`: original question
- `supported` / `intent`: whether it matches a supported deterministic template
- `cypher_name` / `cypher`: exact `.cypher` file and query executed
- `parameters`: bound parameters (`$date`, `$depot_id`, `$scenario`, etc.)
- `row_count` / `rows`: bounded result rows (at most 50)
- `answer`: plain-English summary citing exact graph entities
- `evidence_ids`: entity IDs backing the answer

## 2. Read-Only Safety Guard (`db.classify()`)

Custom Cypher passed via `fleetkit ask "..." --cypher "..."` or `execute_readonly_cypher()` is validated before execution:
1. Regex check rejects mutating or schema clauses (`CREATE`, `MERGE`, `DELETE`, `DETACH`, `SET`, `REMOVE`, `DROP`, `ALTER`, `CALL`, `LOAD CSV`).
2. `relate.Connection.classify(stmt, params)` inspects the parsed statement AST; anything whose `query_type != 'r'` raises `ValueError`.
3. Output rows are strictly bounded (`<= 50` rows).

## 3. Documented Relate Agent Skill Integration

If using an external coding agent alongside the Relate CLI (per `https://relatedb.ai/docs/`):

```powershell
# Windows Relate CLI installer (optional)
irm https://relatedb.ai/install.ps1 | iex

# Install the documented Relate agent skill for supported agents
relate skill install --agent cursor
# or --agent claude-code / windsurf
```

When using Relate's standalone CLI on FleetKit's embedded store (copy first if experimenting interactively):
```bash
relate query --classify "MATCH (r:Rule)-[b:BINDS]->(c:Chain) RETURN r.id, max(b.cost_vehicles)"
```

## 4. Known Limits

- Without an external LLM / MCP bridge, `fleetkit ask` handles only the 6 supported planner templates listed in `fleetkit/agent.py` (`SUPPORTED_QUESTION_TYPES`). Out-of-scope prompts return `supported: false` honestly rather than fabricating Cypher or answers.
- Financial rule prices reported from `(:Rule)-[:BINDS]` remain illustrative estimates scaled by `cost.vehicle_year_usd` unless customized.
