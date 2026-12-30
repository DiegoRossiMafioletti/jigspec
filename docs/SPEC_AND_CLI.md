# `.spec.yaml` & CLI Reference

This is the complete reference for the declarative `.spec.yaml` contract schema, every `jigspec` CLI command, and OpenAI-compatible / local Ollama runner configuration.

---

## 1. CLI Commands

### Project Lifecycle
```bash
# Bootstrap specs/, AGENTS.md, and strict pyrightconfig.json in a new or existing repo
jigspec init ./my-service --target python-sdk

# Draft a `.spec.yaml` from an existing OpenAPI 3.x JSON or YAML document
jigspec from-openapi openapi.json --module orders --target python-sdk --out specs/orders.spec.yaml

# Generate deterministic code in generated/ + synthesize/verify handler in a closed loop
jigspec build specs/orders.spec.yaml --max-retries 3
jigspec build specs/orders.spec.yaml --no-llm                  # create stub & verify without LLM
jigspec build specs/orders.spec.yaml --dry-run                 # preview files without writing
jigspec build specs/orders.spec.yaml --templates-dir ./tpls    # apply custom .j2 overrides

# Scaffold editable concrete SQLAlchemy 2.0 runtime adapters + FastAPI main.py (outside generated/)
jigspec scaffold-runtime specs/orders.spec.yaml

# Run fail-fast verification only (Pyright --strict -> Hypothesis)
jigspec verify specs/orders.spec.yaml --json

# CI drift guard: fails if generated/ was edited manually or handler hash is stale
jigspec check specs/
jigspec check specs/ --templates-dir ./tpls

# Escape hatch: move generated files out of generated/, strip headers, detach module permanently
jigspec eject orders --project-dir .
```

### Tech Lead Template Kit (`jigspec templates`)
```bash
jigspec templates list [--target python-sdk]
jigspec templates copy backend/route_fastapi.py.j2 --out ./company-templates
jigspec templates prompt backend/route_fastapi.py.j2 --reference ./app/golden_router.py
jigspec templates test ./company-templates --target python-sdk --json
```
See [CUSTOM_TEMPLATES.md](CUSTOM_TEMPLATES.md) for the full AI-assisted `.j2` extraction workflow.

### AI Coding Agents & MCP
```bash
jigspec install-agent --agent all --with-mcp
jigspec mcp
jigspec guard-hook --format antigravity   # or --format claude
```
See [AGENTS_AND_MCP.md](AGENTS_AND_MCP.md) for Antigravity, Claude Code, Codex, and Cursor setup.

---

## 2. `.spec.yaml` Contract Capabilities

`.spec.yaml` is intentionally **declarative only** (never Turing-complete; imperative logic always lives in `handlers/<module>.py`).

### Top-Level Fields
- `module`: `snake_case` module identifier (e.g., `orders`, `coupons`).
- `version`: integer contract version (`1`).
- `target`: `"fullstack-react" | "python-ssr" | "python-domain" | "python-sdk"`.
- `async`: `true | false` (default `false`) — switches routers, effect `Protocol`s, fakes, SQLAlchemy runtime adapters, `Async<Module>Client`, and Hypothesis tests (`asyncio.run`) to full `async`/`await`.
- `paths`:
  - `backend`: backend package root (default `backend`).
  - `frontend`: TypeScript output path for `fullstack-react` (e.g., `frontend/src/generated/api`).
  - `sdk`: Python HTTPX SDK output path for `python-sdk` (e.g., `sdk/generated`).
  - `import_prefix`: optional package prefix (e.g., `app`) for incremental adoption inside an existing Python package.

### Entities & Nested DTOs
- **Field types:** `uuid`, `str`, `int`, `float`, `decimal` (`precision`/`scale`), `bool`, `datetime`, `enum` (`values: [...]`), `list` (`items_type` or `items_ref`), `dict` (`value_type`), and nested DTO `ref`.
- **Constraints:** `required: false`, `default`, `min_length`, `max_length`, `gt`, `ge`, `lt`, `le`.
- **Security & persistence flags:**
  - `secret: true` — persisted in SQLAlchemy ORM, **excluded** from public Pydantic schemas and generated TS/SDK clients.
  - `persisted: false` — pure DTO (no database table or ORM model generated).
- **Database metadata:** `primary_key: true` (`int`/`uuid`/`str` typed dynamically in `get_*`/`delete_*`), `generated: true`, `unique: true`, `index: true`, composite `indexes: [[col_a, col_b]]`, `foreign_key: table.col` + `ondelete: CASCADE | SET NULL | RESTRICT`.
- **Repository queries:**
  - `lookup_fields: [code]` — generates 1:1 `find_<entity>_by_<code>(...) -> <Entity>Schema | None`.
  - `filter_fields: [organization_id]` — generates 1:N `list_<entities>_by_<field>(...) -> list[<Entity>Schema]`.

### Routes, Preconditions, Pagination & Auth
- **HTTP/Domain methods:** `GET`, `POST`, `PUT`, `PATCH`, `DELETE`, `CALL` (for `python-domain`).
- **Outputs:** single entity (`output: Order`), list (`output_many: true`), paginated envelope (`paginated: true` -> `<Entity>Page` with automatic end-to-end `skip`/`limit`), or `output: null` (`204 No Content`).
- **Parameters:** `path_params` (auto URL-encoded in TypeScript & HTTPX clients), `query_params`, and `input` request body fields.
- **Cross-field & conditional `preconditions`:**
  - Comparison ops: `gt`, `gte`, `lt`, `lte`, `neq` (`left` vs `right`).
  - Conditional ops: `required_if`, `forbidden_if` (`field` conditioned on `when_field == when_value`).
  - Compiled deterministically into Pydantic `@model_validator` AND Hypothesis `assume(...)`.
- **Auth & RBAC:** `auth: none | optional | authenticated | admin`, plus OAuth-style `roles: [coupons:read, coupons:write]`. Generated clients support `RequestOptions` (TS) and `bearer_token`/`headers` (Python SDK).
- **Capability-scoped `effects`:** `db.read`, `db.tx`, `evt.publish` (or `[]` for pure domain logic). Read-only routes never receive write methods on their `Effects` `Protocol`.

### Structured Domain Errors (HTTP-Agnostic)
Handlers never import FastAPI or raise `HTTPException`. Instead, they raise domain errors from `generated.<module>.contract`:
- `ValidationDomainError` -> HTTP `400`
- `ForbiddenError` -> HTTP `403`
- `NotFoundError` -> HTTP `404`
- `ConflictError` -> HTTP `409`

All support optional `code` and `field` metadata; generated routers automatically roll back transactions on any exception.

### Declarative `invariants` (Compiled into Hypothesis Property Tests)
- `field_eq`, `field_gt`, `field_gte`, `field_lt`, `field_lte`, `field_max_decimal_places`, `field_gte_input`, `field_matches_actor`, `field_non_empty`
- `effect_persisted`, `effect_event_published`, `idempotent`

---

## 3. Built-in LLM Runner Configuration (OpenAI Cloud & Local Ollama)

When you run `jigspec build` without `--no-llm` (outside an AI coding agent), `jigspec` invokes its built-in OpenAI-compatible runner (`src/jigspec/llm_runner.py`):

| Environment Variable | Default | Purpose |
| :--- | :--- | :--- |
| `OPENAI_API_KEY` | *(unset)* | API key for OpenAI or any OpenAI-compatible cloud provider. |
| `JIGSPEC_LLM_BASE_URL` | *(unset)* | Custom OpenAI-compatible base URL (e.g., `http://127.0.0.1:11434/v1` for Ollama). Also falls back to `OPENAI_BASE_URL`. |
| `JIGSPEC_LLM_MODEL` | `gpt-4o-mini` / `llama3.2` | Model name to request. |
| `JIGSPEC_LLM_TEMPERATURE` | `0.0` | Sampling temperature (e.g., `0.2` for local Ollama coders). |
| `JIGSPEC_LLM_MAX_TOKENS` | *(provider default)* | Max completion tokens (e.g., `4096`). |
| `JIGSPEC_LLM_REASONING_EFFORT` | *(unset)* | Standard reasoning control (`none \| minimal \| low \| medium \| high`) for reasoning/thinking models (OpenAI o-series, Qwen3/Qwen3.5, DeepSeek-R1, Gemma 4). |

### Cloud OpenAI Example
```bash
export OPENAI_API_KEY="sk-..."
export JIGSPEC_LLM_MODEL="gpt-4o-mini"
jigspec build examples/python-domain/specs/shipping.spec.yaml --max-retries 3
```

### Local Ollama Example (Empirically Tuned)
```bash
export JIGSPEC_LLM_BASE_URL="http://127.0.0.1:11434/v1"
export JIGSPEC_LLM_MODEL="qwen2.5-coder-14b-8k"
export JIGSPEC_LLM_TEMPERATURE="0.2"
export JIGSPEC_LLM_MAX_TOKENS="4096"
# For thinking models (Gemma 4, Qwen3/Qwen3.5, DeepSeek-R1):
# export JIGSPEC_LLM_REASONING_EFFORT="none"
jigspec build examples/python-domain/specs/shipping.spec.yaml --max-retries 3
```

> **Two empirically proven Ollama Modelfile rules for strictly typed code** (see [BENCHMARKS.md](BENCHMARKS.md#4-local-open-weights-llm-benchmark-12-gb-vram-consumer-gpu-via-ollama)):
> 1. **Set `PARAMETER num_ctx 8192` (or higher):** Ollama's default `4096` silently truncates closed-loop retry prompts (~4,300 tokens).
> 2. **Keep `PARAMETER repeat_penalty 1.0`:** Setting `repeat_penalty 1.1+` penalizes repeated strict type/symbol names (`CouponSchema`, `ConflictError`, `actor.tenant_id`) and degrades `Pyright --strict` pass rates.

---

## 4. Development & Repository Quality Gates

```bash
uv venv --python 3.12 .venv
source .venv/bin/activate
uv pip install -e ".[all]"

pyright
ruff check src tests benchmarks examples/fullstack-app/backend examples/python-ssr/backend examples/python-domain/backend examples/python-sdk/backend examples/python-sdk/sdk
pytest
jigspec check examples/
python benchmarks/run_benchmarks.py
python benchmarks/run_llm_benchmark.py --dry-run
npm --prefix examples/fullstack-app/frontend run build
```
