-- All timestamps are UTC. Exact duplicate rows are removed; ambiguous ties
-- are ordered deterministically, but the funnel requires strictly later times.
CREATE OR REPLACE TABLE events AS
SELECT DISTINCT timestamp AS ts_ms, epoch_ms(timestamp) AS event_at,
       visitorid AS visitor_id, event, itemid AS item_id, transactionid AS transaction_id
FROM raw_events;

CREATE OR REPLACE TABLE property_history AS
SELECT itemid AS item_id, timestamp AS property_ms, property,
       CASE WHEN count(DISTINCT value) = 1 THEN min(value) END AS value
FROM raw_properties WHERE property IN ('available', 'categoryid')
GROUP BY ALL;

CREATE OR REPLACE TABLE enriched_events AS
SELECT e.*, try_cast(a.value AS INTEGER) AS available,
       a.property_ms AS availability_observed_ms,
       c.value AS category_id, c.property_ms AS category_observed_ms
FROM events e
ASOF LEFT JOIN (SELECT * FROM property_history WHERE property = 'available') a
  ON e.item_id = a.item_id AND e.ts_ms >= a.property_ms
ASOF LEFT JOIN (SELECT * FROM property_history WHERE property = 'categoryid') c
  ON e.item_id = c.item_id AND e.ts_ms >= c.property_ms;

CREATE OR REPLACE TABLE session_events AS
WITH gaps AS (
 SELECT *, ts_ms - lag(ts_ms) OVER w AS gap_ms
 FROM enriched_events
 WINDOW w AS (PARTITION BY visitor_id ORDER BY ts_ms, event, item_id, coalesce(transaction_id, -1))
)
SELECT *, sum(CASE WHEN gap_ms IS NULL OR gap_ms > 1800000 THEN 1 ELSE 0 END)
 OVER (PARTITION BY visitor_id ORDER BY ts_ms, event, item_id, coalesce(transaction_id, -1)
       ROWS UNBOUNDED PRECEDING)::BIGINT AS session_no
FROM gaps;
