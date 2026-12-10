// Local stop neighborhood: active trips departing or arriving via [:STARTS_AT] and [:ENDS_AT]
MATCH (t:Trip {service_date: $date})
WHERE t.start_stop = $stop_id OR t.end_stop = $stop_id
OPTIONAL MATCH (c:Chain {service_date: $date, scenario: $scenario})-[:CONTAINS]->(t)
RETURN t.id AS trip_id,
       t.route_id AS route_id,
       t.start_s AS start_s,
       t.end_s AS end_s,
       t.start_stop AS start_stop,
       t.end_stop AS end_stop,
       c.id AS chain_id,
       c.depot_id AS depot_id
ORDER BY t.start_s, t.id
LIMIT 80;
