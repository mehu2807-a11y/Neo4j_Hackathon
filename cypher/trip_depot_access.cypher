// Depot reachability for a trip via (:Depot)-[:DEPOT_ACCESS]->(:Trip)
MATCH (d:Depot)-[r:DEPOT_ACCESS]->(t:Trip {id: $trip_id, service_date: $date})
RETURN d.id AS depot_id,
       d.name AS depot_name,
       t.id AS trip_id,
       r.deadhead_s AS deadhead_s,
       r.deadhead_km AS deadhead_km,
       r.pullout_ok AS pullout_ok,
       r.pullin_ok AS pullin_ok,
       r.feasible_roundtrip AS feasible_roundtrip
ORDER BY r.deadhead_s, d.id;
