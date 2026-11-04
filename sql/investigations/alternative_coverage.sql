-- Intersect two independent histories. Each row is valid on [start_ms, end_ms).
-- A conflicting/null observation closes the previous interval just like any update.
CREATE OR REPLACE TEMP TABLE catalog_spans AS
WITH history AS (
    SELECT *, lead(property_ms, 1, 9223372036854775807) OVER (
        PARTITION BY item_id, property ORDER BY property_ms
    ) AS end_ms
    FROM property_history
)
SELECT a.item_id, c.value AS category_id, a.property_ms AS available_since,
       greatest(a.property_ms, c.property_ms) AS start_ms,
       least(a.end_ms, c.end_ms) AS end_ms
FROM history a JOIN history c ON a.item_id=c.item_id
 AND a.property_ms<c.end_ms AND c.property_ms<a.end_ms
WHERE a.property='available' AND try_cast(a.value AS INTEGER)=1
  AND c.property='categoryid' AND c.value IS NOT NULL;

CREATE OR REPLACE TEMP TABLE coverage_windows AS
SELECT * FROM (VALUES (0),(1),(7),(30)) w(max_age_days); -- 0 means unlimited

-- Sum additions and removals first, including simultaneous changes. Look up
-- category-level counts instead of expanding every visitor against every SKU.
CREATE OR REPLACE TEMP TABLE catalog_counts AS
WITH intervals AS (
    SELECT s.category_id, w.max_age_days, s.start_ms,
           CASE WHEN w.max_age_days=0 THEN s.end_ms ELSE least(s.end_ms,
                s.available_since + w.max_age_days::BIGINT * 86400000 + 1) END AS stop_ms
    FROM catalog_spans s CROSS JOIN coverage_windows w
), changes AS (
    SELECT i.category_id, i.max_age_days, e.at_ms, sum(e.delta)::BIGINT AS change
    FROM intervals i, LATERAL (VALUES (i.start_ms, 1), (i.stop_ms, -1)) e(at_ms, delta)
    WHERE i.start_ms<i.stop_ms GROUP BY ALL
)
SELECT category_id, max_age_days, at_ms, sum(change) OVER (
    PARTITION BY category_id, max_age_days ORDER BY at_ms
) ::BIGINT AS candidates FROM changes;

-- Match each visitor to one catalog snapshot. Availability updates for each
-- freshness policy are sparse, so fill forward within category before the ASOF.
CREATE OR REPLACE TABLE alternative_entry_coverage AS
WITH entries AS (
    SELECT v.visitor_id, v.first_ms, min(e.item_id) AS entry_item_id, v.first_category AS category_id,
           v.complete_7d
    FROM visitors v JOIN enriched_events e
      ON e.visitor_id = v.visitor_id AND e.ts_ms = v.first_ms AND e.event = 'view'
    WHERE v.first_event = 'view' AND v.first_available = 0
    GROUP BY ALL
), counts_at_change AS (
    SELECT category_id, at_ms,
      max(candidates) FILTER (WHERE max_age_days=0) AS unlimited,
      max(candidates) FILTER (WHERE max_age_days=1) AS day1,
      max(candidates) FILTER (WHERE max_age_days=7) AS day7,
      max(candidates) FILTER (WHERE max_age_days=30) AS day30
    FROM catalog_counts GROUP BY category_id, at_ms
), states AS (
    SELECT category_id, at_ms,
       last_value(unlimited IGNORE NULLS) OVER hist AS unlimited,
       last_value(day1 IGNORE NULLS) OVER hist AS day1,
       last_value(day7 IGNORE NULLS) OVER hist AS day7,
       last_value(day30 IGNORE NULLS) OVER hist AS day30
    FROM counts_at_change
    WINDOW hist AS (PARTITION BY category_id ORDER BY at_ms ROWS UNBOUNDED PRECEDING)
), matched AS (
    SELECT e.*, s.unlimited, s.day1, s.day7, s.day30
    FROM entries e ASOF LEFT JOIN states s
      ON e.category_id = s.category_id AND e.first_ms >= s.at_ms
)
SELECT m.visitor_id, m.first_ms, m.entry_item_id, m.category_id, m.complete_7d, w.max_age_days,
       CASE WHEN m.category_id IS NOT NULL THEN coalesce(CASE w.max_age_days
           WHEN 0 THEN m.unlimited WHEN 1 THEN m.day1 WHEN 7 THEN m.day7 WHEN 30 THEN m.day30 END, 0) END AS alternatives
FROM matched m CROSS JOIN coverage_windows w;
-- The entry SKU has status 0 at this same millisecond, so it cannot contribute.

CREATE OR REPLACE TABLE alternative_weekly_coverage AS
SELECT date_trunc('week',epoch_ms(first_ms))::DATE AS week, category_id, max_age_days,
       count(*) AS entries, count(alternatives) AS known_category,
       count(*) FILTER (WHERE alternatives>=1) AS with_one,
       count(*) FILTER (WHERE alternatives>=3) AS with_three,
       count(*) FILTER (WHERE complete_7d) AS mature_entries,
       count(*) FILTER (WHERE complete_7d AND alternatives>=1) AS mature_with_one,
       count(*) FILTER (WHERE complete_7d AND alternatives>=3) AS mature_with_three
FROM alternative_entry_coverage GROUP BY ALL;
