-- Eligibility uses only properties already known at the first view.
-- Separate temp tables preserve the published four-policy coverage benchmark.
CREATE OR REPLACE TEMP TABLE sensitivity_spans AS
WITH history AS (
    SELECT *, lead(property_ms,1,9223372036854775807) OVER (
        PARTITION BY item_id,property ORDER BY property_ms) AS end_ms
    FROM property_history
)
SELECT a.item_id,c.value category_id,a.property_ms available_since,
       greatest(a.property_ms,c.property_ms) start_ms,least(a.end_ms,c.end_ms) end_ms
FROM history a JOIN history c ON a.item_id=c.item_id
 AND a.property_ms<c.end_ms AND c.property_ms<a.end_ms
WHERE a.property='available' AND try_cast(a.value AS INTEGER)=1
  AND c.property='categoryid' AND c.value IS NOT NULL;

CREATE OR REPLACE TEMP TABLE sensitivity_counts AS
WITH intervals AS (
    SELECT category_id,w.age_days,start_ms,
           least(end_ms,available_since+w.age_days::BIGINT*86400000+1) stop_ms
    FROM sensitivity_spans CROSS JOIN (VALUES (1),(3),(7)) w(age_days)
), changes AS (
    SELECT category_id,age_days,e.at_ms,sum(e.delta)::BIGINT change
    FROM intervals,LATERAL (VALUES(start_ms,1),(stop_ms,-1)) e(at_ms,delta)
    WHERE start_ms<stop_ms GROUP BY ALL
)
SELECT category_id,age_days,at_ms,sum(change) OVER (
    PARTITION BY category_id,age_days ORDER BY at_ms)::BIGINT candidates FROM changes;

CREATE OR REPLACE TEMP TABLE sensitivity_outcomes AS
SELECT v.visitor_id,v.first_ms,v.first_available,v.first_category,
       min(e.ts_ms) FILTER (WHERE e.event='transaction' AND e.ts_ms>v.first_ms) first_purchase_ms
FROM visitors v LEFT JOIN events e USING(visitor_id)
WHERE v.first_event='view' GROUP BY ALL;

CREATE OR REPLACE TEMP TABLE sensitivity_entries AS
WITH entries AS (
    SELECT v.*,w.age_days FROM sensitivity_outcomes v CROSS JOIN (VALUES(1),(3),(7)) w(age_days)
    WHERE first_available=0
)
SELECT e.*, CASE WHEN e.first_category IS NOT NULL THEN coalesce(c.candidates,0) END alternatives
FROM entries e ASOF LEFT JOIN sensitivity_counts c
 ON e.first_category=c.category_id AND e.age_days=c.age_days AND e.first_ms>=c.at_ms;
