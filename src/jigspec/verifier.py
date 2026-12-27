"""Closed-loop verifier: Pyright (strict) fail-fast gate followed by Pytest/Hypothesis."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError


class _PyrightPos(BaseModel):
    model_config = ConfigDict(extra="ignore")
    line: int = 0


class _PyrightRange(BaseModel):
    model_config = ConfigDict(extra="ignore")
    start: _PyrightPos = Field(default_factory=_PyrightPos)


class _PyrightDiagnostic(BaseModel):
    model_config = ConfigDict(extra="ignore")
    file: str = ""
    severity: str = ""
    message: str = "Type error"
    rule: str | None = None
    range: _PyrightRange | None = None


class _PyrightReport(BaseModel):
    model_config = ConfigDict(extra="ignore")
    generalDiagnostics: list[_PyrightDiagnostic] = Field(
        default_factory=list[_PyrightDiagnostic]
    )


class VerificationError(BaseModel):
    """Compact, LLM-friendly error item from Pyright or Pytest/Hypothesis."""

    tool: Literal["pyright", "pytest"]
    file: str
    line: int | None = None
    rule: str | None = None
    message: str
    counterexample: str | None = None


class VerificationResult(BaseModel):
    """Structured outcome of the two-stage verification loop."""

    ok: bool
    stage: Literal["pyright", "pytest", "passed"]
    errors: list[VerificationError] = Field(default_factory=list[VerificationError])

    def to_compact_json(self) -> str:
        return self.model_dump_json(exclude_none=True)


def _find_pyright_executable() -> list[str]:
    """Locate pyright strictly in the active environment or PATH."""
    venv_bin = Path(sys.executable).parent / "pyright"
    if venv_bin.is_file():
        return [str(venv_bin)]
    found = shutil.which("pyright")
    if found:
        return [found]
    return [sys.executable, "-m", "pyright"]


def _run_pyright(
    targets: list[Path],
    backend_root: Path,
    project_root: Path,
) -> list[VerificationError]:
    """Execute Pyright in strict mode and parse JSON diagnostics."""
    cmd = [
        *_find_pyright_executable(),
        "--outputjson",
        "--pythonpath",
        sys.executable,
    ]

    # Locate pyrightconfig.json in project_root or its parents (up to repo root)
    config_file: Path | None = None
    for parent in (project_root, *project_root.parents):
        candidate = parent / "pyrightconfig.json"
        if candidate.is_file():
            config_file = candidate
            break
    if config_file is not None:
        cmd.extend(["-p", str(config_file)])

    cmd.extend(str(t) for t in targets)

    env = os.environ.copy()
    existing_py = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = (
        f"{backend_root}{os.pathsep}{existing_py}" if existing_py else str(backend_root)
    )

    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        check=False,
        cwd=str(project_root),
        env=env,
    )

    errors: list[VerificationError] = []
    stdout = proc.stdout.strip()
    if stdout:
        try:
            report = _PyrightReport.model_validate_json(stdout)
        except ValidationError:
            if proc.returncode != 0:
                errors.append(
                    VerificationError(
                        tool="pyright",
                        file=str(targets[0]),
                        message=stdout[:500] or proc.stderr.strip()[:500],
                    )
                )
            return errors

        for diag in report.generalDiagnostics:
            if diag.severity != "error":
                continue
            line_num = (diag.range.start.line + 1) if diag.range is not None else None
            errors.append(
                VerificationError(
                    tool="pyright",
                    file=diag.file,
                    line=line_num,
                    rule=diag.rule,
                    message=diag.message,
                )
            )
    elif proc.returncode != 0:
        errors.append(
            VerificationError(
                tool="pyright",
                file=str(targets[0]),
                message=proc.stderr.strip()[:500] or "Pyright exited with non-zero status",
            )
        )

    return errors


_COUNTEREXAMPLE_RE = re.compile(
    r"(?:Falsifying example|Failing test case):\s*(.+?\n(?:E\s+)?\))",
    re.DOTALL,
)
_FAILED_TEST_RE = re.compile(r"^FAILED\s+(\S+)(?:\s+-\s+(.+))?$", re.MULTILINE)
_ASSERTION_LINE_RE = re.compile(
    r"^E\s+([A-Za-z_][\w.]*(?:Error|Exception):.*)$",
    re.MULTILINE,
)


def _clean_counterexample(raw: str) -> str:
    cleaned_lines: list[str] = []
    for line in raw.splitlines():
        stripped = re.sub(r"^E\s+", "", line).strip()
        # Strip inline explanatory comments from Hypothesis output to keep JSON compact
        if stripped.startswith("#"):
            continue
        stripped = re.sub(r"\s+#.*$", "", stripped).strip()
        if stripped:
            cleaned_lines.append(stripped)
    return " ".join(cleaned_lines)


def _extract_pytest_errors(output: str, test_file: Path) -> list[VerificationError]:
    """Parse concise pytest + Hypothesis failure summaries and counterexamples."""
    errors: list[VerificationError] = []

    counterexamples = [
        _clean_counterexample(match.group(1))
        for match in _COUNTEREXAMPLE_RE.finditer(output)
    ]
    assertions = [match.group(1).strip() for match in _ASSERTION_LINE_RE.finditer(output)]

    failed_matches = list(_FAILED_TEST_RE.finditer(output))
    if failed_matches:
        for idx, match in enumerate(failed_matches):
            node_id = match.group(1)
            reason = (match.group(2) or "").strip()
            if (not reason or "..." in reason) and idx < len(assertions):
                reason = assertions[idx]
            elif not reason:
                reason = "Assertion failed"
            ce = counterexamples[idx] if idx < len(counterexamples) else (
                counterexamples[0] if counterexamples else None
            )
            errors.append(
                VerificationError(
                    tool="pytest",
                    file=node_id,
                    message=reason,
                    counterexample=ce,
                )
            )
        return errors

    # Fallback when pytest failed before collecting or without standard summary line
    summary_lines = [
        line.strip()
        for line in output.splitlines()
        if line.strip().startswith(("E   ", "AssertionError", "NotImplementedError", "FAILED"))
    ]
    message = " | ".join(summary_lines[:4]) if summary_lines else output.strip()[-500:]
    errors.append(
        VerificationError(
            tool="pytest",
            file=str(test_file),
            message=message or "Pytest verification failed",
            counterexample=counterexamples[0] if counterexamples else None,
        )
    )
    return errors


def _run_pytest(test_file: Path, backend_root: Path, project_root: Path) -> list[VerificationError]:
    """Execute Hypothesis property-based tests via pytest."""
    cmd = [
        sys.executable,
        "-m",
        "pytest",
        str(test_file),
        "--tb=short",
        "-r",
        "fE",
        "--no-header",
    ]
    env = os.environ.copy()
    existing_py = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = (
        f"{backend_root}{os.pathsep}{existing_py}" if existing_py else str(backend_root)
    )

    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        check=False,
        cwd=str(project_root),
        env=env,
    )
    if proc.returncode == 0:
        return []

    combined = "\n".join(part for part in (proc.stdout, proc.stderr) if part)
    return _extract_pytest_errors(combined, test_file)


def verify_module(
    *,
    module: str,
    backend_root: Path,
    project_root: Path,
) -> VerificationResult:
    """Run fail-fast verification: Pyright strict first, then Pytest/Hypothesis."""
    generated_dir = (backend_root / "generated" / module).resolve()
    handler_file = (backend_root / "handlers" / f"{module}.py").resolve()
    test_file = (generated_dir / "test_prop.py").resolve()
    sdk_file = (project_root / "sdk" / "generated" / f"{module}_client.py").resolve()

    targets = [p for p in (generated_dir, handler_file, sdk_file) if p.exists()]
    if not handler_file.is_file():
        return VerificationResult(
            ok=False,
            stage="pyright",
            errors=[
                VerificationError(
                    tool="pyright",
                    file=str(handler_file),
                    message=f"Handler file not found: {handler_file}",
                )
            ],
        )

    # Gate 1: Pyright strict (fail-fast — skip pytest if any type error exists)
    pyright_errors = _run_pyright(targets, backend_root=backend_root, project_root=project_root)
    if pyright_errors:
        return VerificationResult(ok=False, stage="pyright", errors=pyright_errors)

    # Gate 2: Pytest + Hypothesis property tests
    if not test_file.is_file():
        return VerificationResult(
            ok=False,
            stage="pytest",
            errors=[
                VerificationError(
                    tool="pytest",
                    file=str(test_file),
                    message=f"Generated property test file not found: {test_file}",
                )
            ],
        )

    pytest_errors = _run_pytest(test_file, backend_root=backend_root, project_root=project_root)
    if pytest_errors:
        return VerificationResult(ok=False, stage="pytest", errors=pytest_errors)

    return VerificationResult(ok=True, stage="passed", errors=[])
