"""Check registry: every SCD2 invariant the sentinel validates.

Each check compiles to one set-based SQL statement against the contract
(docs/adr/0001). A check returns violation rows, never mutates data.
"""

from __future__ import annotations

from .base import Check, Finding, run_check
from .flags import CHECK_FLAG_DRIFT, CHECK_MISSING_CURRENT, CHECK_MULTI_CURRENT
from .keys import CHECK_DUPLICATE_STARTS
from .windows import CHECK_GAPS, CHECK_OVERLAPS, CHECK_REVERSED

ALL_CHECKS: list[Check] = [
    CHECK_REVERSED,
    CHECK_OVERLAPS,
    CHECK_GAPS,
    CHECK_MULTI_CURRENT,
    CHECK_FLAG_DRIFT,
    CHECK_MISSING_CURRENT,
    CHECK_DUPLICATE_STARTS,
]

__all__ = ["ALL_CHECKS", "Check", "Finding", "run_check"]
