CREATE OR REPLACE TABLE item_funnel AS
WITH views AS (
 SELECT visitor_id, session_no, item_id, min(ts_ms) AS view_ms
 FROM session_events WHERE event = 'view' GROUP BY ALL
), carts AS (
 SELECT v.*, min(e.ts_ms) AS cart_ms
 FROM views v LEFT JOIN session_events e
 ON v.visitor_id = e.visitor_id AND v.session_no = e.session_no
 AND v.item_id = e.item_id AND e.event = 'addtocart' AND e.ts_ms > v.view_ms
 GROUP BY ALL
)
SELECT c.*, min(e.ts_ms) AS purchase_ms
FROM carts c LEFT JOIN session_events e
ON c.visitor_id = e.visitor_id AND c.session_no = e.session_no
AND c.item_id = e.item_id AND e.event = 'transaction' AND e.ts_ms > c.cart_ms
GROUP BY ALL;

CREATE OR REPLACE TABLE sessions AS
WITH base AS (
 SELECT visitor_id, session_no, min(ts_ms) AS start_ms, max(ts_ms) AS end_ms,
  count(*) AS n_events, count_if(event = 'view') AS n_views,
  count_if(event = 'addtocart') AS n_carts, count_if(event = 'transaction') AS n_purchase_events,
  first(event ORDER BY ts_ms, event, item_id, coalesce(transaction_id,-1)) AS entry_event,
  first(available ORDER BY ts_ms, event, item_id, coalesce(transaction_id,-1)) AS entry_available,
  first(category_id ORDER BY ts_ms, event, item_id, coalesce(transaction_id,-1)) AS entry_category
 FROM session_events GROUP BY ALL
), funnel AS (
 SELECT visitor_id, session_no, bool_or(cart_ms IS NOT NULL) AS ordered_cart,
  bool_or(purchase_ms IS NOT NULL) AS ordered_purchase
 FROM item_funnel GROUP BY ALL
)
SELECT b.*, epoch_ms(start_ms) AS session_start, epoch_ms(end_ms) AS session_end,
 n_purchase_events > 0 AS purchased, coalesce(f.ordered_cart, false) AS ordered_cart,
 coalesce(f.ordered_purchase, false) AS ordered_purchase,
 end_ms <= (SELECT max(ts_ms) FROM events) - 1800000 AS complete_session,
 session_no > 1 AS returning_observed,
 session_no - 1 AS previous_sessions,
 coalesce(sum(n_views) OVER history,0) AS previous_views,
 coalesce(sum((n_purchase_events>0)::INTEGER) OVER history,0) AS previous_purchase_sessions
FROM base b LEFT JOIN funnel f USING (visitor_id, session_no)
WINDOW history AS (PARTITION BY visitor_id ORDER BY session_no ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING);

CREATE OR REPLACE TABLE visitors AS
WITH firsts AS (
 SELECT visitor_id, min(start_ms) AS first_ms,
  first(entry_event ORDER BY session_no) AS first_event,
  first(entry_available ORDER BY session_no) AS first_available,
  first(entry_category ORDER BY session_no) AS first_category,
  count_if(complete_session) AS n_sessions,
  count_if(complete_session AND purchased) AS purchase_sessions
 FROM sessions GROUP BY ALL
)
SELECT f.*, epoch_ms(first_ms) AS first_seen,
 first_ms <= (SELECT max(ts_ms) FROM events) - 604800000 AS complete_7d,
 coalesce(bool_or(e.event='transaction' AND e.ts_ms > first_ms
                 AND e.ts_ms < first_ms + 604800000), false) AS bought_7d
FROM firsts f LEFT JOIN events e USING(visitor_id) GROUP BY ALL;
