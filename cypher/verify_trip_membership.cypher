// Graph invariant: active trips on $date covered by not-1 chain in $scenario via (:Chain)-[:CONTAINS]->(:Trip)
MATCH (t:Trip {service_date: $date})
OPTIONAL MATCH (c:Chain {service_date: $date, scenario: $scenario})-[:CONTAINS]->(t)
WITH t, count(c) AS chain_count
WHERE chain_count <> 1
RETURN t.id AS trip_id,
       t.route_id AS route_id,
       chain_count
ORDER BY t.id;
