"""Reproducible live-LLM benchmark harness: Freeform Baseline vs. jigspec Sandbox.

Usage:
    # Preview prompt sizes & token budgets without calling any LLM API:
    python benchmarks/run_llm_benchmark.py --dry-run

    # Run against OpenAI / OpenAI-compatible Cloud API:
    export OPENAI_API_KEY="sk-..."
    export JIGSPEC_LLM_MODEL="gpt-4o-mini"
    python benchmarks/run_llm_benchmark.py --runs 3

    # Run against local Ollama:
    export JIGSPEC_LLM_BASE_URL="http://127.0.0.1:11434/v1"
    export JIGSPEC_LLM_MODEL="qwen2.5-coder:7b"
    python benchmarks/run_llm_benchmark.py --runs 3
"""

from __future__ import annotations

import argparse
import json
import re
import tempfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from openai import OpenAI

from jigspec.codegen import generate_code, render_handler_stub, scaffold_runtime, stamp_handler_hash
from jigspec.llm_runner import LLMConfig, build_surgical_prompt
from jigspec.spec_schema import load_spec
from jigspec.verifier import VerificationResult, verify_module

BENCHMARK_SPEC_YAML = """module: coupons
version: 1
target: python-sdk
async: true

paths:
  backend: backend
  sdk: sdk/generated

entities:
  - name: Coupon
    table: coupons
    lookup_fields: [code]
    filter_fields: [organization_id]
    indexes:
      - [organization_id, code]
    fields:
      - name: id
        type: uuid
        primary_key: true
        generated: true
      - name: organization_id
        type: uuid
        index: true
      - name: code
        type: str
        min_length: 3
        max_length: 32
        index: true
      - name: discount_pct
        type: decimal
        precision: 5
        scale: 2
        gt: 0
        le: 100
      - name: duration
        type: enum
        values: [once, forever, repeating]
      - name: duration_in_months
        type: int
        required: false
        ge: 1
        le: 36
      - name: starts_at
        type: datetime
        required: false
      - name: ends_at
        type: datetime
        required: false
      - name: redemptions_count
        type: int
        ge: 0
        default: 0

routes:
  - name: list_coupons
    method: GET
    path: /coupons
    roles: [coupons:read]
    output: Coupon
    output_many: true
    paginated: true
    effects: [db.read]

  - name: create_coupon
    method: POST
    path: /coupons
    status_code: 201
    roles: [coupons:write]
    input:
      - name: code
        type: str
        min_length: 3
        max_length: 32
      - name: discount_pct
        type: decimal
        gt: 0
        le: 100
      - name: duration
        type: enum
        values: [once, forever, repeating]
      - name: duration_in_months
        type: int
        required: false
        ge: 1
        le: 36
      - name: starts_at
        type: datetime
        required: false
      - name: ends_at
        type: datetime
        required: false
    preconditions:
      - op: lt
        left: starts_at
        right: ends_at
        message: starts_at must be before ends_at
      - op: required_if
        field: duration_in_months
        when_field: duration
        when_value: repeating
        message: duration_in_months is required when duration is repeating
    output: Coupon
    effects: [db.tx, evt.publish]

  - name: delete_coupon
    method: DELETE
    path: /coupons/{id}
    roles: [coupons:write]
    path_params:
      - name: id
        type: uuid
    output: null
    effects: [db.tx]

invariants:
  - name: coupon_belongs_to_tenant
    route: create_coupon
    description: Created coupon organization_id equals actor.tenant_id
    check:
      kind: field_matches_actor
      field: organization_id
      actor_field: tenant_id
  - name: coupon_zero_redemptions
    route: create_coupon
    description: Created coupon starts with redemptions_count == 0
    check:
      kind: field_eq
      field: redemptions_count
      value: 0
  - name: coupon_discount_two_decimals
    route: create_coupon
    description: Stored discount_pct is rounded to at most 2 decimal places
    check:
      kind: field_max_decimal_places
      field: discount_pct
      places: 2
  - name: coupon_persisted
    route: create_coupon
    description: Created coupon is saved via db.tx
    check:
      kind: effect_persisted
      entity: Coupon
  - name: coupon_event_published
    route: create_coupon
    description: Creating a coupon publishes coupons.created
    check:
      kind: effect_event_published
      topic: coupons.created
"""

BASELINE_REQUIREMENTS_PROMPT = """Implement a complete async FastAPI + SQLAlchemy 2.0 + Pydantic v2
coupons module in Python 3.12 (strict Pyright typed) including:
1. SQLAlchemy 2.0 `CouponModel` (table `coupons`, composite index `(organization_id, code)`).
2. Pydantic v2 schemas: `CouponSchema`, `CouponPage`, `CreateCouponInput` with cross-field
   validators (`starts_at < ends_at` when both provided, and `duration_in_months` required when
   `duration == "repeating"`).
3. Async FastAPI router with `GET /coupons` (paginated skip/limit, role `coupons:read`),
   `POST /coupons` (`201`, role `coupons:write`, db transaction + commit/rollback,
   publishes `coupons.created`), and `DELETE /coupons/{id}` (`204`, role `coupons:write`).
4. Async typed Python HTTPX SDK client (`CouponsClient` and `AsyncCouponsClient`) with bearer token
   support and URL-encoded path parameters.
5. Business logic ensuring `organization_id == actor.tenant_id`, `redemptions_count == 0`,
   `discount_pct` quantized to 2 decimal places, duplicate code conflict detection (`409`),
   and tenant-scoped deletion (`404`).

Output valid Python 3.12 code cleanly separated with `# === FILE: <path> ===` headers.
"""

_PY_BLOCK_RE = re.compile(r"```(?:python)?\s*\n(.*?)```", re.DOTALL)
_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL)


def _approx_tokens(text: str) -> int:
    return max(1, round(len(text) / 4))


def _extract_code(raw: str) -> str:
    cleaned = _THINK_BLOCK_RE.sub("", raw).strip()
    blocks = _PY_BLOCK_RE.findall(cleaned)
    if blocks:
        return "\n\n".join(b.strip() for b in blocks) + "\n"
    return cleaned + "\n" if cleaned else ""


@dataclass
class RunMetrics:
    mode: str
    run_index: int
    model: str
    passed: bool
    attempts: int
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    elapsed_sec: float
    pyright_failures: int
    hypothesis_failures: int
    generated_lines: int


def _prepare_workspace(root: Path) -> Path:
    spec_path = root / "specs" / "coupons.spec.yaml"
    spec_path.parent.mkdir(parents=True, exist_ok=True)
    spec_path.write_text(BENCHMARK_SPEC_YAML, encoding="utf-8")
    spec, _ = load_spec(spec_path)
    generate_code(spec, spec_path)
    scaffold_runtime(spec, spec_path)
    return spec_path


def _run_jigspec_mode(
    config: LLMConfig,
    run_index: int,
    max_retries: int,
) -> RunMetrics:
    t0 = time.perf_counter()
    prompt_tokens = 0
    completion_tokens = 0
    pyright_failures = 0
    hypothesis_failures = 0
    passed = False
    attempts = 0
    generated_lines = 0

    client = OpenAI(api_key=config.api_key, base_url=config.base_url)

    with tempfile.TemporaryDirectory(prefix="jigspec-bench-jig-") as tmp:
        root = Path(tmp)
        spec_path = _prepare_workspace(root)
        spec, spec_sha256 = load_spec(spec_path)
        backend_root = root / "backend"
        generated_dir = backend_root / "generated" / spec.module
        handler_path = backend_root / "handlers" / f"{spec.module}.py"

        schema_code = (generated_dir / "schema.py").read_text(encoding="utf-8")
        contract_code = (generated_dir / "contract.py").read_text(encoding="utf-8")
        handler_stub = render_handler_stub(spec, spec_sha256)
        extra_body: dict[str, object] | None = (
            {"reasoning_effort": config.reasoning_effort}
            if config.reasoning_effort is not None
            else None
        )
        last_ver: VerificationResult | None = None

        for attempt in range(1, max_retries + 2):
            attempts = attempt
            raw_current = (
                handler_path.read_text(encoding="utf-8") if handler_path.is_file() else None
            )
            current_handler = (
                raw_current
                if raw_current
                and any(
                    line.strip() and not line.strip().startswith("#")
                    for line in raw_current.splitlines()
                )
                else None
            )
            sys_p, user_p = build_surgical_prompt(
                spec=spec,
                schema_code=schema_code,
                contract_code=contract_code,
                handler_stub=handler_stub,
                current_handler=current_handler,
                last_verification=last_ver,
            )
            resp = client.chat.completions.create(
                model=config.model,
                temperature=config.temperature,
                max_tokens=config.max_tokens,
                extra_body=extra_body,
                messages=[
                    {"role": "system", "content": sys_p},
                    {"role": "user", "content": user_p},
                ],
            )
            usage = resp.usage
            if usage is not None:
                prompt_tokens += usage.prompt_tokens
                completion_tokens += usage.completion_tokens
            else:
                prompt_tokens += _approx_tokens(sys_p + user_p)
                completion_tokens += _approx_tokens(resp.choices[0].message.content or "")

            code = _extract_code(resp.choices[0].message.content or "")
            if not code.strip():
                code = handler_stub
            generated_lines = len(code.splitlines())
            handler_path.parent.mkdir(parents=True, exist_ok=True)
            handler_path.write_text(stamp_handler_hash(code, spec_sha256), encoding="utf-8")

            ver = verify_module(module=spec.module, backend_root=backend_root, project_root=root)
            if ver.ok:
                passed = True
                break
            if ver.stage == "pyright":
                pyright_failures += 1
            else:
                hypothesis_failures += 1
            last_ver = ver

    return RunMetrics(
        mode="jigspec",
        run_index=run_index,
        model=config.model,
        passed=passed,
        attempts=attempts,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=prompt_tokens + completion_tokens,
        elapsed_sec=round(time.perf_counter() - t0, 2),
        pyright_failures=pyright_failures,
        hypothesis_failures=hypothesis_failures,
        generated_lines=generated_lines,
    )


def _run_baseline_mode(config: LLMConfig, run_index: int) -> RunMetrics:
    t0 = time.perf_counter()
    client = OpenAI(api_key=config.api_key, base_url=config.base_url)
    extra_body: dict[str, object] | None = (
        {"reasoning_effort": config.reasoning_effort}
        if config.reasoning_effort is not None
        else None
    )
    resp = client.chat.completions.create(
        model=config.model,
        temperature=config.temperature,
        max_tokens=config.max_tokens,
        extra_body=extra_body,
        messages=[
            {
                "role": "system",
                "content": "You are a senior Python engineer. Output only valid Python 3.12 code.",
            },
            {"role": "user", "content": BASELINE_REQUIREMENTS_PROMPT},
        ],
    )
    content = resp.choices[0].message.content or ""
    usage = resp.usage
    if usage is not None:
        p_tok = usage.prompt_tokens
        c_tok = usage.completion_tokens
    else:
        p_tok = _approx_tokens(BASELINE_REQUIREMENTS_PROMPT)
        c_tok = _approx_tokens(content)

    # Check if baseline finished without truncation and compiles as valid Python.
    finish_reason = resp.choices[0].finish_reason
    extracted = _extract_code(content)
    passed = finish_reason != "length" and bool(extracted.strip())
    if passed:
        try:
            compile(extracted, "<baseline>", "exec")
        except SyntaxError:
            passed = False

    return RunMetrics(
        mode="baseline",
        run_index=run_index,
        model=config.model,
        passed=passed,
        attempts=1,
        prompt_tokens=p_tok,
        completion_tokens=c_tok,
        total_tokens=p_tok + c_tok,
        elapsed_sec=round(time.perf_counter() - t0, 2),
        pyright_failures=0,
        hypothesis_failures=0,
        generated_lines=len(content.splitlines()),
    )


def run_dry_run() -> dict[str, object]:
    """Compute exact prompt budgets and generated surface without calling an LLM."""
    with tempfile.TemporaryDirectory(prefix="jigspec-bench-dry-") as tmp:
        root = Path(tmp)
        spec_path = _prepare_workspace(root)
        spec, _ = load_spec(spec_path)
        gen_dir = root / "backend" / "generated" / spec.module
        schema_code = (gen_dir / "schema.py").read_text(encoding="utf-8")
        contract_code = (gen_dir / "contract.py").read_text(encoding="utf-8")
        sys_p, user_p = build_surgical_prompt(
            spec=spec,
            schema_code=schema_code,
            contract_code=contract_code,
        )
        det_files = [
            *sorted(gen_dir.glob("*.py")),
            root / "sdk" / "generated" / f"{spec.module}_client.py",
        ]
        det_lines = sum(
            len(p.read_text(encoding="utf-8").splitlines()) for p in det_files if p.is_file()
        )
        runtime_files = sorted((root / "backend" / "runtime").glob("*.py"))
        runtime_lines = sum(len(p.read_text(encoding="utf-8").splitlines()) for p in runtime_files)

    return {
        "module": "coupons",
        "deterministic_generated_lines": det_lines,
        "runtime_scaffold_lines": runtime_lines,
        "jigspec_prompt_chars": len(sys_p) + len(user_p),
        "jigspec_prompt_approx_tokens": _approx_tokens(sys_p + user_p),
        "baseline_prompt_chars": len(BASELINE_REQUIREMENTS_PROMPT),
        "baseline_prompt_approx_tokens": _approx_tokens(BASELINE_REQUIREMENTS_PROMPT),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Live LLM benchmark: Baseline vs. jigspec.")
    parser.add_argument("--runs", type=int, default=1, help="Number of runs per mode.")
    parser.add_argument("--max-retries", type=int, default=3, help="Max jigspec repair retries.")
    parser.add_argument("--dry-run", action="store_true", help="Measure prompt budgets only.")
    parser.add_argument("--json", action="store_true", help="Print JSON output.")
    args = parser.parse_args()

    if args.dry_run:
        summary = run_dry_run()
        print(json.dumps(summary, indent=2))
        return

    config = LLMConfig.from_env()
    if config is None:
        raise SystemExit(
            "Set OPENAI_API_KEY or JIGSPEC_LLM_BASE_URL (or pass --dry-run) to run."
        )

    results: list[RunMetrics] = []
    for idx in range(1, args.runs + 1):
        results.append(_run_baseline_mode(config, idx))
        results.append(_run_jigspec_mode(config, idx, max_retries=args.max_retries))

    if args.json:
        print(json.dumps([asdict(r) for r in results], indent=2))
        return

    print(
        "| Mode | Run | Model | Pass | Attempts | Prompt Tok | Compl Tok | "
        "Total Tok | Lines | Time (s) | Pyright Errs | Hyp Errs |"
    )
    print(
        "| :--- | :---: | :--- | :---: | :---: | :---: | :---: | "
        ":---: | :---: | :---: | :---: | :---: |"
    )
    for r in results:
        print(
            f"| {r.mode} | {r.run_index} | {r.model} | {'PASS' if r.passed else 'FAIL'} | "
            f"{r.attempts} | {r.prompt_tokens} | {r.completion_tokens} | {r.total_tokens} | "
            f"{r.generated_lines} | {r.elapsed_sec:.2f} | {r.pyright_failures} | "
            f"{r.hypothesis_failures} |"
        )


if __name__ == "__main__":
    main()
