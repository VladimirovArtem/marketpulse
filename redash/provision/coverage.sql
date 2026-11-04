SELECT week AS "Неделя", sum(entries) AS "Входы",
       sum(with_one) AS "С одной и более", sum(with_three) AS "С тремя и более",
       round(100.0 * sum(with_one) / sum(entries), 2) AS "Одна и более, %",
       round(100.0 * sum(with_three) / sum(entries), 2) AS "Три и более, %"
FROM alternative_weekly_coverage
WHERE max_age_days = CAST('{{ freshness }}' AS INTEGER)
  AND ('{{ category }}' = 'ALL' OR coalesce(category_id, 'UNKNOWN') = '{{ category }}')
GROUP BY week ORDER BY week
