// Service-day context joining (:Feed)-[:HAS_DAY]->(:ServiceDay) and active trips/chains cleanly
MATCH (f:Feed)-[:HAS_DAY]->(sd:ServiceDay {date: $date})
OPTIONAL MATCH (t:Trip {service_date: $date})-[:RUNS_ON]->(sd)
WITH f, sd, count(DISTINCT t) AS trip_count
OPTIONAL MATCH (c:Chain {service_date: $date, scenario: 'fleet_min'})
RETURN f.id AS feed_id,
       f.name AS feed_name,
       f.version AS version,
       sd.date AS service_date,
       sd.day_type AS day_type,
       sd.turn_margin_s AS turn_margin_s,
       sd.model_version AS model_version,
       trip_count,
       count(DISTINCT c) AS chain_count;
