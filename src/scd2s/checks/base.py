from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Callable

import duckdb

from ..config import TableContract

# Upper bound on materialized violation rows per check; README documents it.
MAX_VIOLATION_ROWS = int(os.environ.get("SCD2S_MAX_VIOLATION_ROWS", "1000000"))


@dataclass(frozen=True)
class Check:
    name: str
    severity: str  # "error" (invariant broken) or "warning" (suspicious, may be legit)
    description: str
    sql: Callable[[TableContract], str]
    repairable: bool


@dataclass
class Finding:
    check: str
    severity: str
    violations: int
    sample: list[tuple]
    elapsed_ms: float


def open_end_predicate(c: TableContract, col: str) -> str:
    """SQL predicate: is this row's end column 'open' under the contract?"""
    if c.open_end_value is None:
        return f"{col} IS NULL"
    return f"{col} = '{c.open_end_value}'"


def closed_end_expr(c: TableContract, col: str) -> str:
    """SQL expr for the end value usable in comparisons (NULL treated as +infinity)."""
    if c.open_end_value is None:
        return f"COALESCE({col}, TIMESTAMP '9999-12-31')"
    return (
        f"CASE WHEN {col} = '{c.open_end_value}' THEN TIMESTAMP '9999-12-31' ELSE {col} END"
    )


def run_check(
    con: duckdb.DuckDBPyConnection, check: Check, contract: TableContract, sample_n: int = 5
) -> Finding:
    t0 = time.perf_counter()
    sql = check.sql(contract)
    rows = con.execute(f"SELECT * FROM ({sql}) v LIMIT {MAX_VIOLATION_ROWS}").fetchall()
    elapsed = (time.perf_counter() - t0) * 1000
    return Finding(
        check=check.name,
        severity=check.severity,
        violations=len(rows),
        sample=rows[:sample_n],
        elapsed_ms=round(elapsed, 2),
    )
