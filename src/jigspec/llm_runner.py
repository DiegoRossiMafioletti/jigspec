"""OpenAI-compatible LLM handler generator with surgical prompts and retry loop."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from openai import OpenAI

from jigspec.codegen import stamp_handler_hash
from jigspec.spec_schema import ModuleSpec
from jigspec.verifier import VerificationResult

_CODE_BLOCK_RE = re.compile(r"```(?:python)?\s*\n(.*?)```", re.DOTALL)


@dataclass(frozen=True)
class LLMConfig:
    """Resolved OpenAI-compatible client configuration (cloud or local Ollama)."""

    api_key: str
    base_url: str | None
    model: str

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
        return cls(api_key=effective_key, base_url=base_url, model=model)


def _extract_python_code(raw_content: str) -> str:
    match = _CODE_BLOCK_RE.search(raw_content)
    if match:
        return match.group(1).strip() + "\n"
    return raw_content.strip() + "\n"


def build_surgical_prompt(
    *,
    spec: ModuleSpec,
    schema_code: str,
    contract_code: str,
    current_handler: str | None = None,
    last_verification: VerificationResult | None = None,
) -> tuple[str, str]:
    """Construct a minimal, high-signal system + user prompt for handler synthesis."""
    system_prompt = (
        "You are implementing ONLY the business logic handler module for a jigspec contract.\n"
        "Strict rules:\n"
        "1. Output ONLY valid Python 3.12 code (no prose, no explanations).\n"
        "2. Strictly satisfy `pyright --strict` with full type annotations.\n"
        "3. Use ONLY the effect methods declared on each route's Effects Protocol.\n"
        "4. Never import SQLAlchemy, FastAPI, or perform direct I/O; use the injected `effects`.\n"
        "5. Satisfy every declared invariant for all valid inputs.\n"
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

    if current_handler:
        sections.extend(
            [
                "## Current Handler Implementation",
                f"```python\n{current_handler.strip()}\n```",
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
    current_handler = (
        handler_path.read_text(encoding="utf-8") if handler_path.is_file() else None
    )

    system_prompt, user_prompt = build_surgical_prompt(
        spec=spec,
        schema_code=schema_code,
        contract_code=contract_code,
        current_handler=current_handler,
        last_verification=last_verification,
    )

    client = OpenAI(api_key=config.api_key, base_url=config.base_url)
    response = client.chat.completions.create(
        model=config.model,
        temperature=0.0,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    )
    content = response.choices[0].message.content or ""
    python_code = _extract_python_code(content)
    stamped = stamp_handler_hash(python_code, spec_sha256)

    handler_path.parent.mkdir(parents=True, exist_ok=True)
    handler_path.write_text(stamped, encoding="utf-8")
    return handler_path
