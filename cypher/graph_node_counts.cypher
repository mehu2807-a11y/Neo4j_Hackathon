// Count stored nodes by label via MATCH (n) RETURN labels(n)
MATCH (n)
RETURN labels(n) AS node_labels, count(n) AS count
ORDER BY count DESC;
