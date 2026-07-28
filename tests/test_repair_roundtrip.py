"""The strongest guarantee in the repo: apply the generated repair plan to a
corrupted table and every error-severity check must come back clean."""

import duckdb
from conftest import CONTRACT

from scd2s.runner import validate
from scd2s.simulator import FAULT_CLASSES, generate_clean, inject_faults


def fresh_corrupted(keys=1500, rate=0.02):
    con = duckdb.connect()
    generate_clean(con, keys=keys, seed=0.3)
    planted = inject_faults(con, rate=rate, seed=0.7)
    return con, planted


def test_detection_finds_every_planted_class():
    con, planted = fresh_corrupted()
    findings, _ = validate(con, CONTRACT)
    by_check = {f.check: f.violations for f in findings}
    for cls in FAULT_CLASSES:
        assert planted[cls] > 0, f"injector planted nothing for {cls}"
        assert by_check[cls] >= planted[cls], (
            f"{cls}: planted {planted[cls]}, detected {by_check[cls]}"
        )


def test_clean_table_has_zero_findings_at_scale():
    con = duckdb.connect()
    generate_clean(con, keys=5000, seed=0.5)
    findings, plan = validate(con, CONTRACT)
    assert all(f.violations == 0 for f in findings)
    assert plan is None


def test_repair_plan_clears_all_errors():
    con, _ = fresh_corrupted()
    findings, plan = validate(con, CONTRACT)
    assert plan is not None
    assert any(f.violations for f in findings)

    con.execute(plan)

    after, _ = validate(con, CONTRACT)
    errors_left = {f.check: f.violations for f in after
                   if f.severity == "error" and f.violations > 0}
    assert errors_left == {}, f"repair left errors: {errors_left}"
    # Quarantine received the reversed rows rather than deleting them outright.
    q = con.execute("SELECT COUNT(*) FROM dim_customers_quarantine").fetchone()[0]
    assert q > 0


def test_repair_plan_is_idempotent():
    con, _ = fresh_corrupted()
    _, plan = validate(con, CONTRACT)
    con.execute(plan)
    before = con.execute(
        "SELECT COUNT(*), SUM(CASE WHEN is_current THEN 1 ELSE 0 END) FROM dim_customers"
    ).fetchone()
    con.execute(plan)  # second application must change nothing
    after_counts = con.execute(
        "SELECT COUNT(*), SUM(CASE WHEN is_current THEN 1 ELSE 0 END) FROM dim_customers"
    ).fetchone()
    assert before == after_counts
    findings, _ = validate(con, CONTRACT)
    assert all(f.violations == 0 for f in findings if f.severity == "error")
