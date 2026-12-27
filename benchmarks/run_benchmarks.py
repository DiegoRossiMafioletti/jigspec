"""Reproducible benchmarks measuring jigspec leverage, fault detection, and feedback compression.

Run from the repository root:
    .venv/bin/python benchmarks/run_benchmarks.py
    .venv/bin/python benchmarks/run_benchmarks.py --json
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from rich.console import Console
from rich.table import Table

from jigspec.codegen import generate_code
from jigspec.llm_runner import build_surgical_prompt
from jigspec.spec_schema import load_spec
from jigspec.verifier import verify_module

REPO_ROOT = Path(__file__).resolve().parent.parent

EXAMPLES: list[tuple[str, str]] = [
    ("fullstack-react", "examples/fullstack-app/specs/orders.spec.yaml"),
    ("python-ssr", "examples/python-ssr/specs/tasks.spec.yaml"),
    ("python-domain", "examples/python-domain/specs/shipping.spec.yaml"),
    ("python-sdk", "examples/python-sdk/specs/shipments.spec.yaml"),
]


def _count_nonempty_lines(path: Path) -> int:
    return sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip())


def _approx_tokens(text: str) -> int:
    """Deterministic ~4 chars/token approximation (model-agnostic, zero external tokenizer)."""
    return max(1, round(len(text) / 4))


@dataclass(frozen=True)
class TargetMetrics:
    target: str
    module: str
    spec_loc: int
    generated_files: int
    generated_loc: int
    handler_loc: int
    llm_surface_reduction_pct: float
    full_module_tokens: int
    surgical_prompt_tokens: int
    prompt_context_reduction_pct: float
    codegen_ms: float
    zero_runtime_jigspec_imports: bool


@dataclass(frozen=True)
class MutationCaseResult:
    case_id: str
    description: str
    expected_stage: str
    actual_stage: str
    caught: bool
    latency_ms: float
    raw_output_bytes: int
    compact_json_bytes: int
    feedback_compression_pct: float
    sample_error: str


def measure_targets() -> list[TargetMetrics]:
    """Measure spec leverage, LLM editable surface reduction, prompt size, and codegen speed."""
    results: list[TargetMetrics] = []
    for target, spec_rel in EXAMPLES:
        spec_path = REPO_ROOT / spec_rel
        spec, _ = load_spec(spec_path)

        t0 = time.perf_counter()
        cg = generate_code(spec, spec_path)
        codegen_ms = (time.perf_counter() - t0) * 1000.0

        spec_loc = _count_nonempty_lines(spec_path)
        generated_loc = sum(_count_nonempty_lines(p) for p in cg.written_files if p.is_file())
        handler_loc = _count_nonempty_lines(cg.handler_path)
        total_code_loc = generated_loc + handler_loc
        reduction_pct = (1.0 - (handler_loc / total_code_loc)) * 100.0 if total_code_loc else 0.0

        # Measure full-module source tokens vs jigspec surgical prompt tokens
        full_texts: list[str] = [cg.handler_path.read_text(encoding="utf-8")]
        for path in cg.written_files:
            if path.is_file():
                full_texts.append(path.read_text(encoding="utf-8"))
        runtime_dir = cg.backend_root / "runtime"
        if runtime_dir.is_dir():
            for py_file in sorted(runtime_dir.glob("*.py")):
                full_texts.append(py_file.read_text(encoding="utf-8"))
        main_py = cg.backend_root / "main.py"
        if main_py.is_file():
            full_texts.append(main_py.read_text(encoding="utf-8"))
        full_tokens = _approx_tokens("\n".join(full_texts))

        schema_code = (cg.generated_dir / "schema.py").read_text(encoding="utf-8")
        contract_code = (cg.generated_dir / "contract.py").read_text(encoding="utf-8")
        sys_prompt, usr_prompt = build_surgical_prompt(
            spec=spec,
            schema_code=schema_code,
            contract_code=contract_code,
        )
        prompt_tokens = _approx_tokens(sys_prompt + "\n" + usr_prompt)
        prompt_reduction_pct = (
            (1.0 - (prompt_tokens / full_tokens)) * 100.0 if full_tokens else 0.0
        )

        # Verify zero runtime dependency on `jigspec` inside generated files or main.py
        zero_imports = True
        for path in cg.written_files:
            if path.is_file() and path.suffix == ".py":
                text = path.read_text(encoding="utf-8")
                if "import jigspec" in text or "from jigspec" in text:
                    zero_imports = False

        results.append(
            TargetMetrics(
                target=target,
                module=spec.module,
                spec_loc=spec_loc,
                generated_files=len(cg.written_files),
                generated_loc=generated_loc,
                handler_loc=handler_loc,
                llm_surface_reduction_pct=round(reduction_pct, 1),
                full_module_tokens=full_tokens,
                surgical_prompt_tokens=prompt_tokens,
                prompt_context_reduction_pct=round(prompt_reduction_pct, 1),
                codegen_ms=round(codegen_ms, 2),
                zero_runtime_jigspec_imports=zero_imports,
            )
        )
    return results


def _raw_tool_output_bytes(stage: str, module: str, backend_root: Path, project_root: Path) -> int:
    """Measure raw stdout+stderr size from pyright or pytest for fair compression comparison."""
    env = os.environ.copy()
    existing_py = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = (
        f"{backend_root}{os.pathsep}{existing_py}" if existing_py else str(backend_root)
    )
    if stage == "pyright":
        pyright_bin = Path(sys.executable).parent / "pyright"
        cmd = [
            str(pyright_bin),
            "--outputjson",
            "--pythonpath",
            sys.executable,
            "-p",
            str(REPO_ROOT / "pyrightconfig.json"),
            str(backend_root / "generated" / module),
            str(backend_root / "handlers" / f"{module}.py"),
        ]
    else:
        cmd = [
            sys.executable,
            "-m",
            "pytest",
            str(backend_root / "generated" / module / "test_prop.py"),
        ]
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        check=False,
        cwd=str(project_root),
        env=env,
    )
    return len((proc.stdout + proc.stderr).encode("utf-8"))


def _run_mutation(
    *,
    case_id: str,
    description: str,
    example_dir: Path,
    spec_rel: str,
    module: str,
    expected_stage: str,
    mutated_handler_code: str,
) -> MutationCaseResult:
    with tempfile.TemporaryDirectory() as td:
        project = Path(td) / "app"
        shutil.copytree(
            example_dir,
            project,
            ignore=shutil.ignore_patterns("node_modules", "dist", "__pycache__", "*.db"),
        )
        spec_path = project / spec_rel
        spec, _ = load_spec(spec_path)
        generate_code(spec, spec_path)

        handler_path = project / "backend" / "handlers" / f"{module}.py"
        handler_path.write_text(mutated_handler_code, encoding="utf-8")

        t0 = time.perf_counter()
        res = verify_module(module=module, backend_root=project / "backend", project_root=project)
        latency_ms = (time.perf_counter() - t0) * 1000.0

        compact_json = res.to_compact_json()
        compact_bytes = len(compact_json.encode("utf-8"))
        raw_bytes = _raw_tool_output_bytes(
            expected_stage, module, project / "backend", project
        )
        compression = (1.0 - (compact_bytes / raw_bytes)) * 100.0 if raw_bytes > 0 else 0.0

        sample = ""
        if res.errors:
            err = res.errors[0]
            sample = err.message
            if err.counterexample:
                sample = f"{err.message} | CE: {err.counterexample}"

        return MutationCaseResult(
            case_id=case_id,
            description=description,
            expected_stage=expected_stage,
            actual_stage=res.stage,
            caught=(not res.ok) and (res.stage == expected_stage),
            latency_ms=round(latency_ms, 1),
            raw_output_bytes=raw_bytes,
            compact_json_bytes=compact_bytes,
            feedback_compression_pct=round(compression, 1),
            sample_error=sample,
        )


def measure_fault_injection() -> list[MutationCaseResult]:
    """Inject 9 realistic LLM bugs across targets and measure gate catch rate & compression."""
    orders_dir = REPO_ROOT / "examples" / "fullstack-app"
    shipping_dir = REPO_ROOT / "examples" / "python-domain"

    orders_good = (orders_dir / "backend" / "handlers" / "orders.py").read_text(encoding="utf-8")
    shipping_good = (
        shipping_dir / "backend" / "handlers" / "shipping.py"
    ).read_text(encoding="utf-8")

    cases: list[tuple[str, str, Path, str, str, str, str]] = [
        (
            "M1_undeclared_effect",
            "LLM hallucinates undeclared effect method on Protocol",
            orders_dir,
            "specs/orders.spec.yaml",
            "orders",
            "pyright",
            orders_good.replace(
                "saved = effects.save_order(order)",
                "saved = effects.save_order(order)\n    effects.send_email(saved.customer_id)",
            ),
        ),
        (
            "M2_readonly_mutation",
            "Read-only route handler attempts to call db write method",
            orders_dir,
            "specs/orders.spec.yaml",
            "orders",
            "pyright",
            orders_good.replace(
                "return effects.list_orders()",
                "effects.save_order(OrderSchema(id='1', customer_id='c', total=1.0))\n"
                "    return effects.list_orders()",
            ),
        ),
        (
            "M3_wrong_return_type",
            "Handler returns raw dict instead of typed OrderSchema",
            orders_dir,
            "specs/orders.spec.yaml",
            "orders",
            "pyright",
            orders_good.replace(
                "return saved",
                'return {"id": saved.id, "total": saved.total}',
            ),
        ),
        (
            "M4_wrong_status",
            "Handler sets initial status='cancelled' instead of 'pending'",
            orders_dir,
            "specs/orders.spec.yaml",
            "orders",
            "pytest",
            orders_good.replace('status="pending"', 'status="cancelled"'),
        ),
        (
            "M5_missing_event",
            "Handler forgets to emit 'order.created' event",
            orders_dir,
            "specs/orders.spec.yaml",
            "orders",
            "pytest",
            orders_good.replace(
                'effects.publish_event(\n        "order.created",',
                'effects.publish_event(\n        "order.other",',
            ),
        ),
        (
            "M6_missing_persistence",
            "Handler constructs OrderSchema but forgets effects.save_order()",
            orders_dir,
            "specs/orders.spec.yaml",
            "orders",
            "pytest",
            orders_good.replace("saved = effects.save_order(order)", "saved = order"),
        ),
        (
            "M7_unrounded_decimal",
            "Shipping calculator omits 2-decimal quantization (scale leak)",
            shipping_dir,
            "specs/shipping.spec.yaml",
            "shipping",
            "pytest",
            shipping_good.replace(
                "total_cost = raw_total.quantize(_CENT, rounding=ROUND_HALF_UP)",
                "total_cost = raw_total",
            ),
        ),
        (
            "M8_below_base_fee",
            "Shipping calculator subtracts weight surcharge instead of adding it",
            shipping_dir,
            "specs/shipping.spec.yaml",
            "shipping",
            "pytest",
            shipping_good.replace(
                "raw_total = payload.base_fee + weight_surcharge + distance_surcharge",
                'raw_total = max(Decimal("0.01"), payload.base_fee - weight_surcharge)',
            ),
        ),
        (
            "M9_non_idempotent",
            "Shipping calculator uses random uuid4() violating idempotency invariant",
            shipping_dir,
            "specs/shipping.spec.yaml",
            "shipping",
            "pytest",
            shipping_good.replace(
                "import hashlib",
                "import hashlib\nfrom uuid import uuid4",
            ).replace(
                "quote_id = hashlib.sha256(digest_input).hexdigest()[:32]",
                "quote_id = str(uuid4())",
            ),
        ),
    ]

    return [
        _run_mutation(
            case_id=cid,
            description=desc,
            example_dir=ex_dir,
            spec_rel=srel,
            module=mod,
            expected_stage=stage,
            mutated_handler_code=code,
        )
        for cid, desc, ex_dir, srel, mod, stage, code in cases
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description="Run reproducible jigspec benchmarks.")
    parser.add_argument("--json", action="store_true", help="Emit JSON summary to stdout.")
    args = parser.parse_args()

    target_metrics = measure_targets()
    mutation_results = measure_fault_injection()

    summary = {
        "targets": [asdict(m) for m in target_metrics],
        "fault_injection": {
            "total": len(mutation_results),
            "caught": sum(1 for r in mutation_results if r.caught),
            "catch_rate_pct": round(
                (sum(1 for r in mutation_results if r.caught) / len(mutation_results)) * 100.0,
                1,
            ),
            "avg_feedback_compression_pct": round(
                sum(r.feedback_compression_pct for r in mutation_results) / len(mutation_results),
                1,
            ),
            "cases": [asdict(r) for r in mutation_results],
        },
    }

    if args.json:
        print(json.dumps(summary, indent=2))
        return

    console = Console()

    t1 = Table(title="1. Spec Leverage & LLM Surface Reduction (Across All 4 Targets)")
    t1.add_column("Target")
    t1.add_column("Spec LOC", justify="right")
    t1.add_column("Gen Files", justify="right")
    t1.add_column("Gen LOC", justify="right")
    t1.add_column("Handler LOC", justify="right")
    t1.add_column("LLM Surface ↓", justify="right")
    t1.add_column("Prompt Tokens ↓", justify="right")
    t1.add_column("Codegen (ms)", justify="right")
    for m in target_metrics:
        t1.add_row(
            m.target,
            str(m.spec_loc),
            str(m.generated_files),
            str(m.generated_loc),
            str(m.handler_loc),
            f"{m.llm_surface_reduction_pct:.1f}%",
            f"{m.prompt_context_reduction_pct:.1f}% "
            f"({m.surgical_prompt_tokens}/{m.full_module_tokens})",
            f"{m.codegen_ms:.2f}",
        )
    console.print(t1)

    t2 = Table(title="2. Fault-Injection Catch Rate & Feedback Compression (9 Realistic LLM Bugs)")
    t2.add_column("Case")
    t2.add_column("Expected Gate")
    t2.add_column("Caught")
    t2.add_column("Latency (ms)", justify="right")
    t2.add_column("Raw vs JSON (bytes)", justify="right")
    t2.add_column("Compression", justify="right")
    for r in mutation_results:
        t2.add_row(
            r.case_id,
            r.expected_stage,
            "YES" if r.caught else "NO",
            f"{r.latency_ms:.0f}",
            f"{r.raw_output_bytes} -> {r.compact_json_bytes}",
            f"{r.feedback_compression_pct:.1f}%",
        )
    console.print(t2)


if __name__ == "__main__":
    main()
