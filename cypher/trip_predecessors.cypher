// Incoming feasible predecessors for a trip via (:Trip)-[:CAN_FOLLOW]->(:Trip)
MATCH (a:Trip {service_date: $date})-[r:CAN_FOLLOW]->(b:Trip {id: $trip_id, service_date: $date})
RETURN a.id AS from_trip,
       a.route_id AS from_route,
       a.start_s AS from_start_s,
       a.end_s AS from_end_s,
       b.id AS to_trip,
       r.deadhead_s AS deadhead_s,
       r.deadhead_km AS deadhead_km,
       r.gap_s AS gap_s,
       r.same_route AS same_route,
       r.same_stop AS same_stop,
       r.feasible AS feasible
ORDER BY r.cost_centi, r.deadhead_s, a.start_s
LIMIT 40;
