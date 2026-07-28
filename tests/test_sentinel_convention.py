"""Shops that use a high-date sentinel (9999-12-31) instead of NULL open ends
must get identical behavior, checks and repairs both."""

import duckdb

from scd2s.config import TableContract
from scd2s.runner import validate

CONTRACT = TableContract(
    table="dim_x", natural_key="id", valid_from="eff_start",
    valid_to="eff_end", is_current="cur", open_end_value="9999-12-31",
)


def build():
    con = duckdb.connect()
    con.execute(
        """
        CREATE TABLE dim_x (id INT, eff_start TIMESTAMP, eff_end TIMESTAMP, cur BOOLEAN);
        INSERT INTO dim_x VALUES
         (1, '2022-01-01', '2022-06-01', FALSE),
         (1, '2022-06-01', '9999-12-31', TRUE),
         (2, '2022-01-01', '2022-03-01', TRUE),
         (3, '2022-01-01', '9999-12-31', FALSE),
         (4, '2022-05-01', '9999-12-31', TRUE),
         (4, '2022-04-01', '9999-12-31', TRUE);
        """
    )
    return con


def test_sentinel_detection():
    con = build()
    findings, plan = validate(con, CONTRACT)
    by = {f.check: f.violations for f in findings}
    assert by["overlapping-windows"] == 1  # key 4: two open rows
    assert by["multiple-current"] == 1
    assert by["current-flag-drift"] == 2   # keys 2 and 3
    assert by["no-current-row"] == 1       # key 2
    assert plan is not None


def test_sentinel_repair_roundtrip():
    con = build()
    _, plan = validate(con, CONTRACT)
    con.execute(plan)
    after, _ = validate(con, CONTRACT)
    errors = {f.check: f.violations for f in after
              if f.severity == "error" and f.violations > 0}
    assert errors == {}
