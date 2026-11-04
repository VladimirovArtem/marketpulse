CREATE OR REPLACE TABLE daily_metrics AS
SELECT session_start::DATE AS day, count(*) AS sessions,
 count(DISTINCT visitor_id) AS visitors, count_if(purchased) AS purchase_sessions,
 count_if(n_views>0) AS viewed_sessions, count_if(ordered_cart) AS ordered_cart_sessions,
 count_if(ordered_purchase) AS ordered_purchase_sessions
FROM sessions WHERE complete_session GROUP BY ALL ORDER BY day;

-- First-observed cohorts, not registration cohorts. Null cells are unobserved.
CREATE OR REPLACE TABLE retention AS
WITH activity AS (
 SELECT DISTINCT visitor_id, date_trunc('week', event_at)::DATE AS activity_week FROM events
), cohorts AS (
 SELECT visitor_id, date_trunc('week', first_seen)::DATE AS cohort FROM visitors
), sizes AS (SELECT cohort, count(*) AS cohort_size FROM cohorts GROUP BY ALL)
SELECT s.cohort, k.range AS week, s.cohort_size,
 CASE WHEN s.cohort + (k.range+1)*INTERVAL '7 days' <= (SELECT max(event_at) FROM events)
 THEN count(DISTINCT a.visitor_id) END AS retained
FROM sizes s CROSS JOIN range(5) k
LEFT JOIN cohorts c ON c.cohort=s.cohort
LEFT JOIN activity a ON a.visitor_id=c.visitor_id AND a.activity_week=s.cohort+k.range*INTERVAL '7 days'
GROUP BY s.cohort, k.range, s.cohort_size ORDER BY cohort, week;

CREATE OR REPLACE TABLE availability_cohorts AS
SELECT first_available AS available, coalesce(first_category,'unknown') AS category,
 date_trunc('week', first_seen)::DATE AS week,
 count(*) AS visitors, count_if(bought_7d) AS buyers
FROM visitors WHERE complete_7d AND first_event='view' AND first_available IN (0,1)
GROUP BY ALL;

-- All feature values below are available at session entry. The label is future.
CREATE OR REPLACE TABLE ml_features AS
SELECT visitor_id, session_no, session_start, session_end,
 hour(session_start) AS hour, dayofweek(session_start) AS weekday,
 coalesce(entry_available,-1) AS available, coalesce(entry_category,'unknown') AS category,
 previous_sessions, previous_views, previous_purchase_sessions,
 purchased::INTEGER AS target
FROM sessions WHERE entry_event='view' AND complete_session;
