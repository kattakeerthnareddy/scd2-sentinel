from datetime import datetime as dt

from conftest import CONTRACT, insert

from scd2s.checks import ALL_CHECKS, run_check


def by_name(name):
    return next(c for c in ALL_CHECKS if c.name == name)


CLEAN = [
    (1, "a", dt(2022, 1, 1), dt(2022, 6, 1), False),
    (1, "b", dt(2022, 6, 1), None, True),
    (2, "a", dt(2022, 3, 1), None, True),
]


def run(con, name):
    return run_check(con, by_name(name), CONTRACT)


def test_clean_table_passes_every_check(con):
    insert(con, CLEAN)
    for check in ALL_CHECKS:
        finding = run_check(con, check, CONTRACT)
        assert finding.violations == 0, f"{check.name} false positive"


def test_reversed_window_detected(con):
    insert(con, [(1, "a", dt(2022, 6, 1), dt(2022, 1, 1), False),
                 (1, "b", dt(2022, 6, 1), None, True)])
    assert run(con, "reversed-window").violations == 1


def test_overlap_detected(con):
    insert(con, [(1, "a", dt(2022, 1, 1), dt(2022, 6, 1), False),
                 (1, "b", dt(2022, 5, 1), None, True)])
    assert run(con, "overlapping-windows").violations == 1


def test_open_ended_predecessor_overlap_detected(con):
    # Two open rows: the second starts inside the first's infinite window.
    insert(con, [(1, "a", dt(2022, 1, 1), None, False),
                 (1, "b", dt(2022, 6, 1), None, True)])
    assert run(con, "overlapping-windows").violations == 1


def test_gap_detected_as_warning(con):
    insert(con, [(1, "a", dt(2022, 1, 1), dt(2022, 3, 1), False),
                 (1, "b", dt(2022, 4, 1), None, True)])
    f = run(con, "history-gap")
    assert f.violations == 1 and f.severity == "warning"


def test_multiple_current_detected(con):
    insert(con, [(1, "a", dt(2022, 1, 1), dt(2022, 6, 1), True),
                 (1, "b", dt(2022, 6, 1), None, True)])
    assert run(con, "multiple-current").violations == 1


def test_flag_drift_both_directions(con):
    insert(con, [
        (1, "a", dt(2022, 1, 1), dt(2022, 6, 1), True),   # closed but flagged
        (2, "a", dt(2022, 1, 1), None, False),            # open but unflagged
    ])
    assert run(con, "current-flag-drift").violations == 2


def test_no_current_row_detected(con):
    insert(con, [(1, "a", dt(2022, 1, 1), dt(2022, 6, 1), False)])
    f = run(con, "no-current-row")
    assert f.violations == 1 and f.severity == "warning"


def test_duplicate_starts_detected(con):
    insert(con, [(1, "a", dt(2022, 1, 1), dt(2022, 6, 1), False),
                 (1, "a", dt(2022, 1, 1), dt(2022, 6, 1), False),
                 (1, "b", dt(2022, 6, 1), None, True)])
    assert run(con, "duplicate-version-start").violations == 1
