// Render vehicle duty sheet steps ordered by (:Chain)-[:CONTAINS {seq}]->(:Trip); bind $chain_id
MATCH (c:Chain {id: $chain_id, scenario: 'fleet_min'})-[rel:CONTAINS]->(t:Trip)
RETURN rel.seq AS seq,
       t.id AS trip_id,
       t.route_id AS route_id,
       rel.from_stop AS from_stop,
       rel.to_stop AS to_stop,
       t.start_s AS start_s,
       t.end_s AS end_s,
       rel.deadhead_s AS deadhead_s,
       rel.deadhead_km AS deadhead_km
ORDER BY rel.seq;
