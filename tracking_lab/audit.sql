-- Lab SQLite only. 'source_events' records intent before transport; deliveries
-- are intentionally append-only, so an injected retry is observable.
CREATE VIEW IF NOT EXISTS received AS
SELECT run, event_id, visitor, kind, item, parent_id, order_id, at_ms,
       count(*) AS copies
FROM deliveries GROUP BY run,event_id,visitor,kind,item,parent_id,order_id,at_ms;

CREATE VIEW IF NOT EXISTS delivery_checks AS
SELECT s.run, s.visitor, s.event_id, s.kind, s.at_ms,
       coalesce(r.copies,0) AS copies
FROM source_events s LEFT JOIN received r USING(run,event_id);

DROP VIEW IF EXISTS visitor_outcomes;
CREATE VIEW visitor_outcomes AS
SELECT a.*,
   (SELECT min(e.at_ms) FROM received e WHERE e.run=a.run AND e.visitor=a.visitor
          AND e.kind='order' AND e.at_ms>=a.at_ms AND e.at_ms<a.at_ms+604800000) AS first_order_ms,
   (SELECT min(s.at_ms) FROM source_events s WHERE s.run=a.run AND s.visitor=a.visitor
          AND s.kind='order' AND s.at_ms>=a.at_ms AND s.at_ms<a.at_ms+604800000) AS source_order_ms
FROM assignments a;
