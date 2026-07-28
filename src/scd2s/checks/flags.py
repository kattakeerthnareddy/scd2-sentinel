"""Current-flag invariants: exactly one current row per live key, and the
flag must agree with the open-ended window."""

from __future__ import annotations

from ..config import TableContract
from .base import Check, closed_end_expr, open_end_predicate


def _multi_current_sql(c: TableContract) -> str:
    if c.is_current is None:
        return "SELECT 1 AS key WHERE 1 = 0"  # contract has no flag; check is vacuous
    return f"""
    SELECT {c.natural_key} AS key, COUNT(*) AS current_rows
    FROM {c.table}
    WHERE {c.is_current}
    GROUP BY {c.natural_key}
    HAVING COUNT(*) > 1
    """


def _flag_drift_sql(c: TableContract) -> str:
    if c.is_current is None:
        return "SELECT 1 AS key WHERE 1 = 0"
    is_open = open_end_predicate(c, c.valid_to)
    return f"""
    SELECT {c.natural_key} AS key, {c.valid_from} AS valid_from,
           {c.valid_to} AS valid_to, {c.is_current} AS is_current
    FROM {c.table}
    WHERE ({is_open} AND NOT {c.is_current})
       OR (NOT ({is_open}) AND {c.is_current})
    """


def _missing_current_sql(c: TableContract) -> str:
    end = closed_end_expr(c, c.valid_to)
    return f"""
    SELECT {c.natural_key} AS key, MAX({end}) AS last_valid_to
    FROM {c.table}
    GROUP BY {c.natural_key}
    HAVING MAX(CASE WHEN {end} = TIMESTAMP '9999-12-31' THEN 1 ELSE 0 END) = 0
    """


CHECK_MULTI_CURRENT = Check(
    name="multiple-current",
    severity="error",
    description="more than one row flagged current for the same key",
    sql=_multi_current_sql,
    repairable=True,
)

CHECK_FLAG_DRIFT = Check(
    name="current-flag-drift",
    severity="error",
    description="is_current disagrees with the open-ended validity window",
    sql=_flag_drift_sql,
    repairable=True,
)

CHECK_MISSING_CURRENT = Check(
    name="no-current-row",
    severity="warning",
    description="key has history but no open row (legitimate if the entity was deleted)",
    sql=_missing_current_sql,
    repairable=False,
)
