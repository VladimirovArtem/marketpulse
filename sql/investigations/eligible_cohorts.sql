-- Use the same calendar for every rule, including dates with zero eligible traffic.
-- Eligibility depends only on the catalog at first view. Maturity is for measuring outcomes.
WITH calendar AS (
    SELECT min(first_seen::DATE) AS start_date, max(first_seen::DATE) AS last_date,
           max(first_seen::DATE) FILTER (WHERE complete_7d) AS last_mature_date
    FROM visitors WHERE first_event='view'
), rules(label, max_age_days, min_items) AS (
    VALUES ('all_unavailable',7,0), ('one_fresh',7,1), ('three_fresh',7,3), ('three_any_age',0,3)
)
SELECT r.label, c.start_date, c.last_date, c.last_mature_date,
       count(v.visitor_id) AS all_entries,
       count(v.visitor_id) FILTER (WHERE e.complete_7d) AS visitors,
       count(v.visitor_id) FILTER (WHERE e.complete_7d AND v.bought_7d) AS buyers
FROM rules r CROSS JOIN calendar c
LEFT JOIN alternative_entry_coverage e ON e.max_age_days=r.max_age_days
 AND (r.min_items=0 OR e.alternatives>=r.min_items)
LEFT JOIN visitors v ON v.visitor_id=e.visitor_id
GROUP BY ALL ORDER BY r.label;
