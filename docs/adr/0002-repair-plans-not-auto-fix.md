# ADR-0002: Emit repair SQL for review instead of auto-fixing

## Status

Accepted

## Context

Once the sentinel finds violations, the tempting next step is a --fix flag
that mutates the dimension table in place. Dimension tables feed executive
dashboards and joins across the warehouse; a validator that rewrites them
uninvited is a bigger operational risk than the corruption it fixes.

## Options considered

1. Auto-fix on detection: fastest to a clean table, but a wrong repair is a
   silent data change with no review trail, and repair correctness depends
   on which pathology caused the violation, which the row alone cannot say.
2. Report-only: safe but pushes the hard work (writing correct repair SQL)
   back onto whoever reads the report.
3. Generate a reviewable repair plan: deterministic SQL, dependency
   ordered, idempotent, wrapped in a transaction, applied by a human.

## Decision

Option 3. The plan orders repairs by dependency: duplicates are removed
first (their rows poison window arithmetic), reversed rows are quarantined
(moved, not copied, so the serving table stops lying while the source
system is investigated), overlaps are truncated to the successor's start,
and current-flags are derived from windows last, because window repairs
change which rows are open. Idempotence is tested: applying the plan twice
changes nothing (tests/test_repair_roundtrip.py).

The guarantee that makes the plan trustworthy is tested end to end: on a
corrupted table with every fault class planted, applying the generated plan
brings every error-severity check back to zero violations.

## Consequences

- A human stays in the loop for every mutation; the plan doubles as the
  change-review artifact.
- Repairs encode policy (e.g. "latest version wins" for multiple-current);
  shops with different policies edit the plan before running, which is
  exactly the review step working as intended.
- History gaps are reported but never "repaired": the missing interval's
  attribute values do not exist to restore, and inventing them would be
  fabrication.
