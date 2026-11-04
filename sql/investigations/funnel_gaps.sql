-- Run on the existing MarketPulse database. All audit tables are connection-local.
CREATE OR REPLACE TEMP TABLE gap_purchases AS
SELECT DISTINCT e.visitor_id, e.session_no, e.item_id, e.ts_ms AS purchase_ms,
       s.n_views, s.n_carts, s.n_events
FROM sessions s
JOIN session_events e USING (visitor_id, session_no)
WHERE s.complete_session AND s.purchased AND NOT s.ordered_purchase
  AND e.event = 'transaction';

CREATE OR REPLACE TEMP TABLE gap_item_events AS
SELECT e.visitor_id, e.session_no, e.item_id, e.ts_ms, e.event
FROM session_events e
SEMI JOIN gap_purchases p USING (visitor_id, item_id)
WHERE e.event IN ('view', 'addtocart');

CREATE OR REPLACE TEMP TABLE gap_evidence AS
WITH within_session AS (
    SELECT p.*,
           min(e.ts_ms) FILTER (WHERE e.event = 'view') AS first_session_view_ms,
           min(e.ts_ms) FILTER (WHERE e.event = 'addtocart') AS first_session_cart_ms,
           max(e.ts_ms) FILTER (WHERE e.event = 'addtocart' AND e.ts_ms <= p.purchase_ms)
               AS cart_by_purchase_ms
    FROM gap_purchases p
    LEFT JOIN gap_item_events e USING (visitor_id, session_no, item_id)
    GROUP BY ALL
), carts AS (
    SELECT p.*, c.ts_ms AS cart_ms, c.session_no AS cart_session
    FROM within_session p
    ASOF LEFT JOIN (SELECT * FROM gap_item_events WHERE event = 'addtocart') c
      ON p.visitor_id = c.visitor_id AND p.item_id = c.item_id AND p.purchase_ms > c.ts_ms
), paths AS (
    -- The latest strictly earlier cart allows the largest set of earlier views.
    -- The latest such view gives the shortest observable span for this purchase.
    SELECT c.*, v.ts_ms AS view_ms, v.session_no AS view_session
    FROM carts c
    ASOF LEFT JOIN (SELECT * FROM gap_item_events WHERE event = 'view') v
      ON c.visitor_id = v.visitor_id AND c.item_id = v.item_id AND c.cart_ms > v.ts_ms
)
SELECT *, purchase_ms - view_ms AS span_ms,
       CASE
           WHEN purchase_ms - view_ms <= 7::BIGINT * 86400000 THEN 1
           WHEN first_session_view_ms <= cart_by_purchase_ms THEN 2
           WHEN first_session_view_ms IS NOT NULL AND first_session_cart_ms IS NOT NULL THEN 3
           WHEN n_views > 0 AND n_carts > 0 THEN 4
           WHEN n_views > 0 THEN 5
           WHEN n_carts > 0 THEN 6
           ELSE 7
       END AS reason_rank
FROM paths;

-- One strongest observed pattern per session. The tie-break picks an example
-- purchase only; all purchased items were checked before assigning a session.
CREATE OR REPLACE TEMP TABLE gap_sessions AS
SELECT * FROM gap_evidence
QUALIFY row_number() OVER (
    PARTITION BY visitor_id, session_no ORDER BY reason_rank, purchase_ms, item_id
) = 1;
