---
name: jigspec
description: >-
  Contract-driven development workflow with jigspec. Use whenever creating,
  modifying, verifying, or debugging modules governed by `.spec.yaml` files,
  `generated/` contracts, or `handlers/` business logic.
---

# `jigspec` Agent Workflow

Use this workflow whenever a project uses `jigspec` (look for `specs/*.spec.yaml` or `AGENTS.md`).

## Core Rules

1. **Never edit `generated/`** (`backend/generated/`, `frontend/src/generated/`, `sdk/generated/`). To change models, schemas, routes, clients, or effect protocols, edit `.spec.yaml` and regenerate.
2. **Keep `.spec.yaml` strictly declarative:** define only `target`, `async`, entities/DTOs, field constraints, routes, `preconditions`, `effects`, and `invariants`. Never put imperative branching inside YAML.
3. **Implement business logic only in `handlers/<module>.py`:** obey the injected route `Effects` Protocol (`Create*Effects`, `List*Effects`, etc.) and raise HTTP-agnostic domain errors (`NotFoundError`, `ConflictError`, `ForbiddenError`, `ValidationDomainError`).
4. **No direct I/O in `handlers/`:** never import SQLAlchemy, FastAPI, `httpx`, `requests`, or touch the filesystem inside `handlers/`.

## Standard Closed-Loop Workflow

Follow these exact steps (using MCP tools `jigspec_*` if available, otherwise the `jigspec` CLI):

1. **Draft or edit the contract** in `specs/<module>.spec.yaml` (or bootstrap from an existing API with `jigspec from-openapi openapi.json --module <module> --out specs/<module>.spec.yaml`).
2. **Regenerate deterministic infrastructure:**
   ```bash
   jigspec build specs/<module>.spec.yaml --no-llm
   ```
   *(If this is a new module that needs concrete SQLAlchemy 2.0 adapters + `main.py`, run `jigspec scaffold-runtime specs/<module>.spec.yaml` once.)*
3. **Read only the generated contract** (`backend/generated/<module>/schema.py` and `contract.py`) — do not waste context reading `route.py` or `model.py` unless debugging runtime wiring.
4. **Implement `backend/handlers/<module>.py`** preserving the `# jigspec-spec-sha256: ...` header on line 1.
5. **Run fail-fast verification:**
   ```bash
   jigspec verify specs/<module>.spec.yaml --json
   ```
   - Fix `stage: "pyright"` errors first (strict typing & effect protocol compliance).
   - Then fix `stage: "pytest"` Hypothesis counterexamples (invariant violations).
6. **Confirm zero drift before finishing:**
   ```bash
   jigspec check specs/<module>.spec.yaml
   ```

## Customizing `.j2` Templates (Tech Lead / Platform Workflow)

When asked to adapt `jigspec` code generation to match an existing team's validated production code:

1. **Inspect or export** only the template(s) that need customization:
   ```bash
   jigspec templates list
   jigspec templates copy backend/route_fastapi.py.j2 --out ./templates
   ```
2. **Generate the extraction brief** from the team's validated reference code (or call MCP `jigspec_templates_prompt`):
   ```bash
   jigspec templates prompt backend/route_fastapi.py.j2 --reference ./app/golden_router.py
   ```
3. **Edit only `./templates/<name>.j2`** — preserve `# AUTO-GENERATED — DO NOT EDIT` and `# jigspec-spec-sha256: {{ spec_sha256 }}`, never hardcode domain names, and keep business logic in `handlers/`.
4. **Verify in a closed loop** (or call MCP `jigspec_templates_test`) until `"ok": true`:
   ```bash
   jigspec templates test ./templates --target python-sdk --json
   ```

## Escape Hatch

When a module genuinely outgrows declarative contracts (e.g., complex recursive CTEs, streaming protocols, custom WebSockets), suggest detaching it cleanly instead of fighting the generator:

```bash
jigspec eject <module> --project-dir .
```
