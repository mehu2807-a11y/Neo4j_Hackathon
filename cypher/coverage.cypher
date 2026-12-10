// Verify 100% trip coverage via (:Trip)-[:RUNS_ON]->(:ServiceDay) and (:Chain)-[:CONTAINS]->(:Trip)
MATCH (sd:ServiceDay)
OPTIONAL MATCH (t:Trip)-[:RUNS_ON]->(sd)
OPTIONAL MATCH (c:Chain {scenario: 'fleet_min', service_date: sd.date})-[:CONTAINS]->(t)
WITH sd,
     count(DISTINCT t) AS total_trips,
     count(DISTINCT CASE WHEN c IS NULL THEN t ELSE NULL END) AS uncovered_trips
RETURN sd.day_type AS day_type,
       sd.date AS date,
       total_trips,
       uncovered_trips
ORDER BY sd.date;
