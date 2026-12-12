-- Bind :as_of in ISO format. A flagged result takes priority over its due date.
WITH status AS (
    SELECT *, CASE
        WHEN verdict='FAIL' THEN 1
        WHEN verdict='REVIEW' THEN 2
        WHEN run_id IS NULL THEN 3
        WHEN due_on < :as_of THEN 4
        WHEN due_on <= date(:as_of, '+30 days') THEN 5
        ELSE 6 END AS priority
    FROM latest
)
SELECT tag, CASE priority WHEN 1 THEN 'FAIL' WHEN 2 THEN 'REVIEW'
       WHEN 3 THEN 'NO HISTORY' WHEN 4 THEN 'OVERDUE'
       WHEN 5 THEN 'DUE SOON' ELSE 'CURRENT' END AS status,
       due_on, peak_pct, hysteresis_pct, bias_change_pct
FROM status ORDER BY priority, due_on, tag;
