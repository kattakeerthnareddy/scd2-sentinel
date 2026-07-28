# ADR-0001: Set-based SQL checks over row-by-row Python validation

## Status

Accepted

## Context

Every SCD2 invariant is a statement about a row and its neighbor within a
key's version history. Two ways to evaluate that: fetch ordered rows and
walk them in Python, or express the neighbor relationship with window
functions (LAG/LEAD partitioned by key) and let the database evaluate it.

## Options considered

The row-loop is easier to write and debug, and it served this repo as the
independent oracle in benchmark cross-validation. But it serializes the
whole table through the Python interpreter: measured at 134 ms vs 24 ms for
the SQL check on a 105k-row table (5.5x, benchmark/results/
rowloop_comparison.json), and the gap widens with scale since the loop
cannot parallelize. At the 5M-row benchmark scale, all seven checks
complete in 4.2 s inside DuckDB.

## Decision

Every check compiles to one set-based SQL statement from the table
contract. The row-loop implementation is kept where it belongs: in the
benchmark, as a second opinion. That cross-check is not ceremony; it caught
a real correctness bug (see ADR-0002 context and the README war story).

## Consequences

- Checks run at warehouse scale and port to any engine with window
  functions (the SQL is ANSI: LAG, ROW_NUMBER, GROUP BY/HAVING).
- The contract abstraction must carry every naming difference between
  shops (column names, NULL vs sentinel open ends); tests cover both
  conventions.
- Debugging a wrong count means reading SQL, which is why the oracle loop
  stays in the repo.
