// Impact of closing a depot traced from (:Depot)-[:DEPOT_ACCESS]->(:Trip)<-[:CONTAINS]-(:Chain)
MATCH (d:Depot {id: $depot_id})-[da:DEPOT_ACCESS]->(t:Trip {service_date: $date})<-[:CONTAINS]-(c:Chain {service_date: $date, scenario: $scenario})
RETURN c.id AS chain_id,
       c.depot_id AS assigned_depot_id,
       d.id AS queried_depot_id,
       count(DISTINCT t) AS accessible_trips_in_chain,
       min(da.deadhead_km) AS min_access_km,
       max(CASE WHEN c.depot_id = d.id THEN 1 ELSE 0 END) AS assigned_to_closed_depot,
       c.drive_s AS chain_drive_s,
       c.deadhead_km AS chain_deadhead_km
ORDER BY assigned_to_closed_depot DESC, chain_id;
