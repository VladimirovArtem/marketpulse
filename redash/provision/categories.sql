SELECT name, value FROM (
    SELECT 'Все категории' AS name, 'ALL' AS value, 0 AS priority, 0 AS volume
    UNION ALL
    SELECT 'Категория неизвестна', 'UNKNOWN', 1, 0
    UNION ALL
    SELECT '№ ' || category_id, category_id, 2, sum(entries)
    FROM alternative_weekly_coverage WHERE max_age_days=7 AND category_id IS NOT NULL
    GROUP BY category_id
) ORDER BY priority, volume DESC, value
