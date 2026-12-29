# Why `jigspec`?

> **Stop paying probabilistic LLMs to regenerate deterministic infrastructure.**

This document explains the architectural thesis behind `jigspec`, the real-world engineering failures it solves, why it is built as a **contract-driven meta-framework** rather than a brand-new programming language, and where its intentional boundaries lie.

---

## 1. The Core Mismatch: Probabilistic Models vs. Deterministic Compilers

Modern AI-assisted development asks LLMs to act as full-stack typists: given a feature request, the model writes ORM models, Pydantic schemas, HTTP routers, transaction lifecycles (`try/except/rollback`), TypeScript/Python clients, and tests—one autoregressive token at a time.

That workflow has a structural flaw:

- **Compilers and code generators are 100% deterministic.** Translating a schema into a SQLAlchemy 2.0 model, a Pydantic v2 validator, a FastAPI route wrapper, or a typed client is a solved mechanical problem. A deterministic generator never hallucinates a column name, never forgets `rollback()`, and runs in milliseconds for zero tokens.
- **LLMs are probabilistic.** Their attention budget is finite. Every line of repetitive plumbing an LLM must read and emit consumes context window, increases error probability, and shifts attention away from the actual business rules.
- **Humans still need an auditable source of truth.** Reading 400 lines of AI-generated boilerplate to spot a missing `rollback()` or a subtle rounding bug in line 312 does not scale. Reviewing a 60-line declarative contract plus a 25-line pure business handler does.

`jigspec` splits every module across a hard physical boundary:

1. **Deterministic Zone (`generated/`):** 100% template-generated from `.spec.yaml` with SHA-256 change tracking. The LLM **never** edits it.
2. **LLM Sandbox (`handlers/`):** Only pure business logic lives here, restricted to a capability-scoped `Protocol` containing solely the effects declared for that route (`db.tx`, `db.read`, `evt.publish`, or none).
3. **Closed Verification Loop (`verifier.py`):** A fail-fast gate (`Pyright --strict` -> `Hypothesis` property tests) compiles declarative `invariants` into falsifying counterexamples and returns compact machine-readable JSON instead of verbose stack traces.

---

## 2. Why a Meta-Framework Instead of a Brand-New "AI-First" Language?

A recurring idea in programming language design is to invent a brand-new language specifically for AI agents—combining S-expression compactness, built-in refinement types, algebraic effect systems (`needs`/`provide`), and compiler-native property testing.

While those concepts are powerful (and directly inspire `jigspec`), building a **new language from scratch** faces three steep adoption walls today:

| Dimension | Brand-New AI-First Language | Contract Meta-Framework (`jigspec`) |
| :--- | :--- | :--- |
| **LLM Training Prior** | **Low.** Models have never seen the syntax; long instruction files (`SKILL.md`) must constantly fight statistical bias toward Python/Rust/TS. | **Maximum.** Frontier and small local models already know Python, FastAPI, Pydantic, SQLAlchemy, and TypeScript fluently. |
| **Compiler & Runtime Trust** | **Pre-alpha risk.** Formal checkers, memory safety, and drivers must be built and audited from scratch. | **Battle-tested.** Inherits CPython, FastAPI, SQLAlchemy 2.0, Pydantic v2, HTTPX, Pyright, and Hypothesis immediately. |
| **Production Ecosystem** | **Sparse.** Databases, auth, observability, and deployment pipelines require FFI wrappers or rewrites. | **Native.** Standard Python and TypeScript artifacts plug straight into existing CI, Docker, and cloud tooling. |
| **Runtime Overhead** | Low (if compiled), but coupled to an experimental toolchain. | **Zero.** `jigspec` is a build-time tool; generated apps have **0 runtime imports** of `jigspec`. |
| **Escape Hatch** | **None.** If the compiler lacks a feature or has a bug, you are blocked. | **Full (`jigspec eject`).** Detach any module into plain, editable Python/TS source code in one command. |

**The pragmatic bet:** bring the best ideas of contract-oriented languages—*single-source-of-truth specs*, *capability-scoped effects*, *property-based invariants*, and *compact machine-readable diagnostics*—directly onto mature stacks teams already run in production.

---

## 3. Real Engineering Problems `jigspec` Solves

### 1. Architectural Drift in AI-Assisted Codebases
When agents add endpoints across a growing repository, conventions gradually decay: one handler imports `Session` directly, another skips transaction rollback, a third returns raw dicts instead of schemas.
- **How `jigspec` fixes it:** Transaction management, HTTP status codes, and dependency injection live in `generated/`. Handlers only receive an explicit `Effects` `Protocol`—read-only routes literally do not expose write methods, so `Pyright --strict` rejects unauthorized writes before tests even run.

### 2. Schema / Model / Client Desynchronization
Changing a field constraint (`total > 0`, `Decimal` precision, enum values) typically requires coordinated edits across ORM models, API schemas, frontend TypeScript interfaces, Python SDK DTOs, and tests.
- **How `jigspec` fixes it:** One `.spec.yaml` generates all layers atomically (`fullstack-react`, `python-ssr`, `python-domain`, or `python-sdk`) stamped with a canonical SHA-256 hash.

### 3. Context Bloat & Token Waste
Handing an entire backend module to an LLM to implement or update a single business rule wastes thousands of input/output tokens and degrades reasoning quality—especially on smaller or local models (e.g., Ollama).
- **How `jigspec` fixes it:** `llm_runner.py` builds a surgical prompt containing **only** `schema.py`, `contract.py`, and the declared `invariants`. Across the 4 reference targets, this shrinks the LLM's editable surface by **83.5%–93.6%** and cuts prompt context by **54.5%–78.1%** (see [BENCHMARKS.md](BENCHMARKS.md)).

### 4. Silent Edge-Case & Business-Invariant Bugs
Example-based unit tests (`assert calc(100) == 125`) frequently miss floating-point/scale leaks, sign inversions, forgotten event emissions, missing persistence calls, or broken idempotency.
- **How `jigspec` fixes it:** Declarative `invariants` in `.spec.yaml` compile deterministically into **Hypothesis** property-based tests against fast in-memory `Fake*Effects`. Every build bombards the handler with generated edge cases and shrinks any failure to a minimal counterexample.

### 5. Noisy Retry Loops
Raw `pyright` JSON reports and `pytest` tracebacks routinely exceed 3–7 KB of boilerplate noise per failure, burning retry tokens and confusing automated repair loops.
- **How `jigspec` fixes it:** `verifier.py` enforces **fail-fast** execution (skipping `pytest` whenever `Pyright --strict` fails) and compresses diagnostics into compact JSON (**90.2%–96.2% smaller** than raw tool output, averaging **93.2% compression**).

### 6. Framework Lock-In
Code generators fail when teams hit the 20% of endpoints that require bespoke SQL CTEs, streaming, or custom protocols.
- **How `jigspec` fixes it:** `jigspec eject <module>` moves generated code out of `generated/`, strips `AUTO-GENERATED` headers, rewrites imports, and permanently detaches that module from the CLI.

---

## 4. Team Roles, Adoption Lifecycle & Template Ownership

A common concern with template-driven meta-frameworks is: *"Does everyone on the team now have to become a Jinja2 template maintainer?"*

**No.** In practice, `jigspec` establishes a clean separation of responsibilities across a team:

### Who Owns What & Honest Learning Curve

| Role / Tier | Daily Artifacts | Learning Curve | Frequency of Touching `.j2` Templates |
| :--- | :--- | :--- | :--- |
| **Developers & AI Coding Agents (90% of team)** | `.spec.yaml` + `handlers/<module>.py` | **Very low** (30–60 min) | **Never** (consume built-in or company template packs) |
| **Tech Lead — Targeted Overrides (`--templates-dir`)** | Copy & tweak 1–2 small templates (`auth.py.j2`, `model_sa.py.j2`, `route_fastapi.py.j2`) | **Low–medium** (half a day) | **Rarely** (only when encoding a cross-cutting standard) |
| **Platform Team — Full Custom Target Pack** | Author dense templates (`contract.py.j2`, `test_prop.py.j2`, SDK clients) | **High** if written by hand; **hours** with AI extraction + `jigspec templates test` | **Once per stack** |

Today, Tech Leads already enforce architectural standards—just manually and repetitively: writing long style guides, maintaining huge `AGENTS.md` files, and repeating the same review comments across dozens of pull requests (*"missing rollback"*, *"don't import DB sessions in services"*, *"quantize monetary decimals"*, *"standardize security headers"*).

With `--templates-dir`, a Tech Lead encodes those standards **once as executable templates**. Every human developer and AI agent automatically inherits them on the next `jigspec build`.

### Mitigating the `.j2` Authoring Barrier with AI Extraction & Closed-Loop Tests

Writing Jinja2 templates that emit `ruff`-clean, `pyright --strict`-clean code by hand can be tedious. `jigspec` removes that friction with three built-in primitives (see [CUSTOM_TEMPLATES.md](CUSTOM_TEMPLATES.md)):

1. **Minimal overrides (`jigspec templates copy`):** export only the single `.j2` file you want to change; all other files fall back automatically to the built-in pack.
2. **AI-assisted extraction from validated code (`jigspec templates prompt <tpl> --reference <real_file>`):** feed one already-validated "golden" module from your repo to your coding agent along with `jigspec`'s exact Jinja2 context reference so the agent drafts the `.j2` override in minutes instead of days.
3. **Closed-loop template testing (`jigspec templates test ./company-templates --json`):** validates your custom `.j2` overrides automatically through **Jinja2 -> `ruff` -> `pyright --strict` -> `Hypothesis`**, returning compact JSON errors for instant human or AI repair.

### Adoption Lifecycle: Greenfield vs. Existing Systems

- **Greenfield projects (new services or apps):**
  Start immediately with one of the four built-in target packs (`fullstack-react`, `python-ssr`, `python-domain`, `python-sdk`) without writing a single `.j2` file. Customize templates only when a genuine cross-cutting requirement appears (for example, mandatory tenant scoping, audit trails, or an outbox table).
- **Existing / legacy systems (incremental Strangler Fig adoption):**
  **Do not rewrite working legacy code.** Instead:
  1. Pick **one existing "golden" module** that already reflects your team's real conventions (auth, logging, ORM setup, error envelopes).
  2. Extract its repeatable structure once into a local `--templates-dir ./company-templates` pack (an LLM can even draft those 3–4 `.j2` files from your reference module).
  3. Build **only new modules or endpoints** with `jigspec`, leaving legacy modules untouched.

### When to Update a Template vs. When to Eject

- **Cross-cutting change affecting many modules** (e.g., adding a trace header, changing transaction middleware, updating a framework version) -> update the `.j2` template once and run `jigspec build`.
- **One-off exception needed by a single module** (e.g., bespoke multi-CTE SQL, custom streaming protocol) -> **never** add conditional hacks to `.spec.yaml` or `.j2`. Run `jigspec eject <module>` and maintain that module in plain Python/TypeScript.

---

## 5. Design Boundaries & Intentional Non-Goals

Most code generators die by trying to do too much. `jigspec` enforces four strict non-goals:

1. **No Turing-complete YAML.** `.spec.yaml` defines *only* targets, entities, constraints, routes/operations, effects, and declarative invariants. Imperative branching (`if`/`for`/loops) will **never** be added to the spec; business logic always lives in real Python inside `handlers/`.
2. **No runtime framework magic.** After `jigspec build`, your application runs standard FastAPI, SQLAlchemy, Pydantic, HTTPX, or plain Python. `jigspec` is never imported at runtime.
3. **80/20 honesty.** `jigspec` targets the 80% of services with clear contracts (CRUD/B2B APIs, SSR views, pure domain calculators, typed internal SDKs). For the remaining 20% of highly bespoke infrastructure, write plain code or run `jigspec eject`.
4. **No opaque lock-in templates.** Built-in Jinja2 packs can be inspected directly under `src/jigspec/templates/` or overridden per project via `--templates-dir`.
