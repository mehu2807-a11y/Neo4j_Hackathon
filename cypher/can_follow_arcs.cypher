// Retrieve feasible trip-to-trip transition arcs chunked by a.seq via (:Trip)-[:CAN_FOLLOW]->(:Trip)
MATCH (a:Trip {service_date: $date})-[r:CAN_FOLLOW]->(b:Trip {service_date: $date})
WHERE a.seq >= $seq_lo AND a.seq < $seq_hi
RETURN a.seq AS from_seq,
       b.seq AS to_seq,
       r.deadhead_s AS deadhead_s,
       r.deadhead_km AS deadhead_km,
       r.gap_s AS gap_s,
       r.same_route AS same_route,
       r.same_stop AS same_stop,
       r.feasible AS feasible,
       r.cost_centi AS cost_centi;
