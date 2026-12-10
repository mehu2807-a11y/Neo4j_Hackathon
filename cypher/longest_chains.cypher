// Rank longest solved vehicle duties on (:Chain {scenario: 'fleet_min'})
MATCH (c:Chain {scenario: 'fleet_min'})
RETURN c.id AS chain_id,
       c.service_date AS service_date,
       c.depot_id AS depot_id,
       c.trips AS trips,
       c.drive_s AS drive_s,
       c.deadhead_km AS deadhead_km,
       c.legal AS legal
ORDER BY c.drive_s DESC, chain_id
LIMIT 20;
