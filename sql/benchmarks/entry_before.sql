WITH entries AS (
    SELECT v.visitor_id, v.first_ms, e.item_id AS entry_item_id, v.first_category AS category_id,
           v.complete_7d
    FROM visitors v JOIN enriched_events e
      ON e.visitor_id=v.visitor_id AND e.ts_ms=v.first_ms AND e.event='view'
    WHERE v.first_event='view' AND v.first_available=0
    QUALIFY row_number() OVER (PARTITION BY v.visitor_id ORDER BY e.item_id)=1
)
SELECT e.*, w.max_age_days,
       CASE WHEN e.category_id IS NOT NULL THEN coalesce(c.candidates,0) END AS alternatives
FROM entries e CROSS JOIN coverage_windows w
ASOF LEFT JOIN catalog_counts c ON e.category_id=c.category_id
 AND w.max_age_days=c.max_age_days AND e.first_ms>=c.at_ms;
