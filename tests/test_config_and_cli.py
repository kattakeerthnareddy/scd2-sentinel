import json

import pytest
from typer.testing import CliRunner

from scd2s.cli import app
from scd2s.config import ContractError, TableContract, load_contract

runner = CliRunner()


def test_contract_from_json(tmp_path):
    p = tmp_path / "c.json"
    p.write_text(json.dumps({
        "table": "dim_x", "natural_key": "id",
        "valid_from": "eff_start", "valid_to": "eff_end",
        "is_current": None, "open_end_value": "9999-12-31",
    }))
    c = load_contract(p)
    assert c.valid_from == "eff_start" and c.is_current is None


def test_contract_rejects_unknown_and_missing_fields(tmp_path):
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"table": "t", "natural_key": "id", "typo_field": 1}))
    with pytest.raises(ContractError, match="unknown contract fields"):
        load_contract(p)
    p.write_text(json.dumps({"table": "", "natural_key": "id"}))
    with pytest.raises(ContractError, match="required"):
        load_contract(p)
    with pytest.raises(ContractError, match="not found"):
        load_contract(tmp_path / "missing.json")
    p.write_text("{not json")
    with pytest.raises(ContractError, match="not valid JSON"):
        load_contract(p)


def test_sentinel_high_date_convention():
    c = TableContract(table="t", natural_key="id", open_end_value="9999-12-31")
    from scd2s.checks.base import closed_end_expr, open_end_predicate

    assert "9999-12-31" in open_end_predicate(c, "valid_to")
    assert "CASE WHEN" in closed_end_expr(c, "valid_to")


def test_cli_simulate_validate_roundtrip(tmp_path):
    out = tmp_path / "dim.parquet"
    r = runner.invoke(app, ["simulate", "--out", str(out), "--keys", "800"])
    assert r.exit_code == 0, r.output
    contract = tmp_path / "contract.json"
    repair = tmp_path / "repair.sql"
    findings_json = tmp_path / "findings.json"
    r = runner.invoke(app, [
        "validate", "--input", str(out), "--contract", str(contract),
        "--repair-out", str(repair), "--json-out", str(findings_json),
    ])
    assert r.exit_code == 1  # corrupted table must exit 1
    assert "VIOLATIONS FOUND" in r.output
    assert repair.exists() and "BEGIN TRANSACTION" in repair.read_text()
    payload = json.loads(findings_json.read_text())
    assert any(f["violations"] > 0 for f in payload)


def test_cli_validate_clean_exits_zero(tmp_path):
    import duckdb

    from scd2s.simulator import generate_clean

    con = duckdb.connect()
    generate_clean(con, keys=300, seed=0.9)
    out = tmp_path / "clean.parquet"
    con.execute(f"COPY dim_customers TO '{out.as_posix()}' (FORMAT PARQUET)")
    contract = tmp_path / "contract.json"
    contract.write_text(json.dumps({
        "table": "dim_customers", "natural_key": "customer_id",
        "valid_from": "valid_from", "valid_to": "valid_to", "is_current": "is_current",
    }))
    r = runner.invoke(app, ["validate", "--input", str(out), "--contract", str(contract)])
    assert r.exit_code == 0, r.output
    assert "CLEAN" in r.output


def test_cli_bad_input_exits_three(tmp_path):
    contract = tmp_path / "contract.json"
    contract.write_text(json.dumps({"table": "t", "natural_key": "id"}))
    r = runner.invoke(app, [
        "validate", "--input", str(tmp_path / "missing.parquet"), "--contract", str(contract),
    ])
    assert r.exit_code == 3
