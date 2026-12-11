# Devpost submission text: FleetKit (Relate by Neo4j Hackathon: Context, Connected)

Repository: `https://github.com/mehu2807-a11y/Neo4j_Hackathon` (public; topics `relate`, `relate-neo4j-hackathon`).
Numbers in this file are filled from `results/*/metrics.json` by `scripts/sync_docs.py`; do not edit them by hand.

## Project name and tagline
**FleetKit**: why does this timetable need N buses, and which rule is to blame? A bus timetable, its "can follow" links, depots, driver rules and what-if plans in one embedded Relate graph.

## Inspiration
Transit schedulers are asked "why do we need this many buses?", "what does the 13-hour duty limit cost us?" and "what breaks if the north garage closes?". The answers usually sit in a solver nobody can question. The question is about connections (which trip can follow which, which depot can reach which trip, which rule stops two duties from merging), so we put those connections in a graph and made the scheduler read from it.

## What it does
- Loads a GTFS timetable into a Relate `.rl` file and writes every legal `CAN_FOLLOW` link (deadhead time, slack, same stop/route) and every `DEPOT_ACCESS` link (pull-out/pull-in time and feasibility).
- Builds a small legal fleet from those stored links under twelve rules (driving limits, breaks, 13 h duty spread, 5 min recovery, depot return, range, optional meal window) and checks it with an independent checker that imports no solver code.
- Prices each rule in vehicles by relaxing it and re-solving; prices are shown with editable, clearly illustrative cost assumptions.
- What-if scenarios (close a depot, cut k vehicles, electric buses, a new corridor) are written to the graph as `Scenario` nodes in single transactions, so plans can be compared with one query.
- A Connected Context tab and `fleetkit ask` show the Cypher behind every answer: why trip A can follow trip B, which depots reach a trip, which rule binds a chain, what a depot closure touches.
- A baseline audit chains the operator's published run groups under the same rules, so the comparison is like for like.
- Coverage screening measures residents (2020 Census blocks) within walking distance of service and picks new corridors exactly (CP-SAT) from a candidate set.

## Results (synced)

<!-- BEGIN_SYNC:DEVPOST_METRICS -->
- **Madison Metro weekday:** 1,704 trips, **204 legal vehicles** under R1-R12, lower bound 153 (gap 33.33%). Chaining the operator's 211 published run groups under the same rules needs 245.
- **Kingston Transit weekday (validation feed, not tuned on):** 1,485 trips, **134 vehicles**, lower bound 88 (gap 52.27%), chained operator groups 192.
- **Coverage:** 67.6% of Madison service-area residents within 400 m of service (2020 Census); 68.8% with the best corridor.
<!-- END_SYNC:DEVPOST_METRICS -->

## How we use Relate
- **Mode:** single file (`.rl`), embedded in Python. **Why:** the whole connected context ships with the repo, opens from a fresh clone with no server or key, and copies safely for experiments; transactions keep each scenario atomic.
- **Graph:** `Feed`, `ServiceDay`, `Trip`, `Stop`, `Route`, `Depot`, `Chain`, `Rule`, `Scenario`, `VehicleType`; relationships `HAS_DAY`, `RUNS_ON`, `ON_ROUTE`, `STARTS_AT`, `ENDS_AT`, `CAN_FOLLOW`, `DEPOT_ACCESS`, `CONTAINS`, `BINDS`, `PRODUCES`.
- **Relate drives the decision:** the optimizer's candidate links come only from Cypher over the store (`cypher/can_follow_arcs.cypher`); a test makes the in-memory builder raise and the pipeline still runs, and retrieval refuses edges built under different rules.
- **Features used:** Cypher with parameters, explicit transactions, `to_df()` columnar results, `Connection.classify` for the read-only guard. Not used: vector search, Bolt/HTTP, WASM (no part of this problem needs them).

## How we built it
Python, `relate-db`, OR-Tools (min-cost flow, CP-SAT), NumPy/SciPy, Streamlit, Plotly, PyDeck. Search uses integer work counters, not wall-clock time, so the same inputs give the same plan on any machine (tested with a simulated 3x slower clock and two hash seeds).

## Challenges
- GTFS `block_id` groups are not vehicles; treating them as vehicles produced a false saving in our first version. We now chain them under our own rules and say so.
- Adding duty spread (R10) and recovery (R11) raised our fleet a lot, because the model has no mid-day driver relief. We published the larger, true number.
- Keeping stored graph edges and solver rules in step: the store now records the rule margin it was built with and retrieval refuses a mismatch.

## Accomplishments (verified by tests in the repo)
- Every published plan passes the independent R1-R12 checker; `make verify` reruns the acceptance gates, graph invariants and a fresh solve, and fails if docs drift from metrics.
- The graph is the solver's only candidate source (anti-bypass and parity tests).
- Exact CP-SAT checks on three slices, two without the plan as a hint; corridor selection is exact within its candidate set.

## What's next
Driver relief points (separating bus blocks from driver duties), road-network deadheads, a whole-day bound by column generation, Kingston population data, and a third untouched test city.

## Built with
`python` · `relate-db` · `cypher` · `ortools` · `numpy` · `scipy` · `pandas` · `scikit-learn` · `streamlit` · `plotly` · `pydeck`

## AI assistance and originality
The code was written with AI coding assistants (Antigravity for the first build, Claude Code for the hardening pass) from our own written model specification (`docs/MODEL-SPEC.md`); all results come from code in this repository and are checked by its tests. Transit data: City of Madison Metro Transit and City of Kingston open GTFS; population: US Census Bureau (public domain). No third-party scheduling code is reused.
