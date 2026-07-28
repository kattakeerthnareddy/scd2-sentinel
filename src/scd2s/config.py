"""Table-shape configuration.

SCD2 column names vary by shop (valid_from/valid_to, effective_date/end_date,
dbt's dbt_valid_from). Nothing is hardcoded: the table contract is declared
once, either on the CLI or in a small JSON file, and every check compiles
against it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


class ContractError(ValueError):
    """Raised when the table contract is incomplete or unreadable."""


@dataclass(frozen=True)
class TableContract:
    table: str
    natural_key: str
    valid_from: str = "valid_from"
    valid_to: str = "valid_to"
    is_current: str | None = "is_current"
    # Value convention for open-ended rows: NULL or a sentinel high date.
    open_end_value: str | None = None  # None means SQL NULL

    def validate(self) -> None:
        for field_name in ("table", "natural_key", "valid_from", "valid_to"):
            if not getattr(self, field_name):
                raise ContractError(f"contract field {field_name} is required")


def load_contract(path: str | Path) -> TableContract:
    p = Path(path)
    if not p.exists():
        raise ContractError(f"contract file not found: {p}")
    try:
        raw = json.loads(p.read_text())
    except json.JSONDecodeError as exc:
        raise ContractError(f"contract is not valid JSON: {exc}") from exc
    allowed = {"table", "natural_key", "valid_from", "valid_to", "is_current", "open_end_value"}
    unknown = set(raw) - allowed
    if unknown:
        raise ContractError(f"unknown contract fields: {sorted(unknown)}")
    contract = TableContract(**raw)
    contract.validate()
    return contract
