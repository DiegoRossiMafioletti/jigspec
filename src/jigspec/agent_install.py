"""AI coding-agent integration installer (Antigravity, Claude Code, Codex) and PreToolUse guard."""

from __future__ import annotations

import json
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from typing import Literal, cast

AgentTarget = Literal["antigravity", "claude", "all"]
HookFormat = Literal["antigravity", "claude"]

_GUARD_REASON = (
    "Blocked by jigspec guard: never edit files inside `generated/`. "
    "Edit the `.spec.yaml` contract and run `jigspec build <spec> --no-llm` instead."
)

_ANTIGRAVITY_EDIT_MATCHER = (
    "edit_file|write_file|write_to_file|replace_file_content|multi_replace_file_content"
)
_CLAUDE_EDIT_MATCHER = "Edit|Write|MultiEdit"

_AGENTS_MD_CONTENT = (
    "# AGENTS.md — Rules for Using `jigspec`\n\n"
    "1. **Never edit `generated/`**: edit `.spec.yaml` and run `jigspec build <spec> --no-llm`.\n"
    "2. **Keep `.spec.yaml` declarative**: entities, routes, preconditions, effects, invariants.\n"
    "3. **Write logic only in `handlers/<module>.py`**: obey the injected `Effects` Protocol.\n"
    "4. **No direct I/O in handlers**: raise domain errors (`NotFoundError`, etc.).\n"
    "5. **Always verify via CLI/MCP**: run `jigspec verify <spec> --json` and `jigspec check`.\n"
    "6. **Need an escape hatch?** Run `jigspec eject <module> --project-dir .`.\n"
)


@dataclass(frozen=True)
class AgentInstallResult:
    """Summary of files created or updated by `jigspec install-agent`."""

    project_root: Path
    written: list[Path]
    skipped: list[Path]


def _load_bundled_skill() -> str:
    resource = files("jigspec").joinpath("templates/agent/SKILL.md")
    return resource.read_text(encoding="utf-8")


def _as_dict(value: object) -> dict[str, object]:
    if isinstance(value, dict):
        return cast(dict[str, object], value)
    return {}


def _as_list(value: object) -> list[object]:
    if isinstance(value, list):
        return cast(list[object], value)
    return []


def _extract_target_path(payload: dict[str, object]) -> str | None:
    """Extract target file path from Antigravity or Claude Code PreToolUse hook payloads."""
    tool_call = _as_dict(payload.get("toolCall"))
    args = _as_dict(tool_call.get("args"))
    tool_input = _as_dict(payload.get("tool_input"))

    for source in (args, tool_input, payload):
        for key in ("Path", "TargetFile", "file_path", "path"):
            val = source.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
    return None


def is_protected_generated_path(raw_path: str) -> bool:
    """Return True if `raw_path` targets a jigspec-managed `generated/` directory."""
    normalized = raw_path.replace("\\", "/")
    parts = [p for p in Path(normalized).parts if p not in ("/", "")]
    for idx, part in enumerate(parts):
        if part != "generated":
            continue
        prev = parts[idx - 1] if idx > 0 else ""
        if prev in ("backend", "src", "sdk", "app"):
            return True
        # Also detect any `generated/<mod>/` containing `.jigspec_meta.json` on disk
        candidate = Path(normalized)
        for parent in (candidate.parent, *candidate.parents):
            if parent.name == "generated":
                break
            if (parent / ".jigspec_meta.json").is_file():
                return True
    return False


def evaluate_guard_hook(payload_text: str, fmt: HookFormat) -> dict[str, object]:
    """Evaluate a PreToolUse hook payload and block edits inside `generated/`."""
    try:
        loaded: object = json.loads(payload_text) if payload_text.strip() else {}
    except json.JSONDecodeError:
        loaded = {}

    payload = _as_dict(loaded)
    target = _extract_target_path(payload)
    blocked = target is not None and is_protected_generated_path(target)

    if fmt == "antigravity":
        if blocked:
            return {"decision": "deny", "reason": _GUARD_REASON}
        return {"decision": "allow"}

    # Claude Code PreToolUse hook format
    if blocked:
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": _GUARD_REASON,
            }
        }
    return {}


def _read_json_dict(path: Path) -> dict[str, object]:
    if not path.is_file():
        return {}
    loaded: object = json.loads(path.read_text(encoding="utf-8"))
    return _as_dict(loaded)


def _write_json_dict(path: Path, data: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _merge_antigravity_hooks(path: Path) -> None:
    data = _read_json_dict(path)
    data["jigspec-generated-guard"] = {
        "PreToolUse": [
            {
                "matcher": _ANTIGRAVITY_EDIT_MATCHER,
                "hooks": [
                    {
                        "type": "command",
                        "command": "jigspec guard-hook --format antigravity",
                        "timeout": 5,
                    }
                ],
            }
        ]
    }
    _write_json_dict(path, data)


def _merge_claude_settings(path: Path) -> None:
    data = _read_json_dict(path)
    hooks = _as_dict(data.get("hooks"))
    pre_list = list(_as_list(hooks.get("PreToolUse")))
    guard_cmd = "jigspec guard-hook --format claude"

    already_installed = False
    for entry_obj in pre_list:
        entry = _as_dict(entry_obj)
        for h_obj in _as_list(entry.get("hooks")):
            if _as_dict(h_obj).get("command") == guard_cmd:
                already_installed = True
                break

    if not already_installed:
        pre_list.append(
            {
                "matcher": _CLAUDE_EDIT_MATCHER,
                "hooks": [{"type": "command", "command": guard_cmd}],
            }
        )
    hooks["PreToolUse"] = pre_list
    data["hooks"] = hooks
    _write_json_dict(path, data)


def _merge_mcp_config(path: Path) -> None:
    data = _read_json_dict(path)
    servers = _as_dict(data.get("mcpServers"))
    servers["jigspec"] = {
        "command": "jigspec",
        "args": ["mcp"],
    }
    data["mcpServers"] = servers
    _write_json_dict(path, data)


def install_agent_integration(
    project_dir: Path,
    *,
    agent: AgentTarget = "all",
    with_mcp: bool = True,
    force: bool = False,
) -> AgentInstallResult:
    """Install jigspec Skill, PreToolUse guard hook, rules, and optional MCP config."""
    root = project_dir.resolve()
    root.mkdir(parents=True, exist_ok=True)
    skill_text = _load_bundled_skill()

    written: list[Path] = []
    skipped: list[Path] = []

    def _write_text_file(target: Path, content: str) -> None:
        if target.exists() and not force:
            skipped.append(target)
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        written.append(target)

    _write_text_file(root / "AGENTS.md", _AGENTS_MD_CONTENT)

    if agent in ("antigravity", "all"):
        _write_text_file(root / ".agents" / "skills" / "jigspec" / "SKILL.md", skill_text)
        hooks_path = root / ".agents" / "hooks.json"
        _merge_antigravity_hooks(hooks_path)
        written.append(hooks_path)
        if with_mcp:
            mcp_path = root / ".agents" / "mcp_config.json"
            _merge_mcp_config(mcp_path)
            written.append(mcp_path)

    if agent in ("claude", "all"):
        _write_text_file(root / ".claude" / "skills" / "jigspec" / "SKILL.md", skill_text)
        _write_text_file(
            root / "CLAUDE.md",
            "# CLAUDE.md\n\nFollow the contract-driven rules in `AGENTS.md` and "
            "the `jigspec` skill in `.claude/skills/jigspec/SKILL.md`.\n",
        )
        settings_path = root / ".claude" / "settings.json"
        _merge_claude_settings(settings_path)
        written.append(settings_path)
        if with_mcp:
            mcp_json = root / ".mcp.json"
            _merge_mcp_config(mcp_json)
            written.append(mcp_json)

    return AgentInstallResult(project_root=root, written=written, skipped=skipped)
