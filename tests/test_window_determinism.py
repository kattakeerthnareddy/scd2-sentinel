"""Regression: rows with tied valid_from must produce deterministic results.

Found by cross-validating the SQL overlap check against an independent
row-loop implementation: with two rows sharing a valid_from, LAG ordered by
valid_from alone leaves tie order unspecified, and the violation count
changed between runs (548 vs 549 on the same 100k-row table).

Defined semantics with the (valid_from, closed_end) tie-break:
- Tied-start rows where the earlier-ending row still ends after the tied
  start (a true double-booking, e.g. exact duplicate clones) ARE overlaps.
- A reversed row tied with a healthy row is NOT an overlap; the
  reversed-window and duplicate-version-start checks own that pathology.
"""

from datetime import datetime as dt

from conftest import CONTRACT, insert

from scd2s.checks import run_check
from scd2s.checks.windows import CHECK_GAPS, CHECK_OVERLAPS


def test_duplicate_clones_flag_exactly_one_overlap(con):
    insert(con, [
        (1, "a", dt(2022, 1, 1), dt(2022, 6, 1), False),
        (1, "a", dt(2022, 1, 1), dt(2022, 6, 1), False),  # exact clone
        (1, "b", dt(2022, 6, 1), None, True),
    ])
    for _ in range(5):  # any nondeterminism shows up as a flapping count
        assert run_check(con, CHECK_OVERLAPS, CONTRACT).violations == 1


def test_reversed_row_tied_with_current_is_not_an_overlap(con):
    insert(con, [
        # reversed row: window swapped by a bad load, shares vf with current
        (1, "a", dt(2022, 7, 10), dt(2022, 1, 20), False),
        (1, "b", dt(2022, 7, 10), None, True),
    ])
    for _ in range(5):
        assert run_check(con, CHECK_OVERLAPS, CONTRACT).violations == 0


def test_gap_check_stable_under_tied_starts(con):
    insert(con, [
        (1, "a", dt(2022, 1, 1), dt(2022, 3, 1), False),
        (1, "a2", dt(2022, 1, 1), dt(2022, 3, 1), False),
        (1, "b", dt(2022, 4, 1), None, True),  # 1-month gap after the pair
    ])
    for _ in range(5):
        assert run_check(con, CHECK_GAPS, CONTRACT).violations == 1
