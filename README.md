<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/DiegoRossiMafioletti/jigspec/main/docs/assets/jigspec-logo-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/DiegoRossiMafioletti/jigspec/main/docs/assets/jigspec-logo.svg" />
    <img src="https://raw.githubusercontent.com/DiegoRossiMafioletti/jigspec/main/docs/assets/jigspec-logo.svg" alt="jigspec logo" width="320" />
  </picture>
</p>

**Stop paying probabilistic LLMs to regenerate deterministic infrastructure.**

<p>
  <a href="https://pypi.org/project/jigspec/"><img src="https://img.shields.io/pypi/v/jigspec.svg" alt="PyPI version" /></a>
  <a href="https://github.com/DiegoRossiMafioletti/jigspec/actions/workflows/ci.yml"><img src="https://github.com/DiegoRossiMafioletti/jigspec/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <a href="https://github.com/DiegoRossiMafioletti/jigspec/blob/main/LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="MIT License" /></a>
  <img src="https://img.shields.io/badge/python-3.12%2B-3776ab.svg" alt="Python 3.12+" />
</p>

<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/DiegoRossiMafioletti/jigspec/main/docs/assets/jigspec-overview-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/DiegoRossiMafioletti/jigspec/main/docs/assets/jigspec-overview.svg" />
    <img src="https://raw.githubusercontent.com/DiegoRossiMafioletti/jigspec/main/docs/assets/jigspec-overview.svg" alt="jigspec architecture overview: declarative spec splits deterministic codegen from a capability-scoped LLM sandbox verified by Pyright strict and Hypothesis" width="100%" />
  </picture>
</p>

`jigspec` is a **contract-driven meta-framework for AI-assisted development**. From a short declarative `.spec.yaml` contract, it deterministically generates your schemas, ORM models, HTTP/SSR routers, clients, capability-scoped effect `Protocol`s, and **Hypothesis** property tests—leaving the LLM with a tiny, strictly typed sandbox (`handlers/`) verified in a closed fail-fast loop (`Pyright --strict` -> `Hypothesis`).

- **Zero runtime overhead:** generated apps have **0 runtime imports** of `jigspec`.
- **Zero lock-in:** run `jigspec eject <module>` at any time to detach generated files into plain, editable code.
- **Works with any LLM (or offline):** OpenAI-compatible APIs, local Ollama (`JIGSPEC_LLM_BASE_URL`), or `--no-llm`.

> Read the full architectural rationale and team adoption lifecycle in [**Why `jigspec`?**](https://github.com/DiegoRossiMafioletti/jigspec/blob/main/docs/WHY_JIGSPEC.md), the AI-assisted Tech Lead guide in [**Custom Templates**](https://github.com/DiegoRossiMafioletti/jigspec/blob/main/docs/CUSTOM_TEMPLATES.md), and the reproducible metrics in [**Benchmarks**](https://github.com/DiegoRossiMafioletti/jigspec/blob/main/docs/BENCHMARKS.md).

---

## The Problem

Asking LLMs to write entire backend/frontend modules from scratch creates five recurring failure modes:

1. **Architectural drift:** agents import DB sessions inside business logic, skip `rollback()`, or leak side effects into read-only endpoints.
2. **Layer desynchronization:** ORM models, Pydantic schemas, HTTP routes, and TypeScript/Python clients drift apart over time.
3. **Token waste & context bloat:** models spend 85%+ of their output regenerating boilerplate instead of focusing on domain rules.
4. **Silent contract bugs:** single-example unit tests miss `Decimal` rounding leaks, sign inversions, forgotten events, or broken idempotency.
5. **Noisy retry loops:** multi-kilobyte stack traces burn retry tokens and confuse automated fixes.

Instead of inventing an unproven programming language from scratch (which suffers from low LLM training priors and missing ecosystems), `jigspec` brings **explicit effect contracts, property-based invariants, and machine-readable compiler diagnostics** directly onto mature stacks LLMs already know fluently.

---

## Measured Results (Reproducible)

Measured across all 4 built-in target packs via [`benchmarks/run_benchmarks.py`](https://github.com/DiegoRossiMafioletti/jigspec/blob/main/benchmarks/run_benchmarks.py):

| Metric | Measured Result |
| :--- | :--- |
| **LLM Editable Surface Reduction** | **81.5% – 93.6%** (handlers are 21–34 LOC vs. 137–306 generated LOC) |
| **Surgical Prompt Context Reduction** | **55.0% – 78.1%** fewer tokens vs. full-module context |
| **Fault-Injection Catch Rate (9 realistic LLM bugs)** | **9 / 9 (100%)** — 3 static/capability via `Pyright`, 6 behavioral via `Hypothesis` |
| **Error Feedback Compression** | **93.2% average** (`246–359 B` compact JSON vs. `3.0–7.0 KB` raw tool output) |
| **Deterministic Codegen Speed** | **51 – 79 ms** per module (0 tokens, 0 network calls) |
| **Runtime Framework Overhead** | **0 imports** of `jigspec` in generated production code |

### Live Coding-Agent A/B Benchmark (Freeform vs. `jigspec`, Same Model & Task)

Controlled parallel run building the same Coupons Service (FastAPI + SQLAlchemy 2.0 + Pydantic v2 + SQLite + typed Python HTTPX SDK) from an identical requirements spec (full breakdown in [`docs/BENCHMARKS.md`](https://github.com/DiegoRossiMafioletti/jigspec/blob/main/docs/BENCHMARKS.md#3-live-coding-agent-ab-benchmark-same-model-same-requirements)):

| Metric | Freeform Agent | `jigspec` Agent | Improvement |
| :--- | ---: | ---: | :--- |
| **Wall-Clock Time** | 370 s (6m 10s) | **146 s (2m 26s)** | **2.53x faster (-60.5%)** |
| **LLM Output Tokens (server-reported)** | 42,941 | **13,192** | **-69.3% (3.26x fewer)** |
| **Total Tokens Processed** | 1,107,480 | **700,227** | **-36.8%** |
| **Files / Lines Authored by Agent** | 13 files / 1,413 LOC | **2 files / 285 LOC** | **-84.6% files / -79.8% LOC** |
| **Business Logic I/O Leaks** | `sqlalchemy` leaked into `service.py` | **0 leaks (`Effects` Protocol)** | Strict boundary enforced |
| **Black-Box SQLite + HTTP Conformance** | 11 / 12 | **12 / 12** | **100% conformance** |

> **Local 12 GB VRAM Open-Weights Proof (Ollama):** On the async `coupons` benchmark (`benchmarks/run_llm_benchmark.py`), **`gemma4:12b`** (`Q4_K_M`, 7.04 GB) passed `Pyright --strict` + all 5 `Hypothesis` invariants on the **first attempt in 41.4 s** (**1.85x faster**, **-57.9% completion tokens** vs. freeform); a **9B Qwen3.5** model (`ornith-1.5:9b-128k`) was rescued from freeform truncation via **2 `Pyright` + 2 `Hypothesis` self-repairs** (-21% output tokens); and **`qwen2.5-coder:14b`** was blocked fail-fast across 5 strict-typing failures ([3-model matrix](https://github.com/DiegoRossiMafioletti/jigspec/blob/main/docs/BENCHMARKS.md#4-local-open-weights-llm-benchmark-12-gb-vram-consumer-gpu-via-ollama)).

Reproduce every number locally:
```bash
python benchmarks/run_benchmarks.py
```

---

## 60-Second Proof: Closed-Loop Bug Catch

Given a pure-Python shipping calculator contract ([`shipping.spec.yaml`](https://github.com/DiegoRossiMafioletti/jigspec/blob/main/examples/python-domain/specs/shipping.spec.yaml)) declaring `Decimal` rounding (`places: 2`), `total_cost >= base_fee`, and `idempotent`:

If an LLM forgets `.quantize(Decimal("0.01"))` or flips a sign in `handlers/shipping.py`, `jigspec verify` fails fast and returns a compact 356-byte JSON payload with the minimal **Hypothesis** counterexample ready for automated repair:

```json
{
  "ok": false,
  "stage": "pytest",
  "errors": [
    {
      "tool": "pytest",
      "file": "backend/generated/shipping/test_prop.py::test_calculate_shipping_invariants",
      "message": "AssertionError: Invariant 'shipping_covers_base_fee' violated",
      "counterexample": "test_calculate_shipping_invariants( base_fee=Decimal('0.02'), weight_kg=Decimal('0.05'), distance_km=Decimal('0.00'), )"
    }
  ]
}
```

And if a read-only handler (`ListOrdersEffects`) tries to call `effects.save_order(...)`, Gate 1 (`Pyright --strict`) blocks it statically without even launching `pytest`:

```json
{
  "ok": false,
  "stage": "pyright",
  "errors": [
    {
      "tool": "pyright",
      "file": ".../handlers/orders.py",
      "line": 38,
      "rule": "reportAttributeAccessIssue",
      "message": "Cannot access attribute \"save_order\" for class \"ListOrdersEffects\""
    }
  ]
}
```

---

## Architecture

```mermaid
flowchart LR
    SPEC[".spec.yaml\n(Target, Entities, Routes, Effects, Invariants)"] --> CG["codegen.py (Jinja2 + SHA-256)"]
    CG --> GEN_BE["backend/generated/<mod>/\n(schema, contract, test_prop + target files)"]
    CG --> GEN_CLIENT["Target client / UI\n(TS fetch | SSR HTML/HTMX | Python SDK | Pure Domain)"]
    GEN_BE --> LLM["llm_runner.py\n(OpenAI / Ollama)"]
    LLM --> HANDLER["backend/handlers/<mod>.py\n(LLM Sandbox)"]
    HANDLER --> VERIFY["verifier.py\n1. Pyright --strict (fail-fast)\n2. Pytest + Hypothesis"]
    VERIFY -- "Compact error JSON (~93% smaller)" --> LLM
    VERIFY -- "PASS (exit 0)" --> DONE["Verified production code"]
```

---

## Built-in Target Packs (`target:` in `.spec.yaml`)

| Target | Generated Stack | Example |
| :--- | :--- | :--- |
| `fullstack-react` | FastAPI + SQLAlchemy 2.0 + TypeScript `fetch` client (React/Vite) | [`examples/fullstack-app/`](https://github.com/DiegoRossiMafioletti/jigspec/tree/main/examples/fullstack-app) |
| `python-ssr` | FastAPI + SQLAlchemy 2.0 + Jinja2 SSR & HTMX partials (zero Node) | [`examples/python-ssr/`](https://github.com/DiegoRossiMafioletti/jigspec/tree/main/examples/python-ssr) |
| `python-domain` | Pure Python domain service + `Decimal` & math invariants (zero HTTP/ORM) | [`examples/python-domain/`](https://github.com/DiegoRossiMafioletti/jigspec/tree/main/examples/python-domain) |
| `python-sdk` | FastAPI + SQLAlchemy 2.0 + typed Python `httpx` SDK client | [`examples/python-sdk/`](https://github.com/DiegoRossiMafioletti/jigspec/tree/main/examples/python-sdk) |

Override any built-in `.j2` template per project with `--templates-dir <dir>`.

---

## Quickstart

### 1. Install `jigspec`

```bash
# From PyPI
pip install jigspec
# With FastAPI + SQLAlchemy + HTTPX runtime extras:
pip install "jigspec[all]"

# Or editable from this repository (development & examples)
uv venv --python 3.12 .venv
source .venv/bin/activate
uv pip install -e ".[all]"
```

### 2. Initialize a project or build the 4 reference examples (`--no-llm`)

```bash
# Bootstrap a new or existing repo (specs/, AGENTS.md, pyrightconfig.json)
jigspec init ./my-service --target python-domain

# Build & verify the 4 built-in reference examples
jigspec build examples/fullstack-app/specs/orders.spec.yaml --no-llm
jigspec build examples/python-ssr/specs/tasks.spec.yaml --no-llm
jigspec build examples/python-domain/specs/shipping.spec.yaml --no-llm
jigspec build examples/python-sdk/specs/shipments.spec.yaml --no-llm

# Verify only (compact JSON output for agents/CI)
jigspec verify examples/python-domain/specs/shipping.spec.yaml --json

# Check CI drift (fails if generated/ was edited manually or spec changed without rebuild)
jigspec check examples/

# Scaffold concrete SQLAlchemy 2.0 runtime adapters + FastAPI main.py (editable, outside generated/)
jigspec scaffold-runtime specs/orders.spec.yaml

# Draft a `.spec.yaml` from an existing OpenAPI 3.x document
jigspec from-openapi openapi.json --module orders --out specs/orders.spec.yaml
```

### What `.spec.yaml` & CLI Support (`v0.7.0`)
- **Tech Lead Template Kit & AI Extraction (`jigspec templates`):**
  - `jigspec templates list` and `jigspec templates copy <name_or_target> --out ./templates` export only the `.j2` files you want to override (everything else falls back to built-in templates).
  - `jigspec templates prompt <template> --reference <validated_code.py>` generates a structured AI prompt (including `codegen.py`'s full Jinja2 context + built-in reference template) to extract a `.j2` override from already-validated production code.
  - `jigspec templates test ./templates --target python-sdk --json` validates custom `.j2` templates in a closed fail-fast loop (**Jinja2 -> `ruff` -> `pyright --strict` -> `Hypothesis`**), also exposed via MCP (`jigspec_templates_prompt`, `jigspec_templates_test`). See [`docs/CUSTOM_TEMPLATES.md`](https://github.com/DiegoRossiMafioletti/jigspec/blob/main/docs/CUSTOM_TEMPLATES.md).
- **Native AI Coding-Agent Integration (Antigravity, Claude Code, Codex, Cursor):**
  - `jigspec install-agent --agent all --with-mcp` installs the portable `jigspec` `SKILL.md`, `AGENTS.md`/`CLAUDE.md`, **PreToolUse guard hooks** (`jigspec guard-hook`) that physically block edits inside `generated/`, and MCP configs (`.agents/mcp_config.json` & `.mcp.json`).
  - `jigspec mcp` runs a **zero-dependency MCP JSON-RPC 2.0 stdio server** exposing `jigspec_build`, `jigspec_verify`, `jigspec_check`, `jigspec_scaffold_runtime`, `jigspec_from_openapi`, and `jigspec_eject` directly to your coding agent — no separate `OPENAI_API_KEY` required!
- **Production Runtime Scaffold & CI Drift Guard:** `jigspec scaffold-runtime <spec>` generates editable SQLAlchemy 2.0 sync/async adapters (`runtime/db.py`, `runtime/auth.py`, `runtime/effects.py`, `main.py`) strictly typed against `<Module>Effects`; `jigspec check <path>` guards CI against manual edits in `generated/` or stale handlers; `jigspec from-openapi` imports OpenAPI 3.x specs for Strangler Fig adoption.
- **Sync & Async (`async: true`):** generate synchronous or full `async def` / `await` routers, effect `Protocol`s, fakes, `Async<Module>Client` HTTPX SDKs, and Hypothesis tests (`asyncio.run`).
- **Entities, Nested DTOs & ORM:** `uuid`, `str`, `int`, `float`, `decimal` (`precision`/`scale`), `bool`, `datetime`, `enum`, `list` (`items_type` or `items_ref`), `dict` (`value_type`), nested DTO `ref`, `required: false`, `secret: true` (persisted in ORM, excluded from public API schemas and TS/SDK clients), `persisted: false` (pure DTOs without DB tables), `foreign_key` + `ondelete` (`CASCADE | SET NULL | RESTRICT`), `index`, composite `indexes`, `unique`, typed PKs (`int`/`uuid`) in `get_`/`delete_`, 1:1 `lookup_fields` (`find_*`), and 1:N `filter_fields` (`list_*_by_*`).
- **Routes, Preconditions, Pagination & RBAC:** `GET`/`POST`/`PUT`/`PATCH`/`DELETE`/`CALL`, `output: null` (`204 No Content`), `path_params` (URL-encoded in TS & HTTPX clients), `query_params`, automatic end-to-end `skip`/`limit` for `paginated: true` (`<Entity>Page`), cross-field & conditional `preconditions` (`gt|gte|lt|lte|neq|required_if|forbidden_if`, compiled into Pydantic `@model_validator` and Hypothesis `assume`), `auth: none | optional | authenticated | admin`, OAuth-style `roles: [discounts:read, discounts:write]`, and auth/cookie options in generated clients (`RequestOptions` in TS, `bearer_token`/`headers` in Python SDK).
- **Structured Domain Errors (HTTP-agnostic):** handlers raise `NotFoundError` (`404`), `ConflictError` (`409`), `ForbiddenError` (`403`), or `ValidationDomainError` (`400`) with optional `code` and `field` metadata; generated routers roll back transactions and map HTTP responses automatically.
- **Incremental Adoption:** configure `paths.import_prefix` (e.g., `app`) to drop generated modules straight into an existing package layout.

### 3. Use directly inside Antigravity / Claude Code (recommended) or via LLM API

```bash
# Install Skill + generated/ PreToolUse guard hook + MCP config in your project
jigspec install-agent --agent all --with-mcp

# Or start the zero-dependency MCP stdio server manually
jigspec mcp
```

Or invoke `jigspec`'s built-in OpenAI-compatible runner (OpenAI Cloud or local Ollama):

```bash
# OpenAI Cloud
export OPENAI_API_KEY="sk-..."
export JIGSPEC_LLM_MODEL="gpt-4o-mini"
jigspec build examples/python-domain/specs/shipping.spec.yaml --max-retries 3

# Local Ollama (OpenAI-compatible endpoint)
export JIGSPEC_LLM_BASE_URL="http://127.0.0.1:11434/v1"
export JIGSPEC_LLM_MODEL="qwen2.5-coder:7b"
# Optional tuning for local/thinking models (e.g. Qwen3/Qwen3.5/DeepSeek-R1):
# export JIGSPEC_LLM_REASONING_EFFORT="none"   # none | minimal | low | medium | high
# export JIGSPEC_LLM_TEMPERATURE="0.2"
# export JIGSPEC_LLM_MAX_TOKENS="4096"
jigspec build examples/python-domain/specs/shipping.spec.yaml --max-retries 3
```

### 4. Override templates (with AI extraction & testing) or eject a module

```bash
# Inspect and export only the `.j2` template(s) you want to customize
jigspec templates list
jigspec templates copy backend/route_fastapi.py.j2 --out ./my-templates

# Generate an AI prompt to extract `.j2` conventions from a validated production file
jigspec templates prompt backend/route_fastapi.py.j2 --reference ./app/orders_router.py

# Validate custom templates in a closed loop (Jinja -> Ruff -> Pyright strict -> Hypothesis)
jigspec templates test ./my-templates --target python-sdk --json

# Build using your custom template overrides
jigspec build examples/python-domain/specs/shipping.spec.yaml --no-llm --templates-dir ./my-templates

# Escape hatch: detach generated files into plain editable source code
jigspec eject orders --project-dir examples/fullstack-app
```

---

## When NOT to Use `jigspec`

`jigspec` is intentionally scoped to the **80% of contract-driven modules** (APIs, SSR CRUD/workflows, pure domain calculators, typed internal SDKs). It is **not** meant for:
- Highly bespoke SQL queries with multi-level CTEs or custom DB extensions.
- Complex imperative branching encoded inside YAML (`.spec.yaml` stays strictly declarative).
- Streaming protocols or low-level stateful infrastructure.

When a module outgrows declarative contracts, run `jigspec eject <module>` and continue in plain Python/TypeScript with zero friction.

---

## Quality Gates & Benchmarks

```bash
pyright
ruff check src tests benchmarks examples/fullstack-app/backend examples/python-ssr/backend examples/python-domain/backend examples/python-sdk/backend examples/python-sdk/sdk
pytest
python benchmarks/run_benchmarks.py
python benchmarks/run_llm_benchmark.py --dry-run
npm --prefix examples/fullstack-app/frontend run build
```
