// Identify trips with zero incoming or zero outgoing (:Trip)-[:CAN_FOLLOW]->(:Trip) edges without cartesian expansion
MATCH (t:Trip {service_date: $date})
OPTIONAL MATCH (:Trip)-[pin:CAN_FOLLOW]->(t)
WITH t, count(pin) AS in_deg
OPTIONAL MATCH (t)-[pout:CAN_FOLLOW]->(:Trip)
WITH t, in_deg, count(pout) AS out_deg
WHERE in_deg = 0 OR out_deg = 0
RETURN t.id AS trip_id,
       t.route_id AS route_id,
       t.start_s AS start_s,
       t.end_s AS end_s,
       in_deg,
       out_deg
ORDER BY t.start_s, t.id
LIMIT 100;
