// Retrieve depot-to-trip pullout/pullin feasibility via (:Depot)-[:DEPOT_ACCESS]->(:Trip)
MATCH (d:Depot)-[r:DEPOT_ACCESS]->(t:Trip {service_date: $date})
RETURN d.id AS depot_id,
       d.name AS depot_name,
       t.id AS trip_id,
       t.seq AS trip_seq,
       r.deadhead_s AS deadhead_s,
       r.deadhead_km AS deadhead_km,
       r.pullout_ok AS pullout_ok,
       r.pullin_ok AS pullin_ok,
       r.feasible_roundtrip AS feasible_roundtrip
ORDER BY t.seq, d.id;
