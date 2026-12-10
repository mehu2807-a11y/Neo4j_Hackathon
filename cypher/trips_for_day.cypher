// Retrieve active trips and route/stop relations via (:Trip)-[:ON_ROUTE]->(:Route), [:STARTS_AT], [:ENDS_AT]
MATCH (t:Trip {service_date: $date})-[:ON_ROUTE]->(r:Route),
      (t)-[:STARTS_AT]->(s1:Stop),
      (t)-[:ENDS_AT]->(s2:Stop)
RETURN t.id AS id,
       t.seq AS seq,
       r.id AS route_id,
       r.short_name AS route_short_name,
       t.dir AS dir,
       t.start_s AS start_s,
       t.end_s AS end_s,
       s1.id AS start_stop,
       s1.name AS start_stop_name,
       s1.lat AS start_lat,
       s1.lon AS start_lon,
       s2.id AS end_stop,
       s2.name AS end_stop_name,
       s2.lat AS end_lat,
       s2.lon AS end_lon,
       t.km AS km,
       t.block_id AS block_id,
       t.service_id AS service_id,
       t.rider_weight AS rider_weight
ORDER BY t.seq;
