"""Zero-dependency Model Context Protocol (MCP) stdio server for `jigspec`.

Implements JSON-RPC 2.0 over stdin/stdout so Antigravity, Claude Code,
Claude Desktop, and Cursor can invoke `jigspec` natively as MCP tools.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import TextIO, cast

from pydantic import ValidationError

from jigspec import __version__
from jigspec.codegen import (
    check_spec,
    eject_module,
    generate_code,
    render_handler_stub,
    scaffold_runtime,
)
from jigspec.openapi_importer import import_openapi
from jigspec.spec_schema import TargetName, load_spec, resolve_project_root
from jigspec.template_kit import build_template_extraction_prompt, test_templates_dir
from jigspec.verifier import verify_module

SUPPORTED_PROTOCOL_VERSIONS = ("2025-03-26", "2024-11-05")

_TOOL_DEFINITIONS: list[dict[str, object]] = [
    {
        "name": "jigspec_build",
        "description": (
            "Validate a `.spec.yaml` contract, deterministically regenerate `generated/` "
            "(models, schemas, routes, clients, effect Protocols, Hypothesis tests), and "
            "create a typed stub in `handlers/` if missing. Does not call an external LLM "
            "(the calling agent implements `handlers/<module>.py`)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "spec_path": {
                    "type": "string",
                    "description": "Path to the `.spec.yaml` contract file.",
                },
                "dry_run": {
                    "type": "boolean",
                    "description": "Preview files without writing to disk.",
                    "default": False,
                },
                "templates_dir": {
                    "type": "string",
                    "description": "Optional directory with custom `.j2` template overrides.",
                },
            },
            "required": ["spec_path"],
            "additionalProperties": False,
        },
    },
    {
        "name": "jigspec_verify",
        "description": (
            "Run fail-fast verification (Pyright --strict followed by Pytest/Hypothesis "
            "property tests) and return compact JSON diagnostics."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "spec_path": {
                    "type": "string",
                    "description": "Path to the `.spec.yaml` contract file.",
                },
            },
            "required": ["spec_path"],
            "additionalProperties": False,
        },
    },
    {
        "name": "jigspec_check",
        "description": (
            "Check a `.spec.yaml` file or directory for drift (manual edits in `generated/`, "
            "missing generated files, or stale handler spec hashes)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "target_path": {
                    "type": "string",
                    "description": "Path to a `.spec.yaml` file or directory.",
                },
                "templates_dir": {
                    "type": "string",
                    "description": "Optional directory with custom `.j2` template overrides.",
                },
            },
            "required": ["target_path"],
            "additionalProperties": False,
        },
    },
    {
        "name": "jigspec_scaffold_runtime",
        "description": (
            "Scaffold editable concrete SQLAlchemy 2.0 runtime adapters (`runtime/db.py`, "
            "`runtime/auth.py`, `runtime/effects.py`, `main.py`) outside `generated/`."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "spec_path": {
                    "type": "string",
                    "description": "Path to the `.spec.yaml` contract file.",
                },
                "force": {
                    "type": "boolean",
                    "description": "Overwrite existing runtime scaffold files.",
                    "default": False,
                },
            },
            "required": ["spec_path"],
            "additionalProperties": False,
        },
    },
    {
        "name": "jigspec_from_openapi",
        "description": (
            "Import an OpenAPI 3.x JSON or YAML specification into a validated `.spec.yaml` draft."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "openapi_path": {
                    "type": "string",
                    "description": "Path to the OpenAPI 3.x JSON or YAML file.",
                },
                "module": {
                    "type": "string",
                    "description": "Target snake_case module name.",
                },
                "out_path": {
                    "type": "string",
                    "description": "Output file path for the generated `.spec.yaml`.",
                },
                "target": {
                    "type": "string",
                    "enum": ["fullstack-react", "python-ssr", "python-domain", "python-sdk"],
                    "default": "fullstack-react",
                },
                "async_mode": {
                    "type": "boolean",
                    "default": False,
                },
                "tag": {
                    "type": "string",
                    "description": "Optional OpenAPI tag to filter routes.",
                },
            },
            "required": ["openapi_path", "module", "out_path"],
            "additionalProperties": False,
        },
    },
    {
        "name": "jigspec_eject",
        "description": (
            "Escape hatch: move a generated module out of `generated/`, strip AUTO-GENERATED "
            "headers, and detach it from jigspec."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "module_name": {
                    "type": "string",
                    "description": "Snake_case module name to eject.",
                },
                "project_dir": {
                    "type": "string",
                    "description": "Project root directory (defaults to '.').",
                    "default": ".",
                },
            },
            "required": ["module_name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "jigspec_templates_prompt",
        "description": (
            "Generate a structured AI prompt (including full Jinja2 context reference and built-in "
            "template) to extract a custom `.j2` override from validated production code."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "template_name": {
                    "type": "string",
                    "description": (
                        "Built-in template path or basename (e.g. `backend/route_fastapi.py.j2`)."
                    ),
                },
                "reference_files": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional paths to validated production source files.",
                },
                "notes": {
                    "type": "string",
                    "description": "Optional team conventions or extra requirements.",
                },
                "templates_dir": {
                    "type": "string",
                    "description": "Target override directory hint (defaults to './templates').",
                    "default": "./templates",
                },
            },
            "required": ["template_name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "jigspec_templates_test",
        "description": (
            "Validate a custom `--templates-dir` directory in an isolated temp workspace using "
            "Jinja rendering -> Ruff -> Pyright --strict -> Pytest/Hypothesis."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "templates_dir": {
                    "type": "string",
                    "description": "Path to the directory containing custom `.j2` overrides.",
                },
                "target": {
                    "type": "string",
                    "enum": ["fullstack-react", "python-ssr", "python-domain", "python-sdk"],
                    "default": "python-sdk",
                },
            },
            "required": ["templates_dir"],
            "additionalProperties": False,
        },
    },
]


def _as_dict(value: object) -> dict[str, object]:
    if isinstance(value, dict):
        return cast(dict[str, object], value)
    return {}


def _str_arg(args: dict[str, object], key: str) -> str:
    val = args.get(key)
    if not isinstance(val, str) or not val.strip():
        raise ValueError(f"Missing or invalid string argument: {key!r}")
    return val


def _opt_str_arg(args: dict[str, object], key: str) -> str | None:
    val = args.get(key)
    if val is None:
        return None
    if not isinstance(val, str):
        raise ValueError(f"Argument {key!r} must be a string")
    return val.strip() or None


def _bool_arg(args: dict[str, object], key: str, default: bool = False) -> bool:
    val = args.get(key, default)
    if not isinstance(val, bool):
        raise ValueError(f"Argument {key!r} must be a boolean")
    return val


def _dispatch_tool(name: str, args: dict[str, object]) -> tuple[str, bool]:
    """Execute a jigspec MCP tool and return `(text_payload, is_error)`."""
    try:
        if name == "jigspec_build":
            spec_path = Path(_str_arg(args, "spec_path"))
            dry_run = _bool_arg(args, "dry_run", False)
            tpl_raw = _opt_str_arg(args, "templates_dir")
            tpl_dir = Path(tpl_raw) if tpl_raw else None

            spec, sha = load_spec(spec_path)
            cg = generate_code(spec, spec_path, dry_run=dry_run, templates_dir=tpl_dir)
            created_stub = False
            if not dry_run and not cg.handler_exists:
                cg.handler_path.parent.mkdir(parents=True, exist_ok=True)
                cg.handler_path.write_text(render_handler_stub(spec, sha), encoding="utf-8")
                created_stub = True

            payload: dict[str, object] = {
                "ok": True,
                "module": spec.module,
                "target": spec.target,
                "spec_sha256": sha,
                "dry_run": dry_run,
                "written_files": [
                    str(p.relative_to(cg.project_root)) for p in cg.written_files
                ],
                "handler_path": str(cg.handler_path.relative_to(cg.project_root)),
                "created_stub": created_stub,
                "spec_changed": cg.spec_changed,
            }
            return json.dumps(payload), False

        if name == "jigspec_verify":
            spec_path = Path(_str_arg(args, "spec_path"))
            spec, _ = load_spec(spec_path)
            project_root = resolve_project_root(spec_path)
            backend_root = (project_root / spec.paths.backend).resolve()
            result = verify_module(
                module=spec.module,
                backend_root=backend_root,
                project_root=project_root,
            )
            return result.to_compact_json(), not result.ok

        if name == "jigspec_check":
            target_path = Path(_str_arg(args, "target_path"))
            tpl_raw = _opt_str_arg(args, "templates_dir")
            tpl_dir = Path(tpl_raw) if tpl_raw else None

            if target_path.is_dir():
                spec_files = sorted(target_path.rglob("*.spec.yaml"))
            elif target_path.is_file():
                spec_files = [target_path]
            else:
                raise FileNotFoundError(f"Path not found: {target_path}")

            if not spec_files:
                raise FileNotFoundError(f"No `.spec.yaml` files found under {target_path}")

            reports: list[object] = []
            all_ok = True
            for sp in spec_files:
                spec, _ = load_spec(sp)
                rep = check_spec(spec, sp, templates_dir=tpl_dir)
                reports.append(json.loads(rep.to_compact_json()))
                if not rep.ok:
                    all_ok = False
            out_obj: object = reports[0] if len(reports) == 1 else reports
            return json.dumps(out_obj), not all_ok

        if name == "jigspec_scaffold_runtime":
            spec_path = Path(_str_arg(args, "spec_path"))
            force = _bool_arg(args, "force", False)
            spec, _ = load_spec(spec_path)
            sc = scaffold_runtime(spec, spec_path, force=force)
            return (
                json.dumps(
                    {
                        "ok": True,
                        "module": spec.module,
                        "written": [
                            str(p.relative_to(sc.project_root)) for p in sc.written
                        ],
                        "skipped": [
                            str(p.relative_to(sc.project_root)) for p in sc.skipped
                        ],
                    }
                ),
                False,
            )

        if name == "jigspec_from_openapi":
            oa_path = Path(_str_arg(args, "openapi_path"))
            module = _str_arg(args, "module")
            out_path = Path(_str_arg(args, "out_path"))
            target_raw = _opt_str_arg(args, "target") or "fullstack-react"
            target: TargetName
            if target_raw == "fullstack-react":
                target = "fullstack-react"
            elif target_raw == "python-ssr":
                target = "python-ssr"
            elif target_raw == "python-domain":
                target = "python-domain"
            elif target_raw == "python-sdk":
                target = "python-sdk"
            else:
                raise ValueError(f"Unsupported target: {target_raw!r}")
            async_mode = _bool_arg(args, "async_mode", False)
            tag = _opt_str_arg(args, "tag")

            spec, yaml_text = import_openapi(
                oa_path,
                module=module,
                target=target,
                async_mode=async_mode,
                tag_filter=tag,
            )
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(yaml_text, encoding="utf-8")
            return (
                json.dumps(
                    {
                        "ok": True,
                        "out_path": str(out_path),
                        "module": spec.module,
                        "entities": len(spec.entities),
                        "routes": len(spec.routes),
                    }
                ),
                False,
            )

        if name == "jigspec_eject":
            module_name = _str_arg(args, "module_name")
            project_dir = Path(_opt_str_arg(args, "project_dir") or ".")
            res = eject_module(module_name, project_dir)
            return (
                json.dumps(
                    {
                        "ok": True,
                        "module": res.module,
                        "backend_dest": str(res.backend_dest),
                        "frontend_dest": str(res.frontend_dest) if res.frontend_dest else None,
                        "sdk_dest": str(res.sdk_dest) if res.sdk_dest else None,
                        "updated_files": len(res.updated_files),
                    }
                ),
                False,
            )

        if name == "jigspec_templates_prompt":
            template_name = _str_arg(args, "template_name")
            raw_refs = args.get("reference_files")
            ref_paths: list[Path] = []
            if raw_refs is not None:
                if not isinstance(raw_refs, list):
                    raise ValueError("Argument 'reference_files' must be a list of file paths")
                for item in cast(list[object], raw_refs):
                    if not isinstance(item, str) or not item.strip():
                        raise ValueError("Each reference_files entry must be a non-empty string")
                    ref_paths.append(Path(item))
            notes = _opt_str_arg(args, "notes")
            tpl_hint = _opt_str_arg(args, "templates_dir") or "./templates"
            prompt_text = build_template_extraction_prompt(
                template_name,
                reference_files=ref_paths or None,
                notes=notes,
                templates_dir_hint=tpl_hint,
            )
            return prompt_text, False

        if name == "jigspec_templates_test":
            tpl_dir = Path(_str_arg(args, "templates_dir"))
            target_raw = _opt_str_arg(args, "target") or "python-sdk"
            target: TargetName
            if target_raw == "fullstack-react":
                target = "fullstack-react"
            elif target_raw == "python-ssr":
                target = "python-ssr"
            elif target_raw == "python-domain":
                target = "python-domain"
            elif target_raw == "python-sdk":
                target = "python-sdk"
            else:
                raise ValueError(f"Unsupported target: {target_raw!r}")
            t_res = test_templates_dir(tpl_dir, target=target)
            return t_res.to_compact_json(), not t_res.ok

        return json.dumps({"ok": False, "error": f"Unknown tool: {name}"}), True
    except (FileNotFoundError, FileExistsError, RuntimeError, ValueError, ValidationError) as exc:
        return json.dumps({"ok": False, "error": str(exc)}), True


def handle_jsonrpc_message(message: dict[str, object]) -> dict[str, object] | None:
    """Process a single MCP JSON-RPC 2.0 request and return a response dict (or None)."""
    msg_id = message.get("id")
    method = message.get("method")
    params = _as_dict(message.get("params"))

    if not isinstance(method, str):
        if msg_id is None:
            return None
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "error": {"code": -32600, "message": "Invalid Request: missing method"},
        }

    # Notifications have no `id` and expect no reply.
    if msg_id is None:
        return None

    if method == "initialize":
        client_version = params.get("protocolVersion")
        negotiated = (
            client_version
            if isinstance(client_version, str) and client_version in SUPPORTED_PROTOCOL_VERSIONS
            else SUPPORTED_PROTOCOL_VERSIONS[0]
        )
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": negotiated,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "jigspec", "version": __version__},
            },
        }

    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": _TOOL_DEFINITIONS}}

    if method == "tools/call":
        tool_name = params.get("name")
        if not isinstance(tool_name, str):
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "error": {"code": -32602, "message": "Invalid params: missing tool name"},
            }
        tool_args = _as_dict(params.get("arguments"))
        text_result, is_error = _dispatch_tool(tool_name, tool_args)
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "content": [{"type": "text", "text": text_result}],
                "isError": is_error,
            },
        }

    return {
        "jsonrpc": "2.0",
        "id": msg_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def serve_stdio(
    in_stream: TextIO | None = None,
    out_stream: TextIO | None = None,
) -> None:
    """Run the MCP JSON-RPC 2.0 server loop over newline-delimited stdio."""
    reader = in_stream if in_stream is not None else sys.stdin
    writer = out_stream if out_stream is not None else sys.stdout

    for raw_line in reader:
        line = raw_line.strip()
        if not line:
            continue
        try:
            loaded: object = json.loads(line)
        except json.JSONDecodeError as exc:
            err_resp = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            }
            writer.write(json.dumps(err_resp) + "\n")
            writer.flush()
            continue

        response = handle_jsonrpc_message(_as_dict(loaded))
        if response is not None:
            writer.write(json.dumps(response) + "\n")
            writer.flush()
