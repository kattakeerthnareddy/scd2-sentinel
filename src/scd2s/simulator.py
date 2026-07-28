"""Labeled SCD2 simulator: clean history generator plus a fault injector.

The injector is what makes the sentinel's claims measurable: every corruption
is planted with a known type and count, so detection can be scored as
found/planted per class instead of hand-waved. All corruption counts in the
README come from this module's returned ground-truth dict.

Both generation and injection are set-based SQL (no per-row Python), so the
5M-row benchmark scale stays cheap.

Determinism note: DuckDB's setseed()+random() is NOT reproducible across
runs when queries execute on multiple threads (thread scheduling decides
which random draw lands on which row; observed and documented in the
README war story). All pseudo-randomness here is therefore hash-based:
hash(seed, key, ...) is a pure function of its inputs, giving identical
tables on every run regardless of thread count.
"""

from __future__ import annotations

import duckdb


def _salt(seed: float) -> int:
    return abs(int(seed * 1_000_003)) + 1


def generate_clean(
    con: duckdb.DuckDBPyConnection,
    table: str = "dim_customers",
    keys: int = 10_000,
    max_versions: int = 6,
    seed: float = 0.42,
) -> int:
    """Create a contiguous, single-current-row-per-key SCD2 table. Returns row count."""
    s = _salt(seed)
    con.execute(
        f"""
        CREATE OR REPLACE TABLE {table} AS
        WITH key_shapes AS (
            SELECT k.range AS customer_id,
                   1 + CAST(hash({s}, k.range, 'nv') % {max_versions} AS INT) AS n_versions,
                   TIMESTAMP '2022-01-01' + INTERVAL 1 DAY * CAST(
                       hash({s}, k.range, 'fs') % 365 AS INT) AS first_start
            FROM range(1, {keys} + 1) k
        ),
        versions AS (
            SELECT ks.customer_id, ks.first_start, v.range AS version_n, ks.n_versions,
                   30 + CAST(hash({s}, ks.customer_id, v.range, 'd') % 370 AS INT)
                       AS duration_days
            FROM key_shapes ks, range(1, ks.n_versions + 1) v
        ),
        placed AS (
            SELECT customer_id, version_n, n_versions,
                   first_start + INTERVAL 1 DAY * COALESCE(SUM(duration_days) OVER (
                       PARTITION BY customer_id ORDER BY version_n
                       ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING), 0) AS valid_from,
                   first_start + INTERVAL 1 DAY * SUM(duration_days) OVER (
                       PARTITION BY customer_id ORDER BY version_n) AS window_end
            FROM versions
        )
        SELECT customer_id,
               'segment-' || CAST(1 + CAST(hash({s}, customer_id, version_n, 'a') % 5
                   AS INT) AS VARCHAR) AS attr,
               valid_from,
               CASE WHEN version_n = n_versions THEN NULL ELSE window_end END AS valid_to,
               version_n = n_versions AS is_current
        FROM placed
        """
    )
    return con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


FAULT_CLASSES = [
    "overlapping-windows",
    "multiple-current",
    "reversed-window",
    "duplicate-version-start",
    "history-gap",
]


def inject_faults(
    con: duckdb.DuckDBPyConnection,
    table: str = "dim_customers",
    rate: float = 0.01,
    seed: float = 0.11,
) -> dict[str, int]:
    """Corrupt ~rate of keys per fault class (disjoint key sets).

    Returns planted counts by class. multiple-current also implies
    current-flag-drift on the same rows (the flipped row is closed but flagged).
    """
    s = _salt(seed)
    total_keys = con.execute(
        f"SELECT COUNT(DISTINCT customer_id) FROM {table}"
    ).fetchone()[0]
    n = max(1, int(total_keys * rate))
    con.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE fault_assign AS
        SELECT customer_id,
               ROW_NUMBER() OVER (ORDER BY hash({s}, customer_id), customer_id) AS rn,
               COUNT(*) OVER () AS total
        FROM (SELECT DISTINCT customer_id FROM {table})
        """
    )

    def class_keys(idx: int) -> str:
        lo, hi = idx * n, (idx + 1) * n
        return f"SELECT customer_id FROM fault_assign WHERE rn > {lo} AND rn <= {hi}"

    planted: dict[str, int] = {}

    # 0: overlapping-windows. Pull the last version's start 45 days earlier;
    # only keys with 2+ versions can overlap a predecessor.
    con.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE k_overlap AS
        SELECT t.customer_id, MAX(t.valid_from) AS target_vf
        FROM {table} t
        WHERE t.customer_id IN ({class_keys(0)})
        GROUP BY t.customer_id HAVING COUNT(*) >= 2
        """
    )
    con.execute(
        f"""
        UPDATE {table} t SET valid_from = t.valid_from - INTERVAL 45 DAY
        FROM k_overlap k
        WHERE t.customer_id = k.customer_id AND t.valid_from = k.target_vf
        """
    )
    planted["overlapping-windows"] = con.execute(
        "SELECT COUNT(*) FROM k_overlap"
    ).fetchone()[0]

    # 1: multiple-current. Flip the oldest closed row's flag on.
    con.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE k_multi AS
        SELECT t.customer_id, MIN(t.valid_from) AS target_vf
        FROM {table} t
        WHERE t.customer_id IN ({class_keys(1)}) AND NOT t.is_current
        GROUP BY t.customer_id
        """
    )
    con.execute(
        f"""
        UPDATE {table} t SET is_current = TRUE
        FROM k_multi k
        WHERE t.customer_id = k.customer_id AND t.valid_from = k.target_vf
        """
    )
    planted["multiple-current"] = con.execute(
        "SELECT COUNT(*) FROM k_multi"
    ).fetchone()[0]

    # 2: reversed-window. Swap bounds on the oldest closed row.
    con.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE k_rev AS
        SELECT t.customer_id, MIN(t.valid_from) AS target_vf
        FROM {table} t
        WHERE t.customer_id IN ({class_keys(2)}) AND t.valid_to IS NOT NULL
        GROUP BY t.customer_id
        """
    )
    con.execute(
        f"""
        UPDATE {table} t SET valid_from = t.valid_to, valid_to = t.valid_from
        FROM k_rev k
        WHERE t.customer_id = k.customer_id AND t.valid_from = k.target_vf
        """
    )
    planted["reversed-window"] = con.execute("SELECT COUNT(*) FROM k_rev").fetchone()[0]

    # 3: duplicate-version-start. Clone each key's first row.
    con.execute(
        f"""
        INSERT INTO {table}
        SELECT t.* FROM {table} t
        JOIN (
            SELECT customer_id, MIN(valid_from) AS target_vf FROM {table}
            WHERE customer_id IN ({class_keys(3)}) GROUP BY customer_id
        ) k ON t.customer_id = k.customer_id AND t.valid_from = k.target_vf
        """
    )
    planted["duplicate-version-start"] = n

    # 4: history-gap. Push the last version's start 20 days later.
    con.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE k_gap AS
        SELECT t.customer_id, MAX(t.valid_from) AS target_vf
        FROM {table} t
        WHERE t.customer_id IN ({class_keys(4)})
        GROUP BY t.customer_id HAVING COUNT(*) >= 2
        """
    )
    con.execute(
        f"""
        UPDATE {table} t SET valid_from = t.valid_from + INTERVAL 20 DAY
        FROM k_gap k
        WHERE t.customer_id = k.customer_id AND t.valid_from = k.target_vf
        """
    )
    planted["history-gap"] = con.execute("SELECT COUNT(*) FROM k_gap").fetchone()[0]

    return planted
