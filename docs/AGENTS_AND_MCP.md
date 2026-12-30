# Using `jigspec` with AI Coding Agents & MCP

The recommended way to use `jigspec` is **directly inside your existing AI coding agent** (Antigravity, Claude Code, Codex, or Cursor)—with **no separate `OPENAI_API_KEY` required**.

Instead of asking your coding agent to write 10+ boilerplate files from scratch, `jigspec` gives the agent:
1. A portable **`SKILL.md`** teaching the closed-loop contract workflow.
2. A **`PreToolUse` guard hook (`jigspec guard-hook`)** that physically blocks accidental edits inside `generated/`.
3. A **zero-dependency MCP stdio server (`jigspec mcp`)** exposing build, verify, check, scaffold, OpenAPI import, eject, and template tools natively.

---

## 1. One-Command Project Setup

Install all agent integrations non-destructively (existing hooks and MCP configs are merged, never overwritten):

```bash
# Install for both Antigravity (.agents/) and Claude Code (.claude/ + .mcp.json)
jigspec install-agent --agent all --with-mcp

# Or target a single environment
jigspec install-agent --agent antigravity --with-mcp
jigspec install-agent --agent claude --with-mcp
```

### What `install-agent` Creates / Merges
| File | Purpose |
| :--- | :--- |
| `.agents/skills/jigspec/SKILL.md` & `.claude/skills/jigspec/SKILL.md` | Portable skill instructing the agent on the `.spec.yaml` -> `build` -> `handlers/` -> `verify` loop. |
| `AGENTS.md` & `CLAUDE.md` | Short top-level repository rules (<= 15 lines). |
| `.agents/hooks.json` & `.claude/settings.json` | `PreToolUse` guard invoking `jigspec guard-hook`, blocking any write/edit inside `backend/generated/`, `frontend/src/generated/`, or `sdk/generated/`. |
| `.agents/mcp_config.json` & `.mcp.json` | Registers the local `jigspec mcp` JSON-RPC 2.0 stdio server. |

> **Antigravity global MCP tip:** To expose `jigspec` tools across all workspaces in Antigravity, copy the `mcpServers.jigspec` entry from `.agents/mcp_config.json` into `~/.gemini/config/mcp_config.json`.

---

## 2. MCP Tools Exposed by `jigspec mcp`

`jigspec mcp` implements JSON-RPC 2.0 over newline-delimited `stdin`/`stdout` with **zero extra dependencies**:

| Tool Name | Purpose |
| :--- | :--- |
| `jigspec_build` | Validate `.spec.yaml`, regenerate `generated/`, and create a typed stub in `handlers/` if missing. |
| `jigspec_verify` | Run fail-fast `Pyright --strict` -> `Pytest/Hypothesis` and return compact JSON diagnostics. |
| `jigspec_check` | Guard against drift (manual edits in `generated/` or stale handler spec hashes). |
| `jigspec_scaffold_runtime` | Scaffold editable SQLAlchemy 2.0 `runtime/` adapters and FastAPI `main.py`. |
| `jigspec_from_openapi` | Import an OpenAPI 3.x JSON/YAML file into a validated `.spec.yaml` draft. |
| `jigspec_eject` | Escape hatch: detach a module out of `generated/` into plain editable code. |
| `jigspec_templates_prompt` | Generate an AI Template-Extraction Brief from validated production code (see [CUSTOM_TEMPLATES.md](CUSTOM_TEMPLATES.md)). |
| `jigspec_templates_test` | Validate a custom `--templates-dir` through Jinja2 -> `ruff` -> `pyright --strict` -> `Hypothesis`. |

---

## 3. How the Agent Workflow Runs Day-to-Day

1. You describe a new feature or module to Antigravity / Claude Code / Cursor.
2. The agent writes or updates `specs/<module>.spec.yaml` (never touching `generated/`—physically enforced by `jigspec guard-hook`).
3. The agent calls `jigspec_build` (deterministic codegen in ~60 ms, zero LLM tokens).
4. The agent reads **only** `schema.py` and `contract.py` and implements pure business logic in `handlers/<module>.py`.
5. The agent calls `jigspec_verify` until `Pyright --strict` and all `Hypothesis` property tests pass, then confirms zero drift with `jigspec_check`.
