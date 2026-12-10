// Local route neighborhood: active trips via (:Trip)-[:ON_ROUTE]->(:Route) and chains via [:CONTAINS]
MATCH (t:Trip {service_date: $date})-[:ON_ROUTE]->(r:Route {id: $route_id})
OPTIONAL MATCH (c:Chain {service_date: $date, scenario: $scenario})-[rel:CONTAINS]->(t)
RETURN r.id AS route_id,
       r.short_name AS route_short_name,
       t.id AS trip_id,
       t.start_s AS start_s,
       t.end_s AS end_s,
       t.start_stop AS start_stop,
       t.end_stop AS end_stop,
       c.id AS chain_id,
       c.depot_id AS depot_id
ORDER BY t.start_s, t.id
LIMIT 80;
