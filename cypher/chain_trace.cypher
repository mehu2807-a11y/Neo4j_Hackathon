// Chain trace linking (:Chain)-[:CONTAINS]->(:Trip) and trip endpoints via [:STARTS_AT]/[:ENDS_AT]
MATCH (c:Chain {id: $chain_id, service_date: $date, scenario: $scenario})-[rel:CONTAINS]->(t:Trip)
RETURN c.id AS chain_id,
       c.depot_id AS depot_id,
       c.drive_s AS chain_drive_s,
       c.deadhead_km AS chain_deadhead_km,
       c.legal AS legal,
       rel.seq AS seq,
       t.id AS trip_id,
       t.route_id AS route_id,
       t.start_s AS start_s,
       t.end_s AS end_s,
       t.km AS trip_km,
       rel.from_stop AS from_stop,
       rel.to_stop AS to_stop,
       rel.deadhead_s AS deadhead_s,
       rel.deadhead_km AS deadhead_km
ORDER BY rel.seq;
