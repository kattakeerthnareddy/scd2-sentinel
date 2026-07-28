"""Validity-window invariants: reversed rows, overlaps, and gaps.

All three are single-pass window-function queries: LAG over
(natural_key ORDER BY valid_from) puts each row next to its predecessor,
which is all SCD2 window arithmetic ever needs.
"""

from __future__ import annotations

from ..config import TableContract
from .base import Check, closed_end_expr


def _reversed_sql(c: TableContract) -> str:
    end = closed_end_expr(c, c.valid_to)
    return f"""
    SELECT {c.natural_key} AS key, {c.valid_from} AS valid_from, {c.valid_to} AS valid_to
    FROM {c.table}
    WHERE {end} < {c.valid_from}
    """


def _overlaps_sql(c: TableContract) -> str:
    # The (valid_from, closed_end) tie-break makes tied-start rows
    # deterministic: without it, LAG's order over ties is unspecified and
    # violation counts flap between runs (see tests/test_window_determinism.py).
    end = closed_end_expr(c, c.valid_to)
    return f"""
    WITH ordered AS (
        SELECT {c.natural_key} AS key, {c.valid_from} AS vf, {end} AS vt,
               LAG({end}) OVER (
                   PARTITION BY {c.natural_key} ORDER BY {c.valid_from}, {end}) AS prev_vt,
               LAG({c.valid_from}) OVER (
                   PARTITION BY {c.natural_key} ORDER BY {c.valid_from}, {end}) AS prev_vf
        FROM {c.table}
    )
    SELECT key, prev_vf AS prev_valid_from, prev_vt AS prev_valid_to, vf AS valid_from
    FROM ordered
    WHERE prev_vt IS NOT NULL AND vf < prev_vt
    """


def _gaps_sql(c: TableContract) -> str:
    end = closed_end_expr(c, c.valid_to)
    return f"""
    WITH ordered AS (
        SELECT {c.natural_key} AS key, {c.valid_from} AS vf,
               LAG({end}) OVER (
                   PARTITION BY {c.natural_key} ORDER BY {c.valid_from}, {end}) AS prev_vt
        FROM {c.table}
    )
    SELECT key, prev_vt AS gap_start, vf AS gap_end
    FROM ordered
    WHERE prev_vt IS NOT NULL AND vf > prev_vt
    """


CHECK_REVERSED = Check(
    name="reversed-window",
    severity="error",
    description="valid_to earlier than valid_from on the same row",
    sql=_reversed_sql,
    repairable=False,  # cause unknowable from the row alone; quarantine for review
)

CHECK_OVERLAPS = Check(
    name="overlapping-windows",
    severity="error",
    description="a row starts before its predecessor's validity ends",
    sql=_overlaps_sql,
    repairable=True,
)

CHECK_GAPS = Check(
    name="history-gap",
    severity="warning",
    description="uncovered interval between consecutive versions of a key",
    sql=_gaps_sql,
    repairable=False,  # the missing interval's attribute values do not exist to restore
)
