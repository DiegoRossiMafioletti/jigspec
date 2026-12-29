"""OpenAI-compatible LLM handler generator with surgical prompts and retry loop."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from openai import OpenAI

from jigspec.codegen import render_handler_stub, stamp_handler_hash
from jigspec.spec_schema import ModuleSpec
from jigspec.verifier import VerificationResult

_CODE_BLOCK_RE = re.compile(r"```(?:python)?\s*\n(.*?)```", re.DOTALL)
_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL)


@dataclass(frozen=True)
class LLMConfig:
    """Resolved OpenAI-compatible client configuration (cloud or local Ollama)."""

    api_key: str
    base_url: str | None
    model: str
    temperature: float = 0.0
    max_tokens: int | None = None
    reasoning_effort: str | None = None

    @classmethod
    def from_env(cls) -> LLMConfig | None:
        api_key = os.environ.get("OPENAI_API_KEY", "").strip()
        base_url = (
            os.environ.get("JIGSPEC_LLM_BASE_URL")
            or os.environ.get("OPENAI_BASE_URL")
            or ""
        ).strip() or None
        if not api_key and not base_url:
            return None
        # Local OpenAI-compatible servers (e.g. Ollama) often accept a placeholder key.
        effective_key = api_key or "ollama"
        default_model = "llama3.2" if (base_url and not api_key) else "gpt-4o-mini"
        model = os.environ.get("JIGSPEC_LLM_MODEL", default_model).strip() or default_model
        temp_raw = os.environ.get("JIGSPEC_LLM_TEMPERATURE", "0.0").strip()
        temperature = float(temp_raw) if temp_raw else 0.0
        max_tok_raw = os.environ.get("JIGSPEC_LLM_MAX_TOKENS", "").strip()
        max_tokens = int(max_tok_raw) if max_tok_raw else None
        reasoning_effort = (
            os.environ.get("JIGSPEC_LLM_REASONING_EFFORT", "").strip().lower() or None
        )
        return cls(
            api_key=effective_key,
            base_url=base_url,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            reasoning_effort=reasoning_effort,
        )


def extract_python_code(raw_content: str) -> str:
    """Extract Python code from an LLM response, stripping any `<think>` blocks."""
    cleaned = _THINK_BLOCK_RE.sub("", raw_content).strip()
    match = _CODE_BLOCK_RE.search(cleaned)
    if match:
        return match.group(1).strip() + "\n"
    return cleaned + "\n" if cleaned else ""


def build_surgical_prompt(
    *,
    spec: ModuleSpec,
    schema_code: str,
    contract_code: str,
    handler_stub: str | None = None,
    current_handler: str | None = None,
    last_verification: VerificationResult | None = None,
) -> tuple[str, str]:
    """Construct a minimal, high-signal system + user prompt for handler synthesis."""
    system_prompt = (
        "You are implementing ONLY the business logic handler module for a jigspec contract.\n"
        "Strict rules:\n"
        "1. Output ONLY valid Python 3.12 code inside a single ```python``` block (no prose).\n"
        "2. Keep the exact imports, function names, parameter names, and return types "
        "from the stub.\n"
        "3. NEVER redefine any class from `generated.*.schema` or `generated.*.contract`.\n"
        "4. Access ONLY fields explicitly declared on the input schema and call ONLY methods "
        "explicitly declared on the route's Effects Protocol (if the Protocol is `pass`, do not "
        "call any methods on `effects`).\n"
        "5. Strictly satisfy `pyright --strict` with full type annotations and no unused imports.\n"
        "6. Never import SQLAlchemy, FastAPI, or perform direct I/O; use the injected `effects`.\n"
        "7. Satisfy every declared invariant for all valid inputs.\n"
    )

    invariants_block = "\n".join(
        f"- [{inv.route}] {inv.name}: {inv.description} ({inv.check.model_dump_json()})"
        for inv in spec.invariants
    ) or "- (none)"

    sections: list[str] = [
        f"Target file: `handlers/{spec.module}.py`",
        "## Generated Schemas (`schema.py`)",
        f"```python\n{schema_code.strip()}\n```",
        "## Generated Effect Contracts (`contract.py`)",
        f"```python\n{contract_code.strip()}\n```",
        "## Required Invariants",
        invariants_block,
    ]

    if current_handler and current_handler.strip():
        sections.extend(
            [
                "## Current Handler Implementation",
                f"```python\n{current_handler.strip()}\n```",
            ]
        )
    elif handler_stub:
        sections.extend(
            [
                "## Required Handler Signatures (fill in each function body)",
                f"```python\n{handler_stub.strip()}\n```",
            ]
        )

    if last_verification and not last_verification.ok:
        sections.extend(
            [
                "## Verification Failures (Compact JSON — Fix ALL errors)",
                f"```json\n{last_verification.to_compact_json()}\n```",
            ]
        )

    return system_prompt, "\n\n".join(sections)


def generate_handler_with_llm(
    *,
    config: LLMConfig,
    spec: ModuleSpec,
    spec_sha256: str,
    generated_dir: Path,
    handler_path: Path,
    last_verification: VerificationResult | None = None,
) -> Path:
    """Invoke the configured OpenAI-compatible LLM to generate or repair a handler."""
    schema_code = (generated_dir / "schema.py").read_text(encoding="utf-8")
    contract_code = (generated_dir / "contract.py").read_text(encoding="utf-8")
    raw_current = (
        handler_path.read_text(encoding="utf-8") if handler_path.is_file() else None
    )
    # Ignore empty/header-only files so the model always sees the required stub signatures.
    current_handler = (
        raw_current
        if raw_current
        and any(
            line.strip() and not line.strip().startswith("#")
            for line in raw_current.splitlines()
        )
        else None
    )
    handler_stub = render_handler_stub(spec, spec_sha256)

    system_prompt, user_prompt = build_surgical_prompt(
        spec=spec,
        schema_code=schema_code,
        contract_code=contract_code,
        handler_stub=handler_stub,
        current_handler=current_handler,
        last_verification=last_verification,
    )

    client = OpenAI(api_key=config.api_key, base_url=config.base_url)
    extra_body: dict[str, object] | None = (
        {"reasoning_effort": config.reasoning_effort}
        if config.reasoning_effort is not None
        else None
    )
    response = client.chat.completions.create(
        model=config.model,
        temperature=config.temperature,
        max_tokens=config.max_tokens,
        extra_body=extra_body,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    )
    content = response.choices[0].message.content or ""
    python_code = extract_python_code(content)
    if not python_code.strip():
        python_code = handler_stub
    stamped = stamp_handler_hash(python_code, spec_sha256)

    handler_path.parent.mkdir(parents=True, exist_ok=True)
    handler_path.write_text(stamped, encoding="utf-8")
    return handler_path
