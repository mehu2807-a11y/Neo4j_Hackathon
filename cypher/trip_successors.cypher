// Outgoing feasible successors for a trip via (:Trip)-[:CAN_FOLLOW]->(:Trip)
MATCH (a:Trip {id: $trip_id, service_date: $date})-[r:CAN_FOLLOW]->(b:Trip {service_date: $date})
RETURN a.id AS from_trip,
       b.id AS to_trip,
       b.route_id AS to_route,
       b.start_s AS to_start_s,
       b.end_s AS to_end_s,
       r.deadhead_s AS deadhead_s,
       r.deadhead_km AS deadhead_km,
       r.gap_s AS gap_s,
       r.same_route AS same_route,
       r.same_stop AS same_stop,
       r.feasible AS feasible
ORDER BY r.cost_centi, r.deadhead_s, b.start_s
LIMIT 40;
