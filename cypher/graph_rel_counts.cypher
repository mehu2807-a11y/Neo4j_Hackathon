// Count stored relationships by type via MATCH ()-[r]->() RETURN type(r)
MATCH ()-[r]->()
RETURN type(r) AS rel_type, count(r) AS count
ORDER BY count DESC;
