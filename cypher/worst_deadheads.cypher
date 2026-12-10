// Rank deadhead transitions along (:Chain)-[:CONTAINS]->(:Trip)
MATCH (c:Chain {scenario: 'fleet_min'})-[rel:CONTAINS]->(t:Trip)
WHERE rel.deadhead_km > 0
RETURN c.id AS chain_id,
       c.service_date AS service_date,
       rel.seq AS seq,
       t.id AS trip_id,
       rel.from_stop AS from_stop,
       rel.to_stop AS to_stop,
       rel.deadhead_km AS km,
       rel.deadhead_s AS deadhead_s
ORDER BY rel.deadhead_km DESC, chain_id, seq
LIMIT 20;
