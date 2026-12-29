# Custom `.j2` Templates & AI-Assisted Extraction Guide

One of the most honest engineering questions about any contract-driven generator is:

> *"What is the learning curve for a Tech Lead to create or maintain Jinja2 (`.j2`) templates—and can that become an adoption barrier?"*

This guide gives a transparent answer and shows the **AI-assisted, closed-loop workflow** built into `jigspec` so Tech Leads do not have to hand-write Jinja2 from scratch.

---

## 1. The Honest 3-Tier Learning Curve

Not everyone on a team touches `.j2` templates. In practice, adoption splits cleanly into three tiers:

| Tier | Who | What They Touch | Real Learning Curve | Friction Risk |
| :--- | :--- | :--- | :--- | :--- |
| **Tier 1 — Daily Development (90% of the team)** | Product developers & AI coding agents | `.spec.yaml` + `handlers/<module>.py` (**never `.j2`**) | **Very low** (30–60 min) | Near zero |
| **Tier 2 — Targeted Overrides (`--templates-dir`)** | Tech Lead / Platform Engineer | Copy & tweak 1–2 small built-in templates (e.g., `runtime/auth.py.j2` 47 LOC, `backend/model_sa.py.j2` 84 LOC, `frontend/api_client.ts.j2` 133 LOC) | **Low–medium** (half a day) | Low |
| **Tier 3 — Full Custom Target Pack** | Platform team building a new stack | Dense templates like `contract.py.j2` (410 LOC), `client_httpx.py.j2` (374 LOC), `test_prop.py.j2` (253 LOC) | **High** (2–5 days if written by hand) | **Real without tooling** |

### Why Writing Complex `.j2` Templates by Hand Is Hard
1. **Whitespace & formatting sensitivity:** a single extra blank line or wrong indentation inside `{% if %}` breaks `ruff` or Python syntax.
2. **No IDE typechecking inside `.j2`:** attribute typos on `route`, `entity`, or `field` only surface after rendering and running `pyright --strict`.
3. **Combinatorial feature flags:** a single router or contract template may handle `sync`/`async`, `paginated`, `auth: optional`, and `output: null`.

### How `jigspec` Eliminates Most of That Barrier
1. **1-to-N Amortization:** One Tech Lead customizes a template **once** per cross-cutting company convention (auth headers, error envelope, ORM base class, telemetry middleware) and every developer and AI agent inherits it deterministically across 10, 50, or 200 modules.
2. **AI-Assisted Template Extraction from Validated Code:** Instead of writing Jinja2 from scratch, point `jigspec templates prompt` at **one already-validated "golden" module** from your repo. Your coding agent (Antigravity, Claude Code, Codex, Cursor) translates your real production code into a `.j2` override in minutes.
3. **Closed-Loop Template Verification (`jigspec templates test`):** Just like `jigspec verify` validates `handlers/`, `jigspec templates test ./templates --json` renders a reference spec with your custom overrides and runs **Jinja2 -> `ruff` -> `pyright --strict` -> `Hypothesis`**, returning compact JSON errors for automated self-repair.

---

## 2. Quickstart: 4-Step Tech Lead Workflow

### Step 1 — Discover Built-in Templates
```bash
jigspec templates list
jigspec templates list --target python-sdk
```

### Step 2 — Export Only the Template(s) You Want to Override
`jigspec`'s loader (`ChoiceLoader`) checks your `--templates-dir` first and automatically falls back to built-in templates for every file you did **not** copy. You only ever maintain the diff you care about:

```bash
# Override a single template (e.g., FastAPI router or auth dependency)
jigspec templates copy backend/route_fastapi.py.j2 --out ./company-templates

# Or export an entire group/target pack
jigspec templates copy runtime --out ./company-templates
jigspec templates copy python-sdk --out ./company-templates
```

### Step 3 — Generate an AI Extraction Prompt from Validated Production Code
Pass one or more real, already-working files from your repository via `--reference`:

```bash
jigspec templates prompt backend/route_fastapi.py.j2 \
  --reference ./app/api/orders_router.py \
  --notes "Always attach X-Request-ID logging and wrap domain errors in our ErrorEnvelope schema." \
  --templates-dir ./company-templates \
  --out /tmp/extract-router-prompt.md
```

Feed `/tmp/extract-router-prompt.md` directly to Antigravity, Claude Code, Codex, or Cursor (or let your agent call the **`jigspec_templates_prompt`** MCP tool directly!).

### Step 4 — Verify Custom Templates in a Closed Loop
```bash
jigspec templates test ./company-templates --target python-sdk --json
```

If anything breaks in Jinja syntax, Ruff formatting/imports, Pyright strict typing, or Hypothesis invariants, `jigspec templates test` fails fast with compact JSON:

```json
{"ok":false,"target":"python-sdk","stage":"ruff","templates_dir":".../company-templates","overrides_found":["backend/route_fastapi.py.j2"],"errors":[{"tool":"ruff","message":".../route.py:6:8: F401 `os` imported but unused"}]}
```

Once `"ok": true`, wire your custom templates into every build and CI drift check:

```bash
jigspec build specs/orders.spec.yaml --templates-dir ./company-templates
jigspec check specs/ --templates-dir ./company-templates
```

---

## 3. Ready-to-Use AI Prompt Recipes

If you are working interactively inside Antigravity, Claude Code, or Cursor (with the `jigspec` skill/MCP installed), you can paste any of the three recipes below directly into chat.

### Recipe A — Extract Company FastAPI Router Conventions (`backend/route_fastapi.py.j2`)
```text
Use `jigspec templates prompt backend/route_fastapi.py.j2 --reference <path/to/golden_router.py>`
to inspect the built-in router template, Jinja2 context helpers, and our validated reference router.
Create `./company-templates/backend/route_fastapi.py.j2` preserving our authentication dependency,
telemetry/tracing decorators, and HTTP error envelope while keeping all domain names parameterized
via `spec`, `routes`, and `entities`.
Then run `jigspec templates test ./company-templates --target python-sdk --json` and fix any
`jinja`, `ruff`, `pyright`, or `pytest` errors until it passes with `"ok": true`.
```

### Recipe B — Extract Company ORM Base & Audit Columns (`backend/model_sa.py.j2`)
```text
Use `jigspec templates prompt backend/model_sa.py.j2 --reference <path/to/golden_model.py>`
to adapt the SQLAlchemy 2.0 model template to our company's `Base` class, audit columns
(`created_at`, `updated_at`), and table naming convention—without hardcoding any entity from the
reference file.
Save to `./company-templates/backend/model_sa.py.j2` and iterate with
`jigspec templates test ./company-templates --target python-sdk --json` until `"ok": true`.
```

### Recipe C — Extract Frontend / SDK Client Conventions (`frontend/api_client.ts.j2` or `sdk/client_httpx.py.j2`)
```text
Use `jigspec templates prompt frontend/api_client.ts.j2 --reference <path/to/golden_client.ts>`
to match our frontend fetch wrapper (auth interceptor, base URL env var, and typed error class)
while keeping `ts_type`, `ts_path_expr`, and `spec_sha256` intact.
Save to `./company-templates/frontend/api_client.ts.j2` and validate with
`jigspec templates test ./company-templates --target fullstack-react --json`.
```

---

## 4. Jinja2 Context & Helper Reference (`codegen.py`)

Every `.j2` template receives the following variables and helpers automatically:

| Category | Names |
| :--- | :--- |
| **Module metadata** | `spec`, `target`, `async_mode`, `module`, `module_pascal`, `spec_sha256`, `gen_pkg`, `handlers_pkg`, `runtime_pkg` |
| **Entities & Routes** | `entities` *(topologically sorted)*, `persisted_entities`, `primary_entity`, `entities_by_name`, `routes`, `create_route`, `list_route`, `paginated_entities`, `invariants`, `invariants_by_route`, `all_effects` |
| **Import-gating flags** | `needs_datetime`, `needs_decimal`, `needs_literal`, `needs_auth`, `needs_optional_auth`, `needs_user_auth`, `needs_admin_auth`, `needs_fk`, `needs_indexes`, `needs_preconditions` |
| **Filters** | `| pascal`, `| camel`, `| snake` |
| **Type & Code Helpers** | `py_type(field, entity_name="")`, `sa_py_type(field)`, `pk_py_type(entity)`, `ts_type(field, entity_name="")`, `sa_column_type(field)`, `pydantic_field_args(field)`, `ts_path_expr(route)`, `py_path_expr(route)`, `hypothesis_strategy(field, entities_by_name)`, `op_symbol(op)`, `isort_names(names)` |

---

## 5. Golden Rules for Maintainable Templates

1. **Always keep the generated header & SHA-256 stamp** (`# AUTO-GENERATED — DO NOT EDIT` + `# jigspec-spec-sha256: {{ spec_sha256 }}`), otherwise `jigspec check` cannot detect drift.
2. **Override minimally:** copy only the 1–2 files whose conventions differ from the built-in pack; leave `contract.py.j2` and `test_prop.py.j2` untouched unless you have a strong reason.
3. **Never add one-off business exceptions to `.j2`:** if a single module needs bespoke SQL or custom streaming, run `jigspec eject <module>` instead of polluting your shared templates.
4. **Gate templates in CI:** run `jigspec templates test ./company-templates --target <target>` on every PR touching `./company-templates/`.
