"""Typer CLI: `scd2s simulate` to build a corrupted demo table,
`scd2s validate` to check a real export."""

from __future__ import annotations

import json
from pathlib import Path

import duckdb
import typer

from .config import TableContract, load_contract
from .log import ctx, get_logger
from .report import exit_code, render_text, write_json
from .runner import load_input, validate
from .simulator import generate_clean, inject_faults

app = typer.Typer(add_completion=False, help="SCD2 dimension table validator")
logger = get_logger("scd2s.cli")

DEFAULT_CONTRACT = TableContract(
    table="dim_customers", natural_key="customer_id",
    valid_from="valid_from", valid_to="valid_to", is_current="is_current",
)


@app.command()
def simulate(
    out: Path = typer.Option(Path("data/generated/dim_customers.parquet")),
    keys: int = typer.Option(10_000, help="Distinct natural keys"),
    corruption_rate: float = typer.Option(0.01, help="Share of keys corrupted per fault class"),
    seed: float = typer.Option(0.42, help="setseed value in [-1, 1]"),
) -> None:
    """Generate a corrupted SCD2 table plus its ground-truth labels."""
    con = duckdb.connect()
    rows = generate_clean(con, keys=keys, seed=seed)
    planted = inject_faults(con, rate=corruption_rate)
    out.parent.mkdir(parents=True, exist_ok=True)
    con.execute(f"COPY dim_customers TO '{out.as_posix()}' (FORMAT PARQUET)")
    labels = out.with_suffix(".labels.json")
    labels.write_text(json.dumps(planted, indent=2))
    contract_path = out.parent / "contract.json"
    contract_path.write_text(json.dumps({
        "table": "dim_customers", "natural_key": "customer_id",
        "valid_from": "valid_from", "valid_to": "valid_to", "is_current": "is_current",
    }, indent=2))
    typer.echo(
        f"wrote {rows} rows to {out}\nplanted: {json.dumps(planted)}\n"
        f"labels: {labels}\ncontract: {contract_path}"
    )


@app.command(name="validate")
def validate_cmd(
    input: Path = typer.Option(..., "--input", help="Dimension export (.csv or .parquet)"),
    contract: Path = typer.Option(..., "--contract", help="Table contract JSON"),
    repair_out: Path = typer.Option(None, help="Write the repair plan SQL here"),
    json_out: Path = typer.Option(None, help="Write findings JSON here"),
) -> None:
    """Run every SCD2 invariant check; exit 1 on errors, 2 on warnings only."""
    try:
        c = load_contract(contract)
        con = duckdb.connect()
        load_input(con, input, c)
        findings, plan = validate(con, c)
    except Exception as exc:
        logger.error("validation failed to run", extra=ctx(error=str(exc)))
        raise typer.Exit(code=3) from exc
    if repair_out and plan:
        repair_out.write_text(plan)
    if json_out:
        write_json(findings, json_out)
    try:
        typer.echo(render_text(findings))
        if repair_out and plan:
            typer.echo(f"\nrepair plan written to {repair_out} (review before running)")
        elif plan:
            typer.echo("\nrepairable violations found; pass --repair-out to get the plan")
    except BrokenPipeError:
        pass
    raise typer.Exit(code=exit_code(findings))


if __name__ == "__main__":
    app()
