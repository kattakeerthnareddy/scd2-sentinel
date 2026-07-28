"""Key-level invariants."""

from __future__ import annotations

from ..config import TableContract
from .base import Check


def _duplicate_starts_sql(c: TableContract) -> str:
    return f"""
    SELECT {c.natural_key} AS key, {c.valid_from} AS valid_from, COUNT(*) AS copies
    FROM {c.table}
    GROUP BY {c.natural_key}, {c.valid_from}
    HAVING COUNT(*) > 1
    """


CHECK_DUPLICATE_STARTS = Check(
    name="duplicate-version-start",
    severity="error",
    description="two rows for the same key share a valid_from (merge collision or double load)",
    sql=_duplicate_starts_sql,
    repairable=True,
)
