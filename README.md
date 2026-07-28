# scd2-sentinel

**Validator for SCD2 dimension tables that finds overlapping validity windows, orphaned current-flags, gaps, and key drift, then emits a reviewable repair plan as SQL. Validates 5M rows in 4.2 seconds with a tested repair-roundtrip guarantee.**

![CI](https://github.com/kattakeerthnareddy/scd2-sentinel/actions/workflows/ci.yml/badge.svg)
![coverage](https://img.shields.io/badge/coverage-96%25-brightgreen)
![license](https://img.shields.io/badge/license-MIT-blue)
![detection](https://img.shields.io/badge/recall%20floor-100%25%2C%200%20false%20positives-informational)

## What this solves

- SCD2 corruption is silent: an overlapping validity window double-counts revenue in every point-in-time join, and nobody sees it until an executive dashboard disagrees with finance. The sentinel makes seven invariants explicit and checks them in seconds.
- Finding violations is half the job; fixing them by hand is where mistakes happen. Every repairable violation gets deterministic, idempotent, dependency-ordered repair SQL, and applying the generated plan is tested to bring every error check back to zero.
- Detection claims are usually hand-waved; here they are scored against planted ground truth: 100% recall floor on every fault class, zero false positives on clean tables, reproducible from the bundled fault injector.

## Why this exists

Dimension tables managed as SCD2 carry an implicit contract: per natural key, validity windows are ordered and non-overlapping, exactly one row is current, and the current flag agrees with the open-ended window. ETL retries, backfills, late-arriving data, and merge bugs all break that contract quietly. A dimension with two current rows for one customer does not error; it just makes every join that touches it wrong.

The sentinel takes a table export (CSV/Parquet) and a small JSON contract naming the key and window columns, runs seven invariant checks as set-based window queries in embedded DuckDB, and reports violations with severity and samples. For repairable classes it generates a repair plan: SQL a human reviews and runs, never an auto-fix (ADR-0002). Exit codes are CI-friendly (0 clean, 1 errors, 2 warnings only, 3 could-not-run), so it drops into Airflow or GitHub Actions as a data-quality gate.

Everything is measured. The bundled simulator generates clean SCD2 history and plants faults with known ground truth; the benchmark scores detection against those labels and times the checks at three scales, up to 5M rows.

## Architecture

```mermaid
flowchart LR
    A["dimension export<br/>csv or parquet"] --> B["load + contract validation"]
    K["table contract json<br/>key, window columns, open-end convention"] --> B
    B --> C["7 invariant checks<br/>set-based window SQL in DuckDB"]
    C --> D["findings<br/>severity + samples + timings"]
    C --> E["repair plan builder<br/>only for failing checks"]
    D --> F["terminal report + findings.json<br/>exit code 0/1/2"]
    E --> G["repair.sql<br/>reviewed by a human, never auto-applied"]
```

The seven checks: reversed-window, overlapping-windows, history-gap, multiple-current, current-flag-drift, no-current-row, duplicate-version-start. Errors break the SCD2 contract outright; warnings (gaps, no-current-row) can be legitimate (deleted entities) and are reported without repair.

## Tech stack

| Technology | Role in this project | Why chosen here |
|---|---|---|
| Python 3.10+ | Contract handling, plan assembly, CLI | The orchestration layer; all heavy lifting stays in SQL |
| DuckDB | Executes every check | Window functions over 5M rows in seconds, embedded, zero services; the SQL is ANSI and ports to Snowflake/Postgres |
| Typer | CLI | Typed options, testable via CliRunner, honest exit codes |
| pytest + pytest-cov | 24 tests, 96% measured coverage | The repair roundtrip and idempotence guarantees live here |
| ruff + GitHub Actions | Lint and CI, coverage gate at 90% | One fast linter, matrix on 3.10 and 3.12 |

## Quickstart

Prerequisites: Python 3.10+, pip.

```bash
git clone https://github.com/kattakeerthnareddy/scd2-sentinel.git
cd scd2-sentinel
pip install -e ".[dev]"

# build a corrupted demo table with known planted faults
scd2s simulate --keys 10000 --corruption-rate 0.01

# validate it; exit code 1, repair plan written
scd2s validate --input data/generated/dim_customers.parquet \
               --contract data/generated/contract.json \
               --repair-out repair.sql --json-out findings.json

# run the tests
pytest -q
```

For a real table, export it and write a 6-line contract:

```json
{
  "table": "dim_customers",
  "natural_key": "customer_id",
  "valid_from": "valid_from",
  "valid_to": "valid_to",
  "is_current": "is_current",
  "open_end_value": null
}
```

Shops using a high-date sentinel instead of NULL set `"open_end_value": "9999-12-31"`; both conventions are tested, checks and repairs alike.

## Performance under load

Methodology: `python benchmark/run_benchmark.py` generates simulated dimensions at three scales (1% of keys corrupted per fault class), then times all seven checks. Hardware: 2 vCPU, 8 GB RAM container, Python 3.11. Raw output: `benchmark/results/benchmark_results.json`.

```mermaid
xychart-beta
    title "All seven checks, total wall clock by scale (seconds)"
    x-axis ["105k rows", "1M rows", "5M rows"]
    y-axis "seconds" 0 --> 5
    bar [0.08, 0.58, 4.23]
```

| Scale | All checks | Rows/s | Slowest check |
|---|---|---|---|
| 105k rows | 0.08 s | 1.32M | overlapping-windows (19 ms) |
| 1M rows | 0.58 s | 1.75M | duplicate-version-start (0.2 s) |
| 5M rows | 4.23 s | 1.20M | duplicate-version-start (1.7 s) |

Detection scorecard, scored against planted ground truth (faults planted on disjoint key sets; detected can exceed planted because fault classes interact, e.g. a reversed swap also manufactures a duplicate start):

| Fault class | Planted | Detected | Recall floor |
|---|---|---|---|
| overlapping-windows | 84 | 190 | 100% |
| multiple-current | 84 | 106 | 100% |
| reversed-window | 90 | 90 | 100% |
| duplicate-version-start | 100 | 191 | 100% |
| history-gap | 88 | 178 | 100% |
| clean table (false positives) | 0 | 0 | n/a |

Honest limit: the checks materialize violation rows up to a 1M-row cap per check; a table where a majority of rows violate would need streaming samples instead. The set-based check beats an equivalent Python row-loop 5.5x at 105k rows (`benchmark/results/rowloop_comparison.json`), and the loop cannot parallelize past that.

## Architecture decisions

- [ADR-0001](docs/adr/0001-set-based-checks-over-row-loops.md): set-based SQL checks over row-by-row validation, with the row-loop kept as a cross-validation oracle in the benchmark. That oracle caught a real bug (see the war story).
- [ADR-0002](docs/adr/0002-repair-plans-not-auto-fix.md): repair plans a human reviews instead of an auto-fix flag. The boring, trust-preserving choice, with the roundtrip guarantee tested end to end.

## Intentionally out of scope

- **Auto-apply mode.** The plan is SQL on purpose; a human runs it. Add `--apply` only after the plan format has survived real review cycles, and then only with a dry-run diff and row-count preconditions.
- **CDC/streaming validation.** The sentinel validates snapshots. Wire it after each batch load first; move to incremental validation when table sizes make full scans the bottleneck (at the measured 1.2M rows/s, that is beyond 100M-row dimensions on this hardware).
- **Cross-table conformance** (facts pointing at quarantined dimension rows). Needs the fact table's contract too; the finding format already carries keys, so this extends naturally.

## Security and compliance

- No credentials, no network: the tool reads local exports into an embedded database. Configuration is a JSON contract file and CLI flags.
- Finding samples can contain natural keys, which may be sensitive; samples are capped (5 rows per check in reports) and never include non-key attributes unless the check needs the window columns. JSON logs carry counts and table names, never row content.
- The repair plan mutates nothing by itself; review-before-run is the security model, and quarantine moves preserve rows rather than deleting them.

## Failure modes

| Failure | Detection | Behavior | Recovery |
|---|---|---|---|
| Input file missing/unsupported | `InputError` before any checks | Exit 3 with a JSON error log | Fix the path; .csv/.parquet accepted |
| Contract missing columns it names | Column check at load | Exit 3, names the missing columns | Fix the contract or the export |
| Malformed contract JSON | `ContractError` at parse | Exit 3 before touching data | Error message names the field |
| Contract without is_current | Checks that need the flag are vacuous | Flag checks return zero by construction; window checks still run | Add the column to the contract if the table has one |
| Table with tied valid_from values | Deterministic tie-break in every window | Stable counts and defined semantics (see war story) | None needed |
| Violations exceed the 1M sample cap | Cap in check runner | Count reported as capped | Raise SCD2S_MAX_VIOLATION_ROWS or validate partitions |

## Hardest problem solved

The benchmark cross-validates the SQL overlap check against an independent Python row-loop implementation of the same rule. On the first run they disagreed: 548 violations from SQL, 595 from the loop, on the same seeded table. Worse, re-running the whole benchmark gave 550, then 555, then 551 from the SQL check itself.

Diffing the two violation sets pointed at rows with tied `valid_from` values: a planted reversed row shared its start with the key's current row, and `LAG(... ORDER BY valid_from)` leaves the order of ties unspecified, so which row was "previous" changed between executions. I added a `(valid_from, closed_end)` tie-break to every window and defined the semantics explicitly: tied-start double-bookings are overlaps, a reversed row tied with a healthy row is not (the reversed and duplicate checks own that pathology).

The counts still flapped. The second cause was better hidden: the simulator seeded DuckDB with `setseed()`, but `random()` is not reproducible across runs when the query runs on multiple threads, because thread scheduling decides which draw lands on which row. The "same seed" was generating different tables every run. I replaced every `random()` with `hash(seed, key, ...)`, a pure function of its inputs, and the entire pipeline became bit-for-bit deterministic: the SQL check and the row-loop oracle now agree exactly (564 = 564), across runs and thread counts. Both fixes are in one commit with the diagnosis in its message; the regression tests pin tied-start semantics with repeated assertions.

## Future work

- Snowflake/Postgres adapters: the check SQL is ANSI; the work is a connection layer and identifier quoting, in `runner.load_input`.
- Streaming violation samples past the 1M cap, for pathological tables.
- A dbt package wrapper exposing each check as a dbt test, so the sentinel runs where analytics engineers already gate quality.
- Fact-to-dimension conformance checks using the same contract format.
- First metric to watch in real use: repair-plan edit rate before execution; if humans always run it untouched, that is the signal to consider a guarded `--apply`.
