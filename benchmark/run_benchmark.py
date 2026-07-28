"""Validation throughput benchmark plus the detection scorecard.

Two questions, answered with executed code:

1. Throughput: how fast do all seven checks run at 100k / 1M / 5M rows?
   (Batch validator, so rows/second and per-check wall clock are the honest
   metrics, not HTTP percentiles.)
2. Detection quality: faults are planted on disjoint key sets (one set per
   class) in a fresh table with known ground truth. The matching check must
   find at least every planted fault (recall floor; detected can exceed
   planted because fault classes interact, e.g. a reversed swap collides
   with its successor's valid_from and also creates a duplicate). A clean
   table must produce zero findings (precision).

Run: python benchmark/run_benchmark.py
Raw output: benchmark/results/benchmark_results.json
"""

from __future__ import annotations

import json
import platform
import sys
import time
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from scd2s.config import TableContract  # noqa: E402
from scd2s.runner import validate  # noqa: E402
from scd2s.simulator import generate_clean, inject_faults  # noqa: E402

RESULTS_DIR = Path(__file__).parent / "results"

CONTRACT = TableContract(
    table="dim_customers", natural_key="customer_id",
    valid_from="valid_from", valid_to="valid_to", is_current="is_current",
)

# keys chosen so generated rows land near the target scales (avg 3.5 versions/key)
SCALES = [(30_000, "100k"), (290_000, "1M"), (1_450_000, "5M")]


def throughput() -> list[dict]:
    out = []
    for keys, label in SCALES:
        con = duckdb.connect()
        rows = generate_clean(con, keys=keys, seed=0.42)
        inject_faults(con, rate=0.01, seed=0.11)
        t0 = time.perf_counter()
        findings, _ = validate(con, CONTRACT)
        total_s = time.perf_counter() - t0
        out.append({
            "label": label,
            "rows": rows,
            "total_s": round(total_s, 3),
            "rows_per_s": round(rows / total_s, 0),
            "per_check_ms": {f.check: f.elapsed_ms for f in findings},
        })
        print(f"{label}: {rows} rows in {total_s:.2f}s", file=sys.stderr)
    return out


def scorecard() -> list[dict]:
    """Score detection against planted ground truth (disjoint key sets per class)."""
    from scd2s.simulator import FAULT_CLASSES

    con = duckdb.connect()
    generate_clean(con, keys=20_000, seed=0.42)
    planted_all = inject_faults(con, rate=0.005, seed=0.11)
    findings, _ = validate(con, CONTRACT)
    by = {f.check: f.violations for f in findings}
    results = []
    for cls in FAULT_CLASSES:
        results.append({
            "class": cls,
            "planted": planted_all[cls],
            "detected": by[cls],
            "recall_floor": round(min(1.0, by[cls] / planted_all[cls]), 3)
            if planted_all[cls] else None,
        })
    # precision: clean table must be silent
    con = duckdb.connect()
    generate_clean(con, keys=20_000, seed=0.9)
    findings, _ = validate(con, CONTRACT)
    results.append({
        "class": "clean-table-false-positives",
        "planted": 0,
        "detected": sum(f.violations for f in findings),
        "recall_floor": None,
    })
    return results


def main() -> None:
    RESULTS_DIR.mkdir(exist_ok=True)
    report = {
        "host": {
            "python": platform.python_version(),
            "machine": platform.machine(),
            "cpus": __import__("os").cpu_count(),
        },
        "throughput": throughput(),
        "detection_scorecard": scorecard(),
    }
    (RESULTS_DIR / "benchmark_results.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
