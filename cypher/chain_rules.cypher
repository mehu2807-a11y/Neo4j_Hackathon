// Rules binding a scenario's chains via (:Rule)-[b:BINDS]->(:Chain)
MATCH (r:Rule)-[b:BINDS]->(c:Chain {service_date: $date, scenario: $scenario})
RETURN r.id AS rule_id,
       r.text AS rule_text,
       c.id AS chain_id,
       b.cost_vehicles AS cost_vehicles,
       b.cost_usd AS cost_usd
ORDER BY b.cost_vehicles DESC, r.id, c.id;
