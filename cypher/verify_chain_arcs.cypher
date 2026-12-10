// Graph invariant: consecutive trips in a (:Chain)-[:CONTAINS]->(:Trip) obey CAN_FOLLOW feasibility and R6 layover/deadhead bounds
MATCH (c:Chain {service_date: $date, scenario: $scenario})-[r1:CONTAINS]->(t1:Trip),
      (c)-[r2:CONTAINS]->(t2:Trip)
WHERE r2.seq = r1.seq + 1
OPTIONAL MATCH (t1)-[cf:CAN_FOLLOW]->(t2)
WITH c, r1, r2, t1, t2, cf
WHERE (cf IS NOT NULL AND cf.feasible = false)
   OR (r2.deadhead_s > $max_dh_s)
   OR ((t2.start_s - t1.end_s) < (r2.deadhead_s + $min_layover_s))
RETURN c.id AS chain_id,
       r1.seq AS seq,
       t1.id AS from_trip,
       t2.id AS to_trip,
       r2.deadhead_s AS deadhead_s,
       (t2.start_s - t1.end_s) AS gap_s,
       cf IS NOT NULL AS has_can_follow_edge
ORDER BY c.id, r1.seq;
