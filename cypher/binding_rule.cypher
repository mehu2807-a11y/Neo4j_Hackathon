// Rule bottleneck pricing via (:Rule)-[:BINDS]->(:Chain)
MATCH (r:Rule)-[b:BINDS]->(c:Chain)
RETURN r.id AS rule_id,
       r.text AS rule_text,
       max(b.cost_vehicles) AS cost_vehicles,
       max(b.cost_usd) AS cost_usd_per_year,
       count(c) AS chains_bound
ORDER BY cost_vehicles DESC, rule_id;
