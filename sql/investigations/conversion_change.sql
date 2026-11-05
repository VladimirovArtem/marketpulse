-- Symmetric Kitagawa decomposition of an observational rate change.
-- Parameters: baseline week, comparison week. Weights use the WHOLE population.
-- Strata absent in one period are reported separately; their rates are not imputed.
WITH before_period AS (
    SELECT category,availability,visitors n0,buyers b0 FROM change_weekly WHERE week=?
), after_period AS (
    SELECT category,availability,visitors n1,buyers b1 FROM change_weekly WHERE week=?
), joined AS (
    SELECT coalesce(a.category,b.category) category,coalesce(a.availability,b.availability) availability,
      coalesce(n0,0) n0,coalesce(b0,0) b0,coalesce(n1,0) n1,coalesce(b1,0) b1
    FROM before_period a FULL OUTER JOIN after_period b USING(category,availability)
), rates AS (
    SELECT *,n0::DOUBLE/sum(n0) OVER () w0,n1::DOUBLE/sum(n1) OVER () w1,
      b0::DOUBLE/nullif(n0,0) r0,b1::DOUBLE/nullif(n1,0) r1 FROM joined
)
SELECT *,
 CASE WHEN n0>0 AND n1>0 THEN (w1-w0)*(r1+r0)/2 ELSE 0 END composition,
 CASE WHEN n0>0 AND n1>0 THEN (r1-r0)*(w1+w0)/2 ELSE 0 END within_stratum,
 CASE WHEN n0=0 THEN w1*r1 WHEN n1=0 THEN -w0*r0 ELSE 0 END entry_exit,
 coalesce(w1*r1,0)-coalesce(w0*r0,0) total_contribution
FROM rates ORDER BY abs(total_contribution) DESC,category,availability;
