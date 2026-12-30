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

`jigspec` is a **contract-driven meta-framework for AI-assisted development**. From a short declarative `.spec.yaml`, it deterministically generates your ORM models, Pydantic schemas, HTTP/SSR routers, typed clients, capability-scoped effect `Protocol`s, and **Hypothesis** property tests—leaving the LLM with a tiny, strictly typed sandbox (`handlers/`) verified in a fail-fast closed loop.

- **Hard architectural boundary:** LLMs never edit `generated/` and never import SQLAlchemy/FastAPI inside `handlers/` (enforced statically by `Pyright --strict` + `PreToolUse` agent guard hooks).
- **Zero runtime overhead:** generated apps have **0 runtime imports** of `jigspec`.
- **Zero lock-in:** run `jigspec eject <module>` at any time to detach generated files into plain, editable code.
- **Works everywhere:** natively inside Antigravity, Claude Code, Codex, and Cursor (`jigspec mcp` + `SKILL.md`), or via OpenAI / local Ollama APIs.

---

## Measured Impact

Controlled parallel A/B benchmark building the exact same Coupons Service (FastAPI + SQLAlchemy 2.0 + Pydantic v2 + SQLite + typed HTTPX SDK) on the same frontier coding model:

<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/DiegoRossiMafioletti/jigspec/main/docs/assets/bench-agent-ab-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/DiegoRossiMafioletti/jigspec/main/docs/assets/bench-agent-ab.svg" />
    <img src="https://raw.githubusercontent.com/DiegoRossiMafioletti/jigspec/main/docs/assets/bench-agent-ab.svg" alt="Live Coding-Agent A/B Benchmark: Freeform Baseline vs jigspec" width="100%" />
  </picture>
</p>

Also validated across all 4 built-in stacks (**81.5%–93.6%** smaller LLM write surface, **9/9** fault-injection bugs caught, **93.2%** smaller error diagnostics) and **3 local open-weights model families on a 12 GB VRAM GPU** (`gemma4:12b`, `qwen2.5-coder:14b`, `ornith-1.5:9b`) -> [**See all benchmark charts & raw data**](https://github.com/DiegoRossiMafioletti/jigspec/blob/main/docs/BENCHMARKS.md).

---

## 60-Second Quickstart

```bash
# 1. Install (with FastAPI + SQLAlchemy + HTTPX extras)
pip install "jigspec[all]"

# 2. Initialize a project (or bootstrap from an existing OpenAPI spec via `jigspec from-openapi`)
jigspec init ./my-service --target python-sdk
cd my-service

# 3. Install Skill + generated/ PreToolUse guard hook + MCP server for Antigravity / Claude Code
jigspec install-agent --agent all --with-mcp

# 4. Generate deterministic infrastructure + typed handler stub, then verify
jigspec build specs/example.spec.yaml --no-llm
jigspec scaffold-runtime specs/example.spec.yaml
jigspec verify specs/example.spec.yaml --json
```

*(Prefer running `jigspec`'s built-in OpenAI/Ollama runner directly instead of a coding agent? Set `OPENAI_API_KEY` or `JIGSPEC_LLM_BASE_URL` and omit `--no-llm`—see [`.spec.yaml` & CLI Reference](https://github.com/DiegoRossiMafioletti/jigspec/blob/main/docs/SPEC_AND_CLI.md).)*

---

## Built-in Target Packs (`target:` in `.spec.yaml`)

| Target | Generated Stack | Reference Example |
| :--- | :--- | :--- |
| `fullstack-react` | FastAPI + SQLAlchemy 2.0 + TypeScript `fetch` client (React/Vite) | [`examples/fullstack-app/`](https://github.com/DiegoRossiMafioletti/jigspec/tree/main/examples/fullstack-app) |
| `python-ssr` | FastAPI + SQLAlchemy 2.0 + Jinja2 SSR & HTMX partials (zero Node) | [`examples/python-ssr/`](https://github.com/DiegoRossiMafioletti/jigspec/tree/main/examples/python-ssr) |
| `python-domain` | Pure Python domain service + `Decimal` & math invariants (zero HTTP/ORM) | [`examples/python-domain/`](https://github.com/DiegoRossiMafioletti/jigspec/tree/main/examples/python-domain) |
| `python-sdk` | FastAPI + SQLAlchemy 2.0 + typed sync/async Python `httpx` SDK client | [`examples/python-sdk/`](https://github.com/DiegoRossiMafioletti/jigspec/tree/main/examples/python-sdk) |

---

## When NOT to Use `jigspec`

`jigspec` intentionally targets the **80% of contract-driven modules** (APIs, SSR workflows, pure domain calculators, typed internal SDKs). It is **not** meant for:
- Bespoke multi-CTE SQL queries or database-specific extensions.
- Imperative branching inside YAML (`.spec.yaml` stays strictly declarative).
- Custom streaming protocols or low-level stateful infrastructure.

When a module outgrows declarative contracts, run `jigspec eject <module>` and continue in plain Python/TypeScript with zero friction.

---

## Documentation

| Guide | What You'll Find |
| :--- | :--- |
| [**Why `jigspec`?**](https://github.com/DiegoRossiMafioletti/jigspec/blob/main/docs/WHY_JIGSPEC.md) | Architectural thesis, meta-framework vs. new language, and greenfield vs. legacy adoption lifecycle. |
| [**`.spec.yaml` & CLI Reference**](https://github.com/DiegoRossiMafioletti/jigspec/blob/main/docs/SPEC_AND_CLI.md) | Complete spec schema, every CLI command (`init`, `build`, `verify`, `check`, `scaffold-runtime`, `from-openapi`, `eject`), and OpenAI/Ollama env vars. |
| [**AI Agents & MCP**](https://github.com/DiegoRossiMafioletti/jigspec/blob/main/docs/AGENTS_AND_MCP.md) | Native integration with Antigravity, Claude Code, Codex, and Cursor (`install-agent`, `PreToolUse` guard hook, and `jigspec mcp` tools). |
| [**Custom `.j2` Templates**](https://github.com/DiegoRossiMafioletti/jigspec/blob/main/docs/CUSTOM_TEMPLATES.md) | Honest 3-tier Tech Lead learning curve, `jigspec templates` (`list`/`copy`/`prompt`/`test`), and AI prompt recipes to extract `.j2` from real code. |
| [**Benchmarks & Validation**](https://github.com/DiegoRossiMafioletti/jigspec/blob/main/docs/BENCHMARKS.md) | All 3 visual charts (4-target leverage, Coding-Agent A/B, 12 GB VRAM Ollama matrix), 9/9 fault-injection proof, compact JSON diagnostics, and raw tables. |
