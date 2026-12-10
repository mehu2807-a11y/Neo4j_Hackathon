// Scenario fleet count summary; bind $scenario (e.g. "fleet_min", "depot_closed", "electric", "cut_k")
// Python example: db.execute(open("cypher/fleet_size.cypher").read(), {"scenario": "fleet_min"}).fetchall()
MATCH (s:Scenario {name: $scenario})-[:PRODUCES]->(c:Chain)
RETURN s.run_id AS run_id, s.name AS scenario, count(c) AS vehicles
ORDER BY s.run_id DESC;
