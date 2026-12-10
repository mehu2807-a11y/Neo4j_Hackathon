// Chains produced by a scenario via (:Scenario)-[:PRODUCES]->(:Chain)
MATCH (s:Scenario {name: $scenario})-[:PRODUCES]->(c:Chain {service_date: $date})
RETURN s.name AS scenario,
       s.run_id AS run_id,
       c.id AS chain_id,
       c.depot_id AS depot_id,
       c.trips AS trips,
       c.drive_s AS drive_s,
       c.break_s AS break_s,
       c.deadhead_s AS deadhead_s,
       c.deadhead_km AS deadhead_km,
       c.in_service_km AS in_service_km,
       c.legal AS legal
ORDER BY c.id;
