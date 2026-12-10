// Compare stored scenarios and their chains via (:Scenario)-[:PRODUCES]->(:Chain)
MATCH (s:Scenario)
OPTIONAL MATCH (s)-[:PRODUCES]->(c:Chain)
RETURN s.name AS scenario,
       s.run_id AS run_id,
       s.changes AS changes,
       s.result_vehicles AS reported_vehicles,
       count(c) AS stored_chains,
       sum(c.deadhead_km) AS total_deadhead_km
ORDER BY s.name, s.run_id DESC;
