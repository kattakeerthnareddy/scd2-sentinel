-- GENERATED from scd2s.checks for the default contract
-- (table dim_customers, key customer_id, NULL open ends).
-- Regenerate with: python sql/regenerate.py

-- check: reversed-window [error] valid_to earlier than valid_from on the same row
SELECT customer_id AS key, valid_from AS valid_from, valid_to AS valid_to
    FROM dim_customers
    WHERE COALESCE(valid_to, TIMESTAMP '9999-12-31') < valid_from;

-- check: overlapping-windows [error] a row starts before its predecessor's validity ends
WITH ordered AS (
        SELECT customer_id AS key, valid_from AS vf, COALESCE(valid_to, TIMESTAMP '9999-12-31') AS vt,
               LAG(COALESCE(valid_to, TIMESTAMP '9999-12-31')) OVER (
                   PARTITION BY customer_id ORDER BY valid_from, COALESCE(valid_to, TIMESTAMP '9999-12-31')) AS prev_vt,
               LAG(valid_from) OVER (
                   PARTITION BY customer_id ORDER BY valid_from, COALESCE(valid_to, TIMESTAMP '9999-12-31')) AS prev_vf
        FROM dim_customers
    )
    SELECT key, prev_vf AS prev_valid_from, prev_vt AS prev_valid_to, vf AS valid_from
    FROM ordered
    WHERE prev_vt IS NOT NULL AND vf < prev_vt;

-- check: history-gap [warning] uncovered interval between consecutive versions of a key
WITH ordered AS (
        SELECT customer_id AS key, valid_from AS vf,
               LAG(COALESCE(valid_to, TIMESTAMP '9999-12-31')) OVER (
                   PARTITION BY customer_id ORDER BY valid_from, COALESCE(valid_to, TIMESTAMP '9999-12-31')) AS prev_vt
        FROM dim_customers
    )
    SELECT key, prev_vt AS gap_start, vf AS gap_end
    FROM ordered
    WHERE prev_vt IS NOT NULL AND vf > prev_vt;

-- check: multiple-current [error] more than one row flagged current for the same key
SELECT customer_id AS key, COUNT(*) AS current_rows
    FROM dim_customers
    WHERE is_current
    GROUP BY customer_id
    HAVING COUNT(*) > 1;

-- check: current-flag-drift [error] is_current disagrees with the open-ended validity window
SELECT customer_id AS key, valid_from AS valid_from,
           valid_to AS valid_to, is_current AS is_current
    FROM dim_customers
    WHERE (valid_to IS NULL AND NOT is_current)
       OR (NOT (valid_to IS NULL) AND is_current);

-- check: no-current-row [warning] key has history but no open row (legitimate if the entity was deleted)
SELECT customer_id AS key, MAX(COALESCE(valid_to, TIMESTAMP '9999-12-31')) AS last_valid_to
    FROM dim_customers
    GROUP BY customer_id
    HAVING MAX(CASE WHEN COALESCE(valid_to, TIMESTAMP '9999-12-31') = TIMESTAMP '9999-12-31' THEN 1 ELSE 0 END) = 0;

-- check: duplicate-version-start [error] two rows for the same key share a valid_from (merge collision or double load)
SELECT customer_id AS key, valid_from AS valid_from, COUNT(*) AS copies
    FROM dim_customers
    GROUP BY customer_id, valid_from
    HAVING COUNT(*) > 1;
