// Graph invariant: consecutive (:Chain)-[:CONTAINS]->(:Trip) steps must increase monotonically in time
MATCH (c:Chain {service_date: $date, scenario: $scenario})-[r1:CONTAINS]->(t1:Trip),
      (c)-[r2:CONTAINS]->(t2:Trip)
WHERE r2.seq = r1.seq + 1 AND t2.start_s < t1.end_s
RETURN c.id AS chain_id,
       r1.seq AS seq1,
       t1.id AS trip1,
       t1.end_s AS trip1_end_s,
       r2.seq AS seq2,
       t2.id AS trip2,
       t2.start_s AS trip2_start_s
ORDER BY c.id, r1.seq;
