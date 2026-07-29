-- GENERATED example: repair plan produced by `scd2s validate` on the
-- bundled corrupted demo. Regenerate with: python sql/regenerate.py

-- scd2-sentinel repair plan
-- table: dim_customers   key: customer_id
-- REVIEW BEFORE RUNNING. Wrap in a transaction. Order matters:
-- flags are repaired last because window repairs change which rows are open.
BEGIN TRANSACTION;

-- duplicate-version-start: keep one row per (key, valid_from), delete copies.
DELETE FROM dim_customers
WHERE rowid IN (
    SELECT rowid FROM (
        SELECT rowid, ROW_NUMBER() OVER (
            PARTITION BY customer_id, valid_from ORDER BY rowid) AS rn
        FROM dim_customers
    ) d WHERE d.rn > 1
);

-- reversed-window: not auto-repairable (cause unknowable from the row).
-- Quarantine is a move, not a copy: the row leaves the serving table so the
-- dimension stops lying while the source system is investigated.
CREATE TABLE IF NOT EXISTS dim_customers_quarantine AS
SELECT *, CURRENT_TIMESTAMP AS quarantined_at FROM dim_customers WHERE 1 = 0;
INSERT INTO dim_customers_quarantine
SELECT *, CURRENT_TIMESTAMP FROM dim_customers WHERE COALESCE(valid_to, TIMESTAMP '9999-12-31') < valid_from;
DELETE FROM dim_customers WHERE COALESCE(valid_to, TIMESTAMP '9999-12-31') < valid_from;

-- overlapping-windows: truncate each row's validity to its successor's start.
-- Idempotent: rows already ending at the successor's start are unaffected.
UPDATE dim_customers t
SET valid_to = n.next_vf
FROM (
    SELECT customer_id AS key, valid_from AS vf,
           LEAD(valid_from) OVER (
               PARTITION BY customer_id ORDER BY valid_from, COALESCE(valid_to, TIMESTAMP '9999-12-31')) AS next_vf
    FROM dim_customers
) n
WHERE t.customer_id = n.key AND t.valid_from = n.vf
  AND n.next_vf IS NOT NULL AND COALESCE(t.valid_to, TIMESTAMP '9999-12-31') > n.next_vf;

-- multiple-current: keep the latest version current, close the others.
UPDATE dim_customers t
SET is_current = FALSE
FROM (
    SELECT customer_id AS key, MAX(valid_from) AS max_vf
    FROM dim_customers WHERE is_current GROUP BY customer_id HAVING COUNT(*) > 1
) m
WHERE t.customer_id = m.key AND t.is_current AND t.valid_from < m.max_vf;

-- current-flag-drift: derive the flag from the window, the window is the truth.
UPDATE dim_customers
SET is_current = (valid_to IS NULL);

COMMIT;