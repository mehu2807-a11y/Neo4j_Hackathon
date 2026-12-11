# Demo script (about 110 seconds)

Read every number off the screen; nothing here is typed in by hand. Before recording, open two windows:
the app (`streamlit run app/main.py -- --demo`, it opens on the Madison weekday run) and a terminal in
the repo with the virtualenv active. `python scripts/demo_beats.py <beat>` prints the terminal side of
each beat from `results/` and a temp copy of `stores/madison.rl`.

| Time | Screen and action | Narration (say the numbers you see) |
| --- | --- | --- |
| 0:00-0:10 | App, **Result** tab header | "A city's weekday bus timetable has about seventeen hundred trips. How many buses and drivers does it really need, and which rule decides that? Schedulers usually can't answer the *why*." |
| 0:10-0:25 | **Baseline audit** tab (or `python scripts/demo_beats.py baseline`) | "The feed publishes N run groups, but they are not buses. If we chain them under the same twelve rules we use, the operator's grouping needs X vehicles. FleetKit needs Y, and the lower bound is Z. We report the gap honestly; we don't claim optimal." |
| 0:25-0:45 | **Connected Context** tab: live node and relationship counts, then the Cypher panel. Or `python scripts/demo_beats.py store` | "Everything lives in one embedded Relate file: trips, stops, depots, and every legal *can-follow* link between trips. This count query against the store returns exactly the number of links the optimizer used. The optimizer reads its candidates from this graph and nowhere else." |
| 0:45-1:15 | **Rules** tab (rule price chart); **Duty sheet** tab (pick a vehicle); back to **Connected Context** → decision trace for that chain. Terminal alternative: `python scripts/demo_beats.py why` | "Which rule is to blame? Relaxing one rule at a time, the 13-hour duty spread costs the most vehicles; at the illustrative cost shown that is this much a year, and you can edit the assumption. Here is one driver's day, and here is why trip A can follow trip B: the deadhead time, the slack, and the CAN_FOLLOW edge it came from." |
| 1:15-1:45 | **Scenarios** tab: close a depot, show extra vehicles and map; then `fleetkit ask "What happens if Depot D2 closes?" --store stores/madison.rl --date 2026-12-10` (or `demo_beats.py scenario`) | "A what-if writes a new Scenario into the graph in one transaction, next to the base plan. And a planner can just ask. FleetKit answers with the exact Cypher it ran, read-only, no LLM required." |
| 1:45-2:00 | GitHub repo page: README top, topics, `make verify` output | "It's open source with a persistent store you can query yourself. `make verify` reruns every gate and an independent legality checker, and fails if any number in the docs drifts from the results." |

**Before recording, check:** the repo shows topics `relate` and `relate-neo4j-hackathon` (owner action, see the final report). The app starts without warnings, and `python scripts/verify_store.py` passes.
