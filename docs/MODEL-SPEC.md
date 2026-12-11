# FleetKit — master model document

Version 1.0. This is the single source of truth. Give it to every agent that touches the
model. It explains the problem, the data, the graph, every rule, every feature, every use
case, the parameters, the metrics, the grading rubric and the acceptance tests.

Read this file before you write code. If something here is wrong, write down why in
`DECISIONS.md` and change this file. Do not change the code and leave this file stale.

---

## 0. Contents

1. One-paragraph summary
2. The problem
3. The people who use it
4. Glossary
5. Scope: in and out
6. Data
7. The graph
8. The rules
9. The algorithms
10. Features
11. Use cases
12. Model evaluation parameters
13. Grading rubric
14. Acceptance tests
15. Repository layout and command contract
16. Configuration file
17. Metrics file schema
18. Build phases
19. Risks
20. Extensions
21. Submission mapping

---

## 1. One-paragraph summary

FleetKit reads one open bus timetable. It finds the smallest number of vehicles that can run
every trip and obey every operating rule. It writes one duty sheet per vehicle. It proves
how close the answer is to the best possible number. It prices each rule in vehicles and in
dollars. It answers five what-if questions over the same graph. The hard work is a vehicle
scheduling problem: join trips into chains, respect depot, driving time, breaks and range,
and show the gap to a lower bound.

## 2. The problem

A timetable says when each bus leaves each stop. It does not say how many buses the agency
must own, or what each bus does in a day.

The agency must build "blocks". A block is the list of trips that one vehicle runs in one
day, in order, with empty runs between them. Fewer blocks means a smaller fleet. A smaller
fleet means less money.

The number of blocks is not a free choice. Each block must obey rules: start and end at a
depot, keep driving time under a limit, take a break, allow time between trips.

Finding the smallest legal set of blocks is a **vehicle scheduling problem**. It is a path
cover problem with side constraints. With one depot and no side constraints it is easy. With
depots, breaks, mixed vehicle types and time windows it is hard, and it is NP-hard in the
general case.

The agency needs four things:

1. A number: how many vehicles.
2. A plan: what each vehicle does.
3. A proof: how close to the best possible.
4. An explanation: what stops the number from being smaller.

Most tools give the first two. FleetKit gives all four. The fourth is the reason the tool is
useful in a budget meeting.

## 3. The people who use it

| Person | Role | What they need | When |
| --- | --- | --- | --- |
| Planner | Builds the blocks | A legal plan and a fleet number | Each timetable change, twice a year |
| Finance | Owns the fleet budget | The cost of a rule, in vehicles and dollars | Budget season, and any cut request |
| Control room | Runs today's service | A reduced plan when vehicles or drivers are missing | Any morning |
| Fleet engineer | Chooses vehicle types | Which chains an electric bus can run | Purchase decisions |
| Analyst | Checks the claim | A reproducible number with a test | Any review |

The money is concrete. A city bus costs about 300,000 USD a year: vehicle, fuel, garage,
maintenance, driver. Ten vehicles is about 3 million USD a year. That is the number that
makes people care.

## 4. Glossary

| Term | Plain meaning |
| --- | --- |
| GTFS | The open file format that agencies publish their timetable in |
| Trip | One run of one bus on one route, from first stop to last stop |
| Block | All the trips that one vehicle does in one day, in order |
| Duty sheet | The human-readable form of a block: times, places, breaks |
| Deadhead | An empty run between two trips, to move the bus into position |
| Layover | The waiting time between two trips at the same stop |
| Depot | The garage where vehicles start and end the day |
| Chain | Same as a block, used in the graph |
| Path cover | Covering every trip with disjoint paths (chains) |
| Lower bound | A number no plan can beat. The best possible fleet is at least this |
| Gap | Our fleet minus the lower bound |
| Min-cost flow | A classic algorithm that finds the cheapest way to move units through a network |
| ILP | Integer linear program: an exact solver for small cases |
| Scenario | A what-if run with one rule or input changed |
| Service date | The calendar day the plan is for |

## 5. Scope: in and out

**In scope**

- One GTFS feed at a time, one service date at a time.
- Three day types: weekday, Saturday, Sunday.
- One or more depots, with a distance from each depot to each route end.
- One vehicle type in the base model. More types in the electric extension.
- Hard rules: depot, driving limit, break, minimum layover, range.
- Soft rules: prefer same route, avoid long deadheads.
- Five scenarios: fleet size, rule price, cut k vehicles, depot closure, electric fleet.
- Export: duty sheets as CSV, plan as JSON, report as Markdown.

**Out of scope**

- Timetable design. The timetable is the input, not the output.
- Driver rostering and crew cost. This is the next problem. Mention it, do not build it.
- Real-time dispatch and live vehicle tracking.
- Ticketing, fares, revenue, passenger counting.
- Multi-day vehicle rotation (a bus working the same block all week).
- Legal advice. The rule values are inputs from policy, not from FleetKit.

If a user asks for an out-of-scope item, the answer is: "not in this version", and the
reason.

## 6. Data

### 6.1 Where it comes from

- **GTFS feed**: Mobility Database, `mobilitydatabase.org`. Free. Choose a mid-size city:
  1,000 to 3,000 trips on a weekday, 3,000 to 8,000 stops. Save the zip in
  `data/feeds/<city>.zip` and record the version date and licence in `data/SOURCES.md`.
- **Deadhead times**: start with `shapes.txt` distance and a speed model. Add an OSM
  extract (Geofabrik, ODbL) only if the speed model is not good enough.
- **Optional rider weight**: GHSL population grid, free with acknowledgment.

### 6.2 Files used

| File | Fields used | Why |
| --- | --- | --- |
| `trips.txt` | trip_id, route_id, service_id, **block_id**, direction_id, shape_id | Trips, and the operator's own blocks |
| `stop_times.txt` | trip_id, arrival_time, departure_time, stop_id, stop_sequence | Times per stop |
| `stops.txt` | stop_id, stop_name, stop_lat, stop_lon | Positions |
| `routes.txt` | route_id, route_short_name, route_type | Labels, mode |
| `calendar.txt` | service_id, weekday flags, start_date, end_date | Which trips run on a date |
| `calendar_dates.txt` | service_id, date, exception_type | Holidays and exceptions |
| `shapes.txt` | shape_id, shape_pt_lat, shape_pt_lon, shape_dist_traveled | Distance in km |
| `frequencies.txt` | trip_id, start_time, end_time, headway_secs | Headway-based trips (must expand) |
| `agency.txt` | agency_name, agency_timezone | Report header, time zone |

### 6.3 Traps, all of them

1. **`block_id` is the baseline, and it is free.** It groups trips the operator already runs
   with one vehicle. Use it as the "current plan". Do not invent a baseline.
   Some feeds leave it empty. Then report "no operator baseline" and skip that KPI.
2. **`frequencies.txt` changes the count.** A trip defined by headway is many trips. Expand
   it to single trips first. Assert the expanded count.
3. **Times pass 24:00.** `25:10:00` means 01:10 the next day. Convert to seconds, never to a
   clock time string.
4. **Seconds, not minutes.** Rounding to minutes creates illegal chains. Keep integer seconds.
5. **Empty `shape_dist_traveled`.** Compute km from coordinates with the haversine formula.
6. **Duplicate stop names, different IDs.** Use IDs only.
7. **Service date selection.** A date can be active through `calendar.txt` or added in
   `calendar_dates.txt`. Check both. Remove exceptions.
8. **Long trips at night.** A trip ending after midnight belongs to the previous service date.
9. **Same stop, different platform.** Layovers need a small transfer time if the stop IDs
   differ but the name matches. Set a parameter, default 120 seconds.
10. **Depot location.** GTFS rarely gives the depot. Use the first and last stop of the
    earliest and latest trips as a proxy, or one coordinate set by the user in `config.yaml`.

### 6.4 Feed selection checklist

- Weekday trip count between 800 and 3,000.
- `block_id` present on most trips.
- `shapes.txt` present.
- Licence allows reuse. Record it.
- Time zone is a single zone.

## 7. The graph

Store mode: **single `.rl` file per city**, committed to the repo. One file per feed. The file
is the submission artifact, so it must open on a clean machine.

### 7.1 Nodes

```cypher
(:Feed      {id, name, version, licence, tz})
(:ServiceDay{date, day_type, trips})
(:Stop      {id, name, lat, lon})
(:Route     {id, short_name, mode})
(:Trip      {id, route_id, dir, start_s, end_s, start_stop, end_stop,
             km, block_id, seq})
(:Depot     {id, name, lat, lon})
(:Chain     {id, trips, start_s, end_s, drive_s, deadhead_km, break_s,
             depot_id, legal})
(:Rule      {id, text, kind, value, unit, locked})
(:VehicleType {name, seats, range_km, charge_min, cost_year})
(:Scenario  {id, name, changes, result_vehicles, result_deadhead_km})
```

`kind` is one of `legal`, `policy`, `physical`. `locked` is true when the tuner must not
change the value.

### 7.2 Relationships

```cypher
(:Trip)-[:CAN_FOLLOW {deadhead_s, deadhead_km, same_route:bool, same_stop:bool}]->(:Trip)
(:Trip)-[:STARTS_AT]->(:Stop)
(:Trip)-[:ENDS_AT]->(:Stop)
(:Trip)-[:ON_ROUTE]->(:Route)
(:Trip)-[:RUNS_ON]->(:ServiceDay)
(:Depot)-[:CAN_SERVE {deadhead_s, deadhead_km}]->(:Trip)
(:Chain)-[:CONTAINS {seq}]->(:Trip)
(:Rule)-[:BINDS {cost_vehicles, cost_usd}]->(:Chain)
(:Scenario)-[:PRODUCES]->(:Chain)
(:Feed)-[:HAS_DAY]->(:ServiceDay)
```

The design choice that matters: **rules are nodes**. A rule that binds a chain is an edge.
Then "why 96 and not 90?" is a subgraph query, not a paragraph.

### 7.3 Required queries

Keep these in `cypher/`. The README links to them.

1. `fleet_size.cypher`: count chains for a scenario.
2. `duty_sheet.cypher`: one chain, in order, with times.
3. `binding_rule.cypher`: rules with `BINDS` edges, ordered by cost.
4. `worst_deadheads.cypher`: top 20 empty runs by km.
5. `longest_chains.cypher`: chains near the driving limit.
6. `coverage.cypher`: trips per day type, trips with no chain (must be zero).

## 8. The rules

Each rule has an ID, a plain sentence, a value, and a place it is enforced. Values live in
`config.yaml` under `rules:`.

### 8.1 Hard rules (a plan that breaks one is invalid)

| ID | Rule | Default | Enforced in |
| --- | --- | --- | --- |
| R1 | Every trip is in exactly one chain | true | coverage check |
| R2 | A chain starts at a depot and ends at a depot | true | repair, ILP |
| R3 | Driving time in a chain is at most 4.5 hours before a break | 16200 s | repair |
| R4 | A break of at least 45 minutes is taken after the driving limit | 2700 s | repair |
| R5 | Total driving in a day is at most 9 hours | 32400 s | repair |
| R6 | Time between two trips is at least the deadhead plus 5 minutes | 300 s | arc build |
| R7 | A vehicle covers at most its range in a day | 400 km | repair |
| R8 | A chain must return to its own depot | true | repair |
| R9 | No chain moves a vehicle between two depots | true | repair |
| R10 | Duty spread (pull-out start to pull-in end) is at most 13 hours | 46800 s (`max_spread_s`) | fast_eval, scan_items, ILP slice, spread-window bound, check.py |
| R11 | Recovery time at the terminus after each trip, on top of the R6 margin (next departure >= arrival + deadhead + R6 + R11) | 300 s (`recovery_s`) | arc build, fast_eval, scan_items, bound, check.py |
| R12 | Optional meal-break window: a duty that spans the whole window takes a break of at least R4 length inside it | off (`break_window_len_s: 0`, start 39600 s) | fast_eval, scan_items, check.py (not in the ILP slice) |

R10-R12 were added in **model_version 2** (hardening pass, 2026-12-11). The locked-rule gate now covers
all twelve rules: `locked_rule_diffs()` compares every `rules.*` key with the defaults, and `metrics.json`
records `locked_rules_hash` (SHA-256 of the rules block plus `model_version`). A chain here is one bus with one
driver duty; the model has no mid-day relief, so R10 limits the bus day as well.

### 8.2 Soft rules (cost, not validity)

| ID | Rule | Default weight |
| --- | --- | --- |
| S1 | Prefer joining trips on the same route | 0.10 of deadhead cost |
| S2 | Prefer joining at the same stop | 0.05 |
| S3 | Avoid deadheads longer than 60 minutes | hard cut at 3600 s |
| S4 | Prefer longer chains (fewer vehicles) | main objective |
| S5 | Spread driving evenly across chains | report only |

### 8.3 Rule pricing

For each rule with `locked: true`, run the model with that rule relaxed to a very large
value, and record the fleet difference. Store it as `(:Rule)-[:BINDS {cost_vehicles}]`.
Print in the report: "R2 depot return costs 6 vehicles, about 1.8M USD per year."

Only price rules that make sense to relax: R2, R3, R5, R7, R8. Not R1.

## 9. The algorithms

### 9.1 Step 1: expand and normalise

Load the feed. Expand `frequencies.txt`. Select the service date. Convert times to seconds.
Compute km per trip. Idempotent: run twice, get the same store.

### 9.2 Step 2: deadhead model

For a pair (trip A end stop, trip B start stop):

```
deadhead_s = time_factor * distance_km / speed_kmh * 3600
```

- `distance_km`: haversine, or the OSM road distance if available.
- `speed_kmh`: from `speed_model` (a single value, or per road class if OSM is used).
- `time_factor`: a safety margin above 1.0, default 1.2. Calibrate it on 20 pairs.

### 9.3 Step 3: compatibility arcs

```
if start_s(B) - end_s(A) >= deadhead_s(A->B) + min_layover_s:
    add CAN_FOLLOW(A, B)
```

Also cut arcs when `deadhead_s > max_deadhead_s` (S3).

Cost of the arc, tuned by `alpha`:

```
cost(A,B) = alpha * deadhead_s + (1 - alpha) * deadhead_km * km_to_s
          - same_route_bonus * is_same_route
          - same_stop_bonus * is_same_stop
```

Clamp cost at 0 or above.

### 9.4 Step 4: minimum path cover by min-cost flow

Build a bipartite copy: left node `A_out` for each trip, right node `B_in` for each trip.
Source to every left, every right to sink, capacity 1. Arc `A_out -> B_in` with capacity 1
and the arc cost. Push flow to cover as many trips as possible. Each unit of flow joins two
trips. Chain count = trips - flow.

Two solvers, both required:

- `networkx.algorithms.flow` or a small hand-written successive shortest path (fast path).
- `scipy.optimize.linear_sum_assignment` (assignment form, for cross-check).

Assert both give the same chain count on the test feed.

### 9.5 Step 5: repair for hard rules

The flow answer ignores R2, R3, R4, R5, R7, R8. Walk each chain in time order:

1. If the chain does not start at a depot, add the depot leg and check the time.
2. Accumulate driving time. At the limit, look for a gap of `break_len_s`. If there is one,
   put the break there. If not, split the chain. Splitting costs one vehicle.
3. If the chain ends away from the depot, add the return leg or split.
4. If total km exceeds range, split.

Record each split with the rule ID that caused it. This record is the explanation.

Repair policies, selectable by `repair_policy`:

- `split_first_break`: split at the first legal break point.
- `split_longest`: split at the largest gap.
- `lp_guided`: use the flow costs to choose the cheapest split point.

### 9.6 Step 6: exact check on a slice

Take one depot or one route group, at most `ilp_trip_cap` trips. Build an ILP in OR-Tools
with the same rules. Time limit `ilp_time_limit_s`. Report the fleet count and the best
bound found. Compare with the flow answer. Gaps above 3 percent mean the fast path is weak.

### 9.7 Step 7: lower bound

```
LB = max over all seconds t of (number of trips in service at t)
```

That is valid: one vehicle can run at most one trip at a time. Add depot entry: if the
first trip of a chain cannot be reached from a depot in time, add 1. Report
`LB`, and `gap_pct = (V - LB) / LB * 100`.

If `V < LB`, the plan is wrong. Fail hard.

### 9.8 Step 8: robustness simulation

Sample a delay per trip: lognormal with `delay_mu` and `delay_sigma` (seconds), calibrate
from real data if available, otherwise a stated assumption. Add the delay to the arrival.
For each chain, check if the next connection still holds. Count broken chains. Repeat
`n_sim` times. Report `spares_p95`: the 95th percentile of the number of extra vehicles
needed to keep every connection.

### 9.9 Step 9: scenarios

| Scenario | Change | Output |
| --- | --- | --- |
| `fleet_min` | none | V, duty sheets |
| `rule_price` | relax one rule at a time | cost per rule |
| `cut_k` | force V - k vehicles, choose trips to drop | dropped trips, riders affected |
| `depot_closed` | remove one depot | V, deadhead km |
| `electric` | range and charge window | chains that fit, V |

Each scenario writes a `(:Scenario)` node with its result, so the demo reads from the store.

### 9.10 Step 10: objective score

See section 12.6. One number per run, for the tuner.

## 10. Features

Every feature has an ID. Build in this order. A feature is done only when its acceptance
line passes.

| ID | Feature | Input | Output | Acceptance |
| --- | --- | --- | --- | --- |
| F01 | Feed ingest | GTFS zip | `.rl` store | Trip count matches a manual count |
| F02 | Frequency expansion | `frequencies.txt` | single trips | Expanded count asserted |
| F03 | Service date select | date | trip set | Matches calendar rules on 3 test dates |
| F04 | Trip geometry | shapes or stops | km per trip | Within 5 percent of shape distance |
| F05 | Deadhead model | stops, speed model | seconds and km per pair | 20 pairs checked by hand |
| F06 | Compatibility arcs | trips | `CAN_FOLLOW` edges | No arc that breaks R6 |
| F07 | Min-cost flow | arcs | chains | Same count from 2 solvers |
| F08 | Rule repair | chains | legal chains | 100 percent legal |
| F09 | Duty sheet export | chains | CSV, JSON | Re-reads into the model |
| F10 | Lower bound | trips | LB, gap | V >= LB always |
| F11 | ILP slice | trips | exact count | Gap under 3 percent |
| F12 | Rule pricing | rules | vehicles and USD per rule | Reproducible to the vehicle |
| F13 | Utilisation report | chains | driving time, break time, gap share | Sums to 100 percent |
| F14 | Cut-k scenario | k | dropped trips, rider weight | Cheapest cut found, legal plan |
| F15 | Depot-closure scenario | depot id | V, deadhead km | Plan legal without that depot |
| F16 | Electric scenario | range, charge | feasible chains, V | Energy never negative on a chain |
| F17 | Robustness | delay model | spares_p95 | Deterministic with a seed |
| F18 | Binding-rule query | chain | rule and path | Names the rule, shows the failure |
| F19 | Report | run dir | Markdown with KPIs | No missing field |
| F20 | Reproducible run | config, feed | same metrics | Same hash twice |

## 11. Use cases

Each use case lists the actor, the trigger, the steps, the output and the success metric.

### U1. Size the fleet for a new timetable

- Actor: planner. Trigger: new timetable, twice a year.
- Steps: ingest feed, select weekday, build arcs, solve, repair, bound, export.
- Output: fleet number, duty sheets, gap.
- Success: legal plan, gap under 8 percent, run under 5 minutes.

### U2. Price a rule

- Actor: finance. Trigger: a policy question, "why not fewer buses?"
- Steps: run `rule_price` scenario. Relax each locked rule once.
- Output: table of rule, vehicles, dollars per year.
- Success: numbers reproducible, and they sum consistently with the base run.

### U3. Answer a cut request

- Actor: finance and planner. Trigger: "lose 5 vehicles".
- Steps: run `cut_k` with k=5. Rank candidate trips to drop by riders and by cost.
- Output: the five cheapest service reductions, with rider weight.
- Success: plan legal, exactly k fewer vehicles, choice explained.

### U4. Close a depot

- Actor: planner. Trigger: lease ends, or a depot moves.
- Steps: run `depot_closed`.
- Output: new fleet, new deadhead km, extra cost.
- Success: no chain uses the closed depot.

### U5. Plan an electric fleet

- Actor: fleet engineer. Trigger: purchase decision.
- Steps: run `electric` with range and charge window.
- Output: chains that fit, chains that fail, extra vehicles needed.
- Success: energy check never negative; failures named by chain.

### U6. Build a spare plan today

- Actor: control room. Trigger: 4 vehicles unavailable.
- Steps: run `cut_k` with k=4 on today's day type, prefer short gaps.
- Output: reduced plan in under a minute.
- Success: plan legal, run under 60 seconds.

### U7. Audit the operator's own plan

- Actor: analyst. Trigger: a claim in the news, or a review.
- Steps: compare `block_id` blocks with our chains.
- Output: where the operator's plan is loose, and by how much.
- Success: both plans legal or the difference explained.

### U8. Check a claim

- Actor: judge or reviewer. Trigger: "we save 22 vehicles".
- Steps: rerun `experiment` on the stored feed with the stored config.
- Output: same metrics, same hash.
- Success: identical numbers.

## 12. Model evaluation parameters

This section defines how we judge the model. It has three parts: the data set, the metrics,
and the score.

### 12.1 Evaluation data set

| Split | Use | Size |
| --- | --- | --- |
| Train | Tuning | 1 feed, 3 day types |
| Validation | Choosing a config | 1 different feed |
| Test | Final report only | 1 more feed, not looked at until the end |

Rule: the tuner may read train and validation. Only the final evaluation may read test. Log
which feeds each run used.

### 12.2 Primary metrics

| ID | Metric | Formula | Target |
| --- | --- | --- | --- |
| M1 | Vehicles | count of chains | as low as possible |
| M2 | Operator baseline | count of distinct `block_id` | reference |
| M3 | Vehicles saved | M2 - M1 | positive, reported honestly |
| M4 | Lower bound | max concurrent trips | reference |
| M5 | Gap | (M1 - M4) / M4 | under 8 percent |
| M6 | Deadhead km | sum of empty km | as low as possible |
| M7 | Deadhead ratio | M6 / in-service km | under 12 percent |
| M8 | Empty minutes | sum of deadhead seconds / 60 | reported |
| M9 | Legality | violations / chains | exactly 0 |
| M10 | Coverage | trips in no chain | exactly 0 |
| M11 | Drive balance | stdev of driving time / mean | lower is better |
| M12 | Spares p95 | 95th percentile extra vehicles under delay | lower is better |
| M13 | Solve time | wall seconds | under 300 |
| M14 | Graph build time | wall seconds | under 120 |
| M15 | Memory | peak MB | under 4000 |
| M16 | Determinism | hash of plan, twice | identical |
| M17 | ILP gap | (flow - ilp) / ilp on the slice | under 3 percent |
| M18 | Rule price stability | same price on 3 runs | identical |

### 12.3 How to measure each one

- M1, M6, M8: read from the plan JSON. Never from the UI.
- M4: sweep all trip start and end times, count intervals open. O(n log n).
- M9, M10: the checker script. Independent of the solver code.
- M12: simulator with a fixed seed from the config.
- M16: sha256 of the chain list, sorted by trip sequence.
- M17: only on the slice, and report the slice size.

### 12.4 Model grading bands

Use these to decide if the model is ready.

| Band | Conditions |
| --- | --- |
| A (ship) | M9 = 0, M10 = 0, M5 <= 5, M7 <= 10, M13 <= 120, M16 stable, M17 <= 3 |
| B (usable) | M9 = 0, M10 = 0, M5 <= 8, M7 <= 14, M13 <= 300 |
| C (demo only) | M9 = 0, M5 <= 15, M13 <= 600 |
| Fail | any legality violation, any uncovered trip, V < LB, or non-determinism |

### 12.5 Hard gates

A run is invalid if any of these is false. Invalid runs do not get a score.

1. Every trip in exactly one chain.
2. Every chain legal under every hard rule.
3. `V >= LB`.
4. Same hash on a rerun with the same seed.
5. No locked rule value changed from the config in the repo.

### 12.6 The objective score for tuning

One number, lower is better. Fixed weights. Give the score a version number, `score_v1`.

```
legal      = 1 if all hard gates pass else 0
fleet_term = 40 * (V - LB) / max(LB, 1)
dead_term  = 10 * (M6 / max(inservice_km, 1))
rob_term   =  8 * (spares_p95 / max(V, 1))
time_term  =  2 * log10(1 + max(solve_s - 30, 0))
J = fleet_term + dead_term + rob_term + time_term + 200 * (1 - legal)
```

Notes for the tuner:

- The fleet term dominates. That is intended: the product is about fleet size.
- The deadhead term stops the model from buying a smaller fleet with a silly amount of
  empty running.
- The robustness term stops the model from building chains with no slack.
- The time term is nearly flat below 30 seconds, so speed only matters if it is bad.
- Do not change the weights to improve the score. That is cheating. Report a Pareto front
  instead: (V, deadhead, spares_p95, time).

### 12.7 Fairness rules

1. Compare runs on the same feed, the same date and the same config keys.
2. Report the mean of 3 runs if the model has any randomness.
3. Never tune on test.
4. Never relax a hard rule to win the score. A relaxed rule is a scenario, reported apart.
5. Every claimed improvement needs the two numbers side by side.

## 13. Grading rubric

Two rubrics: the hackathon rubric (is the idea good), and the model rubric (is the build good).

### 13.1 Hackathon rubric, applied

Each row is scored 1 to 5. The weight scales it: `row_score / 5 * weight`. Total 100.

| Row | Weight | Score | Points | What earns the score |
| --- | --- | --- | --- | --- |
| Creativity | 10 | 5 | 10 | A priced rule set over an open timetable is rare. Most transport demos draw maps |
| Relate and connected context | 30 | 5 | 30 | The answer is a path cover, and every "why" is a subgraph. Rules are nodes |
| Functionality and completeness | 25 | 4 | 20 | The flow path works. Electric and ILP are the risk. Raise to 5 only if both work |
| Usefulness | 20 | 5 | 20 | Three named users, one yearly cost, five decisions, one store |
| Documentation and reproducibility | 15 | 4 | 12 | Needs the evaluation table, the feed record and the limit statement. Raise to 5 with a clean rerun |
| **Total** | 100 | | **92** | |

### 13.2 How to raise each row

| Row | Action that raises it | Cost |
| --- | --- | --- |
| Creativity | Show the rule price screen in the video | none, it is already built |
| Context | Open on the graph query, not the UI | half a day of video work |
| Functionality | Finish electric mode and pass the ILP gap test | 3 to 5 days |
| Usefulness | Get one real planner to try it and quote them | outreach |
| Documentation | Publish the eval table and a one-command rerun | 1 day |

### 13.3 Hard vetoes (from the event rules)

Any one of these drops the score below 65.

1. No running store.
2. No `relate` topic on the repo.
3. A paid key needed for the main demo.
4. Private repo.
5. Memory-only store with no committed artifact.

Note: the store must be **one `.rl` file**, committed, and it must open on a clean machine.

### 13.4 Model grading rubric (internal)

100 points. This is how the builder and the tuner grade the artifact, not the idea.

| Area | Points | Pass condition |
| --- | --- | --- |
| Correctness | 30 | M9 = 0, M10 = 0, V >= LB, independent checker agrees |
| Solution quality | 25 | M5 <= 8, M17 <= 3, M3 reported honestly |
| Robustness | 15 | M12 reported, seed fixed, plan survives p95 delays with stated spares |
| Performance | 10 | M13 <= 300, M14 <= 120, M15 <= 4000 |
| Usability | 10 | One command runs the demo, CSV export opens in a spreadsheet |
| Documentation | 10 | README answers both questions, SOURCES.md complete, rerun works |

Bands: 90+ ship, 80+ demo, below 80 fix before the video.

## 14. Acceptance tests

Run all of these before any claim. Store the output in `results/tests/`.

| ID | Test | Method | Pass |
| --- | --- | --- | --- |
| T01 | Trip count | compare with the feed's own count | equal, after expansion |
| T02 | Coverage | every trip in exactly one chain | yes |
| T03 | Legality | checker over all hard rules | 0 violations |
| T04 | Bound | V >= LB | yes, every run |
| T05 | Two solvers | flow and assignment | same chain count |
| T06 | ILP gap | one depot slice | under 3 percent |
| T07 | Determinism | two runs, same seed | same hash |
| T08 | Duty sheet round trip | export CSV, re-read | same chains |
| T09 | Frequency trap | feed with frequencies | expanded count correct |
| T10 | Midnight trips | trip at 25:10 | in the right service day |
| T11 | Depot rule | every chain starts and ends at a depot | yes |
| T12 | Break rule | no chain drives more than the limit without a break | yes |
| T13 | Speed | 5,000 trips | under 300 s |
| T14 | Scenario stability | same rule price on 3 runs | identical |
| T15 | Store reopen | new process opens the `.rl` | all counts equal |
| T16 | Report | every metric present, no nulls | yes |

## 15. Repository layout and command contract

```
fleetkit/
  README.md
  DECISIONS.md
  config.yaml
  requirements.txt
  fleetkit/
    cli.py
    ingest.py
    model.py
    graph.py
    flow.py
    repair.py
    ilp.py
    bound.py
    robust.py
    scenario.py
    metrics.py
    check.py
  cypher/
    *.cypher
  experiments/
    run.py        # runs the full suite, writes metrics.json
    score.py      # computes J from metrics.json
  tests/
  data/feeds/<city>.zip
  data/SOURCES.md
  stores/<city>.rl
  results/<run_id>/
```

Command contract. Do not rename these. Two agents depend on them.

```
fleetkit ingest    --feed <zip> --out <store.rl> --date <YYYY-MM-DD>
fleetkit graph     --store <store.rl> --date <date>
fleetkit solve     --store <store.rl> --date <date> --config config.yaml --out <dir>
fleetkit check     --plan <dir>/plan.json --out <dir>/check.json
fleetkit bound     --plan <dir>/plan.json --out <dir>/bound.json
fleetkit robust    --plan <dir>/plan.json --config config.yaml --out <dir>/robust.json
fleetkit scenario  --name <scenario> --store <store.rl> --config config.yaml --out <dir>
fleetkit report    --run <dir> --out <dir>/report.md
fleetkit experiment --feeds a,b --dates d1,d2 --config config.yaml --out <exp_dir>
```

Exit codes: 0 ok, 2 invalid plan, 3 bad input, 4 gate failure. `experiment` must write
`<exp_dir>/metrics.json` even when a run fails, with the failure recorded.

## 16. Configuration file

Every parameter, with type, default, range and lock state. `locked: true` means the tuner
must not change it. Locked values are policy, not model choices.

### 16.1 Rules

| Key | Type | Default | Range | Lock |
| --- | --- | --- | --- | --- |
| `rules.min_layover_s` | int | 300 | 0 to 900 | locked |
| `rules.transfer_stop_s` | int | 120 | 0 to 600 | locked |
| `rules.max_drive_before_break_s` | int | 16200 | 14400 to 19800 | locked |
| `rules.break_len_s` | int | 2700 | 1800 to 3600 | locked |
| `rules.max_drive_day_s` | int | 32400 | 28800 to 36000 | locked |
| `rules.require_depot_start_end` | bool | true | | locked |
| `rules.require_same_depot` | bool | true | | locked |
| `rules.vehicle_range_km` | float | 400 | 150 to 600 | locked |
| `rules.spare_percentile` | int | 95 | 90 to 99 | locked |

### 16.2 Model parameters

| Key | Type | Default | Range | Lock | Effect |
| --- | --- | --- | --- | --- | --- |
| `model.deadhead_speed_kmh` | float | 24 | 12 to 40 | tunable | Empty-run speed. Higher means more arcs |
| `model.time_factor` | float | 1.2 | 1.0 to 1.5 | tunable | Safety margin on deadhead time |
| `model.max_deadhead_s` | int | 3600 | 900 to 7200 | tunable | Cut long empty runs |
| `model.km_to_s` | float | 90 | 30 to 180 | tunable | Converts km to seconds in the arc cost |
| `model.alpha` | float | 0.7 | 0 to 1 | tunable | Weight of time vs km in the arc cost |
| `model.same_route_bonus` | float | 0.10 | 0 to 0.5 | tunable | Preference for same route |
| `model.same_stop_bonus` | float | 0.05 | 0 to 0.5 | tunable | Preference for same stop |
| `model.pair_bucket_min` | int | 15 | 5 to 60 | tunable | Candidate pruning window |
| `model.repair_policy` | enum | split_first_break | 3 values | tunable | How to fix illegal chains |
| `model.flow_solver` | enum | network_simplex | 2 values | tunable | Fast path solver |
| `model.ilp_time_limit_s` | int | 60 | 10 to 300 | tunable | Exact solver budget |
| `model.ilp_trip_cap` | int | 250 | 50 to 500 | tunable | Slice size for the exact check |
| `model.use_osrm` | bool | false | | tunable | Road distance instead of haversine |

### 16.3 Simulation parameters

| Key | Type | Default | Range | Lock | Effect |
| --- | --- | --- | --- | --- | --- |
| `sim.delay_mu` | float | 4.5 | 0 to 7 | calibrated | Log-mean of delay in seconds |
| `sim.delay_sigma` | float | 0.6 | 0.1 to 1.5 | calibrated | Log-sigma of delay |
| `sim.n_sim` | int | 200 | 50 to 1000 | tunable | Number of runs |
| `sim.seed` | int | 42 | any | locked | Reproducibility |

### 16.4 Costs

| Key | Type | Default | Note |
| --- | --- | --- | --- |
| `cost.vehicle_year_usd` | int | 300000 | Stated assumption |
| `cost.driver_hour_usd` | int | 35 | Stated assumption |
| `cost.fuel_km_usd` | float | 0.45 | Stated assumption |

State every one of these as an assumption in the README. Do not present them as facts.

## 17. Metrics file schema

Path: `results/<run_id>/metrics.json`. The tuner reads only this file. Keys are fixed.
Add keys, never rename.

```json
{
  "schema_version": "1.0",
  "score_version": "score_v1",
  "run_id": "2026-03-02-run03",
  "feed": "city_x_v20260201",
  "service_date": "2026-03-02",
  "day_type": "weekday",
  "created_utc": "2026-03-02T10:00:00Z",
  "config_hash": "sha256:...",
  "code_git_sha": "abc1234",

  "trips_total": 1500,
  "trips_expanded": 1840,
  "trips_covered": 1840,
  "chains": 96,
  "vehicles_block_id": 118,
  "vehicles_lb": 91,
  "gap_pct": 5.49,
  "vehicles_saved": 22,

  "in_service_km": 24500.0,
  "deadhead_km": 2100.0,
  "deadhead_ratio": 0.0857,
  "empty_minutes": 3100.0,

  "rule_violations": 0,
  "uncovered_trips": 0,
  "max_chain_drive_s": 31800,
  "drive_balance_stdev": 0.18,

  "spares_p95": 4,
  "broken_chain_pct": 3.2,

  "graph_s": 48.0,
  "solve_s": 71.0,
  "memory_mb": 830.0,

  "ilp_slice_trips": 250,
  "ilp_vehicles": 21,
  "ilp_bound": 20,
  "ilp_gap_pct": 1.8,

  "plan_hash": "sha256:...",
  "legal": true,
  "objective_J": 2.94,
  "scenarios": {
    "rule_price": {"R2": 6, "R3": 2, "R7": 1},
    "depot_closed": {"vehicles": 101, "deadhead_km": 2400.0},
    "electric": {"vehicles": 97, "infeasible_chains": 3},
    "cut_k": {"k": 5, "dropped_trips": 37}
  },
  "coverage": {
    "demand_total": 0.0,
    "demand_covered": 0.0,
    "covered_share": 0.78,
    "walk_radius_m": 400,
    "demand_source": "csv|ghsl|proxy"
  },
  "routes": {
    "candidates": 0,
    "chosen": 0,
    "vehicles_added": 0,
    "coverage_share_after": 0.0,
    "gain_per_vehicle": 0.0,
    "selection": {
      "method": "exact_cpsat",
      "solver_status": "OPTIMAL",
      "optimal_within_candidate_set": true,
      "objective": 0.0
    }
  },
  "notes": ""
}
```

## 18. Build phases

| Phase | Work | Exit condition |
| --- | --- | --- |
| P1 | Ingest, expand, date select, store, counts | T01, T09, T10 pass |
| P2 | Geometry, deadhead model | 20 pairs checked by hand |
| P3 | Arc build, min-cost flow, chain builder | M1 produced, F06 pass |
| P4 | Rules, repair, checker | T03, T11, T12 pass |
| P5 | Bound, ILP slice | T04, T06 pass |
| P6 | Scenarios and rule pricing | T14 pass, USD table |
| P7 | Robustness | M12 reported, seed fixed |
| P8 | Report, CSV export, README, video | T16 pass, rerun works |

Do not start the UI before P4. Do not start the video before P6.

## 19. Risks

| Risk | Likelihood | Impact | Fix |
| --- | --- | --- | --- |
| Bad deadhead times make an unrunnable plan | high | high | Calibrate on 20 pairs, print the check |
| Frequency trips counted once | medium | high | Expand first, assert |
| Repair splits too many chains | high | medium | Tune `repair_policy`, compare to ILP |
| ILP never finishes | medium | low | Cap trips and time, report the bound |
| Bound computed wrong | low | high | Independent script, interval sweep |
| Operator baseline missing | medium | low | Say so, skip M2, M3 |
| Demo shows a wall of bars | high | high | Open on two numbers, then explain |
| Overclaim "optimal" | medium | high | Say "within X of the bound under these rules" |

## 20. Extensions

1. **Driver rostering.** Link chains to shifts. Crew cost is the other half of the bill.
2. **Cut optimizer.** Force k fewer vehicles, drop the trips with the lowest rider weight.
3. **Live replan.** Read GTFS-Realtime, drop cancelled trips, re-solve in seconds.
4. **Multi-day rotation.** One vehicle keeps its block all week, for maintenance planning.
5. **Charging schedule.** Several chargers per depot, queueing, charge windows.

Each extension must keep the same metrics schema. Add keys, do not rename.

## 21. Submission mapping

| Requirement | Where it is answered |
| --- | --- |
| Public repo with `relate` topic | repo settings |
| Persistent store | `stores/<city>.rl`, one file, committed |
| Working code | `fleetkit` CLI, one command per feature |
| Demo video 1 to 2 minutes | beats in section 13.2 and the nine screens |
| README: how we use Relate, and why | path cover plus rule subgraph explanation |
| README: store mode | single `.rl` file |
| README: reproducibility | `experiments/run.py` plus `metrics.json` |

README must answer, in this order:

1. What the tool does, in one sentence.
2. The feed, its version, its licence, its size.
3. How Relate is used: the nodes, the arcs, the rule nodes.
4. Why Relate: the answer is a path cover, and every "why" is a subgraph.
5. The store mode and how to open it.
6. The result: V, baseline, LB, gap.
7. The limit: "within X of the lower bound under the stated rules".
8. How to rerun in one command.

## 22. The Streamlit app

Entry point: `streamlit run app/main.py` (`app/main.py`, `app/run_io.py`, `app/views/*.py`).

- **Design goals:** Built for a planner, finance officer, or councillor with no Cypher, Python, or file-layout knowledge. Every control displays a plain label, explicit unit, and default value.
- **State, caching, and persistence:**
  - `st.set_page_config(page_title="FleetKit", layout="wide")` executes first.
  - Solves never run on widget redraw; only clicking **Run plan** inside the sidebar `st.form` (or explicit scenario/rule/coverage triggers) runs the solver pipeline, reporting step progress via `st.status`.
  - Completed runs persist to `runs/<run_id>/` (`metrics.json`, `plan.json`, `duty_sheets.csv`, `coverage.json`, `report.md`, `run_meta.json`) and can be reopened from the sidebar saved-run selector.
  - `@st.cache_data` caches disk reads and GTFS metadata inspection, never solver runs.
  - Demo mode (`--demo` or `DEMO=1`) preloads `runs/demo-madison-weekday/` into the Result view with fallback to the guided empty state.
- **Sidebar & inputs:** Saved-run switcher, GTFS zip uploader or repo feed selector (`data/feeds/`) with clear `st.error` bad-zip refusal (never a traceback), day-type radio + bounded date picker showing active trip counts before solve, question radio (covering fleet minimum, rule pricing, cut k, close depot, electric fleet, new route screening), and the **Run plan** submit form. Depots (`st.data_editor` + **Propose depots** + city-centre default warning), cost assumptions, policy sliders (`min_layover_s`, `max_drive_before_break_h`, `break_len_min`, `max_drive_day_h`, `vehicle_range_km` with individual **Policy value** reset buttons), and advanced model settings live inside the tabs/expanders.
- **Eight tabs:** `Result` (6 KPIs, plain-language summary, JSON/CSV downloads, no charts), `Plan` (Plotly timeline Gantt across all chains), `Duty sheet` (selected vehicle steps + CSV export), `Rules` (policy sliders, rule-price table, Plotly bar chart, interactive **Relax & re-solve** buttons with delta labels), `Scenarios` (cut k, depot closed, electric comparison + PyDeck depot-closure chain-growth map), `Coverage and new routes` (PyDeck map + corridor table + honesty block + guarded **Add to plan**), `Quality` (legality, 100% coverage, bound arithmetic, ILP slice, robustness, advanced settings), and `Report` (`report.md` viewer + download).

## 23. Route and coverage suggestion

Modules: `fleetkit/coverage.py` and `fleetkit/routes.py`. Commands:

```
fleetkit coverage --store <store.rl> --date <date> --demand <csv|ghsl|none> --config config.yaml --out <dir>
fleetkit routes   --coverage <dir> --budget 5 --k 3 --out <dir>
```

1. **Demand inputs (in priority order):** (a) User CSV (`latitude`, `longitude`, `weight`), (b) local GHSL CSV in `data/`, or (c) Gaussian stop-density grid proxy (`demand_source = "proxy"`), surfaced in UI with a red `"Demand is a proxy"` banner.
2. **Served set & 250 m grid:** Active stops on the chosen date define served stops (`served_stops`). The city bounding box is discretized into 250 m grid cells storing demand $d_i$ and distance to the nearest served stop via `scipy.spatial.cKDTree`; cells with $d_i > 0$ and distance $\le \text{walk\_radius\_m}$ (default 400 m) count as covered before expansion.
3. **Candidate corridors:** Uncovered demand cells are clustered via weighted `KMeans(k <= 15)` (or `DBSCAN`). Each cluster generates a principal-axis corridor extended to the nearest two served stops on opposite sides plus a direct feeder to the nearest active route endpoint, sampled every `stop_spacing_m` (default 400 m). Candidates shorter than 4 km, longer than 25 km, or overlapping existing routes on $> 60\%$ of length are discarded.
4. **Vehicles & cost:** For each corridor $c$:
   $$\text{round\_trip\_min} = \frac{2 \cdot \text{length\_km}}{\text{speed\_kmh}} \cdot 60 + 2 \cdot \text{terminus\_dwell\_min}$$
   $$\text{vehicles}(c) = \left\lceil \frac{\text{round\_trip\_min}}{\text{headway\_min}} \right\rceil, \qquad \text{cost\_year}(c) = \text{vehicles}(c) \cdot \text{vehicle\_year\_usd}$$
5. **Exact budgeted corridor selection (`exact_cpsat`):** Within the heuristic candidate corridor set, an exact single-worker CP-SAT model selects binary corridor variables $x_c$ and demand-cell variables $y_i$ (preventing overlap double-counting) maximizing $\sum_i w_i y_i$ subject to vehicle budget and route cap $k$, keeping greedy selection only as a labeled fallback for extreme candidate/cell counts.
6. **Guarded add-to-plan (`fleetkit/routes.py`):** Converts selected corridors to bidirectional headway trips in integer seconds and solves the combined network schedule in a guarded scenario (`plan_with_routes.json` / `scenario_with_routes.json`), never overwriting the base plan if a check fails.

