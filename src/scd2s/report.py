"""Render findings for terminals and JSON consumers."""

from __future__ import annotations

import json
from pathlib import Path

from .checks import Finding

_STATUS = {"error": "FAIL", "warning": "WARN"}


def render_text(findings: list[Finding]) -> str:
    lines = []
    clean = all(f.violations == 0 for f in findings)
    for f in findings:
        status = "OK  " if f.violations == 0 else _STATUS.get(f.severity, "FAIL")
        lines.append(
            f"[{status}] {f.check:<24} violations={f.violations:<8} ({f.elapsed_ms:.0f} ms)"
        )
        if f.violations and f.sample:
            for row in f.sample[:3]:
                lines.append(f"        sample: {row}")
    lines.append("")
    lines.append("Result: CLEAN" if clean else "Result: VIOLATIONS FOUND")
    return "\n".join(lines)


def write_json(findings: list[Finding], path: str | Path) -> None:
    payload = [
        {
            "check": f.check,
            "severity": f.severity,
            "violations": f.violations,
            "sample": [list(map(str, row)) for row in f.sample],
            "elapsed_ms": f.elapsed_ms,
        }
        for f in findings
    ]
    Path(path).write_text(json.dumps(payload, indent=2))


def exit_code(findings: list[Finding]) -> int:
    """0 clean, 1 errors, 2 warnings only. Wire straight into CI or Airflow."""
    if any(f.violations > 0 and f.severity == "error" for f in findings):
        return 1
    if any(f.violations > 0 for f in findings):
        return 2
    return 0
