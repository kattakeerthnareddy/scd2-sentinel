"""Repair-plan generation: SQL a human reviews and runs, never auto-applied.

Design rule (docs/adr/0002): the sentinel proposes, the owner disposes. Each
repairable check gets a deterministic, idempotent repair statement built from
the same contract the check ran against. Non-repairable findings get a
quarantine SELECT so a human can inspect the rows.
"""

from __future__ import annotations

from .checks.base import closed_end_expr, open_end_predicate
from .config import TableContract


def _open_literal(c: TableContract) -> str:
    return "NULL" if c.open_end_value is None else f"'{c.open_end_value}'"


def repair_overlaps(c: TableContract) -> str:
    end = closed_end_expr(c, c.valid_to)
    return f"""-- overlapping-windows: truncate each row's validity to its successor's start.
-- Idempotent: rows already ending at the successor's start are unaffected.
UPDATE {c.table} t
SET {c.valid_to} = n.next_vf
FROM (
    SELECT {c.natural_key} AS key, {c.valid_from} AS vf,
           LEAD({c.valid_from}) OVER (
               PARTITION BY {c.natural_key} ORDER BY {c.valid_from}, {end}) AS next_vf
    FROM {c.table}
) n
WHERE t.{c.natural_key} = n.key AND t.{c.valid_from} = n.vf
  AND n.next_vf IS NOT NULL AND {end.replace(c.valid_to, "t." + c.valid_to)} > n.next_vf;"""


def repair_multi_current(c: TableContract) -> str:
    return f"""-- multiple-current: keep the latest version current, close the others.
UPDATE {c.table} t
SET {c.is_current} = FALSE
FROM (
    SELECT {c.natural_key} AS key, MAX({c.valid_from}) AS max_vf
    FROM {c.table} WHERE {c.is_current} GROUP BY {c.natural_key} HAVING COUNT(*) > 1
) m
WHERE t.{c.natural_key} = m.key AND t.{c.is_current} AND t.{c.valid_from} < m.max_vf;"""


def repair_flag_drift(c: TableContract) -> str:
    is_open = open_end_predicate(c, c.valid_to)
    return f"""-- current-flag-drift: derive the flag from the window, the window is the truth.
UPDATE {c.table}
SET {c.is_current} = ({is_open});"""


def repair_duplicate_starts(c: TableContract) -> str:
    return f"""-- duplicate-version-start: keep one row per (key, valid_from), delete copies.
DELETE FROM {c.table}
WHERE rowid IN (
    SELECT rowid FROM (
        SELECT rowid, ROW_NUMBER() OVER (
            PARTITION BY {c.natural_key}, {c.valid_from} ORDER BY rowid) AS rn
        FROM {c.table}
    ) d WHERE d.rn > 1
);"""


def quarantine_reversed(c: TableContract) -> str:
    end = closed_end_expr(c, c.valid_to)
    return f"""-- reversed-window: not auto-repairable (cause unknowable from the row).
-- Quarantine is a move, not a copy: the row leaves the serving table so the
-- dimension stops lying while the source system is investigated.
CREATE TABLE IF NOT EXISTS {c.table}_quarantine AS
SELECT *, CURRENT_TIMESTAMP AS quarantined_at FROM {c.table} WHERE 1 = 0;
INSERT INTO {c.table}_quarantine
SELECT *, CURRENT_TIMESTAMP FROM {c.table} WHERE {end} < {c.valid_from};
DELETE FROM {c.table} WHERE {end} < {c.valid_from};"""


REPAIRERS = {
    "overlapping-windows": repair_overlaps,
    "multiple-current": repair_multi_current,
    "current-flag-drift": repair_flag_drift,
    "duplicate-version-start": repair_duplicate_starts,
    "reversed-window": quarantine_reversed,
}


def build_repair_plan(c: TableContract, failing_checks: list[str]) -> str:
    """Assemble the repair script for the checks that actually found violations."""
    parts = [
        "-- scd2-sentinel repair plan",
        f"-- table: {c.table}   key: {c.natural_key}",
        "-- REVIEW BEFORE RUNNING. Wrap in a transaction. Order matters:",
        "-- flags are repaired last because window repairs change which rows are open.",
        "BEGIN TRANSACTION;",
    ]
    # Deterministic, dependency-aware order; flag derivation must run after
    # window truncation, duplicates before overlap arithmetic.
    order = [
        "duplicate-version-start",
        "reversed-window",
        "overlapping-windows",
        "multiple-current",
        "current-flag-drift",
    ]
    for name in order:
        if name in failing_checks and name in REPAIRERS:
            parts.append("")
            parts.append(REPAIRERS[name](c))
    parts.append("")
    parts.append("COMMIT;")
    return "\n".join(parts)
