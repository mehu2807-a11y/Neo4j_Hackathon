MATCH (s:Scenario {name: $scenario})-[:PRODUCES]->(c:Chain)
RETURN s.run_id AS run_id, s.name AS scenario, count(c) AS vehicles
ORDER BY s.run_id DESC;
