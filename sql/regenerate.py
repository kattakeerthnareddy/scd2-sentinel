"""Regenerate the reference SQL in this directory from the source of truth."""
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import duckdb  # noqa: E402

from scd2s.checks import ALL_CHECKS  # noqa: E402
from scd2s.config import TableContract  # noqa: E402
from scd2s.runner import validate  # noqa: E402
from scd2s.simulator import generate_clean, inject_faults  # noqa: E402

HERE = Path(__file__).parent
c = TableContract(table="dim_customers", natural_key="customer_id")

parts = ["-- GENERATED from scd2s.checks for the default contract",
         "-- (table dim_customers, key customer_id, NULL open ends).",
         "-- Regenerate with: python sql/regenerate.py", ""]
for check in ALL_CHECKS:
    parts.append(f"-- check: {check.name} [{check.severity}] {check.description}")
    parts.append(check.sql(c).strip() + ";")
    parts.append("")
(HERE / "checks_reference.sql").write_text("\n".join(parts))

con = duckdb.connect()
generate_clean(con, keys=2000, seed=0.3)
inject_faults(con, rate=0.02, seed=0.7)
_, plan = validate(con, c)
(HERE / "repair_plan.example.sql").write_text(
    "-- GENERATED example: repair plan produced by `scd2s validate` on the\n"
    "-- bundled corrupted demo. Regenerate with: python sql/regenerate.py\n\n" + plan)
print("regenerated", HERE)
