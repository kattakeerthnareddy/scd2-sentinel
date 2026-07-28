"""Run all checks against a table and assemble findings plus the repair plan."""

from __future__ import annotations

from pathlib import Path

import duckdb

from .checks import ALL_CHECKS, Finding, run_check
from .config import TableContract
from .log import ctx, get_logger
from .repair import build_repair_plan

logger = get_logger("scd2s.runner")


class InputError(ValueError):
    """Raised when the input source cannot be loaded."""


def load_input(
    con: duckdb.DuckDBPyConnection, input_path: str | Path, contract: TableContract
) -> None:
    """Load a CSV/Parquet export as the contract's table name."""
    p = Path(input_path)
    if not p.exists():
        raise InputError(f"input file not found: {p}")
    if p.suffix.lower() == ".parquet":
        reader = f"read_parquet('{p.as_posix()}')"
    elif p.suffix.lower() == ".csv":
        reader = f"read_csv('{p.as_posix()}', header=true)"
    else:
        raise InputError(f"unsupported input format: {p.suffix} (use .csv or .parquet)")
    con.execute(f"CREATE OR REPLACE TABLE {contract.table} AS SELECT * FROM {reader}")
    cols = {row[0].lower() for row in con.execute(f"DESCRIBE {contract.table}").fetchall()}
    needed = {contract.natural_key.lower(), contract.valid_from.lower(),
              contract.valid_to.lower()}
    if contract.is_current:
        needed.add(contract.is_current.lower())
    missing = needed - cols
    if missing:
        raise InputError(f"table is missing contract columns: {sorted(missing)}")


def validate(
    con: duckdb.DuckDBPyConnection, contract: TableContract
) -> tuple[list[Finding], str | None]:
    """Run every check; return findings and a repair plan if anything repairable failed."""
    findings = [run_check(con, check, contract) for check in ALL_CHECKS]
    failing_repairable = [
        f.check for f in findings
        if f.violations > 0 and next(c for c in ALL_CHECKS if c.name == f.check).repairable
    ]
    # reversed-window is not repairable but gets a quarantine block in the plan.
    failing_all = [f.check for f in findings if f.violations > 0]
    plan = None
    if failing_repairable or "reversed-window" in failing_all:
        plan_checks = failing_repairable + (
            ["reversed-window"] if "reversed-window" in failing_all else []
        )
        plan = build_repair_plan(contract, plan_checks)
    logger.info(
        "validation complete",
        extra=ctx(
            table=contract.table,
            checks=len(findings),
            failing=len(failing_all),
            total_violations=sum(f.violations for f in findings),
        ),
    )
    return findings, plan
