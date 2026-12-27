"""Deterministic Python & TypeScript code generator with SHA-256 tracking."""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from jinja2 import BaseLoader, ChoiceLoader, Environment, FileSystemLoader, PackageLoader

from jigspec.spec_schema import (
    SNAKE_RE,
    EntitySpec,
    FieldSpec,
    ModuleSpec,
    RouteInputField,
    RouteSpec,
    resolve_project_root,
)

PY_HEADER_PREFIX = "# AUTO-GENERATED — DO NOT EDIT"
TS_HEADER_PREFIX = "// AUTO-GENERATED — DO NOT EDIT"
SPEC_HASH_MARKER = "jigspec-spec-sha256:"
EJECTED_FILE = ".jigspec_ejected.json"


@dataclass(frozen=True)
class CodegenResult:
    """Summary of a deterministic code generation run."""

    project_root: Path
    backend_root: Path
    generated_dir: Path
    handler_path: Path
    frontend_file: Path | None
    sdk_file: Path | None
    spec_sha256: str
    written_files: list[Path]
    spec_changed: bool
    handler_exists: bool


@dataclass(frozen=True)
class EjectResult:
    """Summary of ejecting a module out of the generated zone."""

    module: str
    backend_dest: Path
    frontend_dest: Path | None
    sdk_dest: Path | None
    updated_files: list[Path]


def to_pascal(snake: str) -> str:
    return "".join(part.capitalize() for part in snake.split("_") if part)


def to_camel(snake: str) -> str:
    parts = [p for p in snake.split("_") if p]
    if not parts:
        return snake
    return parts[0].lower() + "".join(p.capitalize() for p in parts[1:])


def to_snake(pascal: str) -> str:
    s1 = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", pascal)
    return re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s1).lower()


def py_type(field: FieldSpec | RouteInputField, entity_name: str = "") -> str:
    if field.type == "enum":
        if entity_name:
            return f"{entity_name}{to_pascal(field.name)}"
        literals = ", ".join(repr(v) for v in field.values)
        return f"Literal[{literals}]"
    mapping = {
        "uuid": "str",
        "str": "str",
        "int": "int",
        "float": "float",
        "decimal": "Decimal",
        "bool": "bool",
        "datetime": "datetime",
    }
    return mapping[field.type]


def ts_type(field: FieldSpec | RouteInputField, entity_name: str = "") -> str:
    if field.type == "enum":
        if entity_name:
            return f"{entity_name}{to_pascal(field.name)}"
        return " | ".join(f'"{v}"' for v in field.values)
    mapping = {
        "uuid": "string",
        "str": "string",
        "int": "number",
        "float": "number",
        "decimal": "string",
        "bool": "boolean",
        "datetime": "string",
    }
    return mapping[field.type]


def sa_column_type(field: FieldSpec) -> str:
    if field.type == "uuid":
        return "String(36)"
    if field.type == "str":
        length = field.max_length or 255
        return f"String({length})"
    if field.type == "enum":
        max_len = max((len(v) for v in field.values), default=32)
        return f"String({max(max_len, 32)})"
    mapping = {
        "int": "Integer",
        "float": "Float",
        "decimal": "Numeric(18, 4)",
        "bool": "Boolean",
        "datetime": "DateTime(timezone=True)",
    }
    return mapping[field.type]


def pydantic_field_args(field: FieldSpec | RouteInputField) -> str:
    parts: list[str] = []
    if field.min_length is not None:
        parts.append(f"min_length={field.min_length}")
    if field.max_length is not None:
        parts.append(f"max_length={field.max_length}")
    if field.gt is not None:
        parts.append(f"gt={field.gt}")
    if field.ge is not None:
        parts.append(f"ge={field.ge}")
    if field.lt is not None:
        parts.append(f"lt={field.lt}")
    if field.le is not None:
        parts.append(f"le={field.le}")
    if isinstance(field, FieldSpec) and field.default is not None:
        parts.insert(0, f"default={field.default!r}")
    return ", ".join(parts)


def hypothesis_strategy(field: RouteInputField) -> str:
    if field.type == "str":
        min_size = field.min_length if field.min_length is not None else 1
        max_size = min(field.max_length, 32) if field.max_length is not None else 32
        return (
            "st.text(\n"
            "        alphabet=st.characters(min_codepoint=97, max_codepoint=122),\n"
            f"        min_size={min_size},\n"
            f"        max_size={max_size},\n"
            "    )"
        )
    if field.type == "uuid":
        return "st.uuids().map(str)"
    if field.type == "int":
        min_v = int(field.gt + 1) if field.gt is not None else (
            int(field.ge) if field.ge is not None else 0
        )
        max_v = int(field.lt - 1) if field.lt is not None else (
            int(field.le) if field.le is not None else 10_000
        )
        return f"st.integers(min_value={min_v}, max_value={max_v})"
    if field.type == "float":
        min_v = field.gt if field.gt is not None else (
            field.ge if field.ge is not None else 0.0
        )
        exclude_min = field.gt is not None
        max_v = field.lt if field.lt is not None else (
            field.le if field.le is not None else 100_000.0
        )
        exclude_max = field.lt is not None
        return (
            "st.floats(\n"
            f"        min_value={min_v},\n"
            f"        max_value={max_v},\n"
            f"        exclude_min={exclude_min},\n"
            f"        exclude_max={exclude_max},\n"
            "        allow_nan=False,\n"
            "        allow_infinity=False,\n"
            "    )"
        )
    if field.type == "decimal":
        min_raw = (
            field.gt + 0.01
            if field.gt is not None
            else (field.ge if field.ge is not None else 0.0)
        )
        max_raw = (
            field.lt - 0.01
            if field.lt is not None
            else (field.le if field.le is not None else 100_000.0)
        )
        return (
            "st.decimals(\n"
            f'        min_value=Decimal("{min_raw:.2f}"),\n'
            f'        max_value=Decimal("{max_raw:.2f}"),\n'
            "        allow_nan=False,\n"
            "        allow_infinity=False,\n"
            "        places=2,\n"
            "    )"
        )
    if field.type == "bool":
        return "st.booleans()"
    if field.type == "enum":
        return f"st.sampled_from({field.values!r})"
    return "st.datetimes()"


def _safe_resolve_under(base: Path, relative: str | Path) -> Path:
    base_resolved = base.resolve()
    target = (base_resolved / relative).resolve()
    if not target.is_relative_to(base_resolved):
        raise ValueError(f"Path escapes project boundary: {target}")
    return target


def _make_jinja_env(templates_dir: Path | None = None) -> Environment:
    pkg_loader: BaseLoader = PackageLoader("jigspec", "templates")
    loader: BaseLoader = pkg_loader
    if templates_dir is not None:
        resolved = templates_dir.resolve()
        if not resolved.is_dir():
            raise FileNotFoundError(f"Custom templates directory not found: {resolved}")
        loader = ChoiceLoader([FileSystemLoader(str(resolved)), pkg_loader])
    env = Environment(
        loader=loader,
        autoescape=False,
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
    )
    env.filters["pascal"] = to_pascal
    env.filters["camel"] = to_camel
    env.filters["snake"] = to_snake
    return env


def _build_context(spec: ModuleSpec, spec_sha256: str) -> dict[str, Any]:
    entities_by_name: dict[str, EntitySpec] = {e.name: e for e in spec.entities}
    all_effects: set[str] = set()
    for route in spec.routes:
        all_effects.update(route.effects)

    invariants_by_route: dict[str, list[Any]] = {r.name: [] for r in spec.routes}
    for inv in spec.invariants:
        invariants_by_route[inv.route].append(inv)

    needs_datetime = any(
        f.type == "datetime"
        for e in spec.entities
        for f in e.fields
    ) or any(
        f.type == "datetime"
        for r in spec.routes
        for f in r.input
    )

    needs_decimal = any(
        f.type == "decimal"
        for e in spec.entities
        for f in e.fields
    ) or any(
        f.type == "decimal"
        for r in spec.routes
        for f in r.input
    )

    needs_decimal_in_tests = any(
        f.type == "decimal"
        for r in spec.routes
        if invariants_by_route[r.name]
        for f in r.input
    ) or any(
        inv.check.kind == "field_max_decimal_places"
        for inv in spec.invariants
    )

    needs_literal_in_tests = any(
        f.type == "enum"
        for r in spec.routes
        if invariants_by_route[r.name]
        for f in r.input
    )

    needs_datetime_in_tests = any(
        f.type == "datetime"
        for r in spec.routes
        if invariants_by_route[r.name]
        for f in r.input
    )

    needs_literal = any(
        f.type == "enum"
        for e in spec.entities
        for f in e.fields
    ) or any(
        f.type == "enum"
        for r in spec.routes
        for f in r.input
    )

    primary_entity = spec.entities[0]
    create_route = next((r for r in spec.routes if r.method == "POST"), None)
    list_route = next((r for r in spec.routes if r.method == "GET" and r.output_many), None)

    return {
        "spec": spec,
        "target": spec.target,
        "module": spec.module,
        "module_pascal": to_pascal(spec.module),
        "spec_sha256": spec_sha256,
        "entities": spec.entities,
        "primary_entity": primary_entity,
        "create_route": create_route,
        "list_route": list_route,
        "entities_by_name": entities_by_name,
        "routes": spec.routes,
        "invariants": spec.invariants,
        "invariants_by_route": invariants_by_route,
        "all_effects": sorted(all_effects),
        "needs_datetime": needs_datetime,
        "needs_decimal": needs_decimal,
        "needs_decimal_in_tests": needs_decimal_in_tests,
        "needs_literal_in_tests": needs_literal_in_tests,
        "needs_datetime_in_tests": needs_datetime_in_tests,
        "needs_literal": needs_literal,
        "py_type": py_type,
        "ts_type": ts_type,
        "sa_column_type": sa_column_type,
        "pydantic_field_args": pydantic_field_args,
        "hypothesis_strategy": hypothesis_strategy,
    }


def is_module_ejected(project_root: Path, module_name: str) -> bool:
    ejected_path = project_root / EJECTED_FILE
    if not ejected_path.is_file():
        return False
    data: object = json.loads(ejected_path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return module_name in data
    return False


def _record_ejected(project_root: Path, module_name: str) -> None:
    ejected_path = project_root / EJECTED_FILE
    modules: list[str] = []
    if ejected_path.is_file():
        data: object = json.loads(ejected_path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            items = cast(list[object], data)
            modules = [str(m) for m in items]
    if module_name not in modules:
        modules.append(module_name)
    ejected_path.write_text(json.dumps(sorted(modules), indent=2) + "\n", encoding="utf-8")


def get_previous_spec_hash(generated_dir: Path) -> str | None:
    meta_file = generated_dir / ".jigspec_meta.json"
    if not meta_file.is_file():
        return None
    data: object = json.loads(meta_file.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        mapping = cast(dict[str, object], data)
        val = mapping.get("spec_sha256")
        if isinstance(val, str):
            return val
    return None


def get_handler_spec_hash(handler_path: Path) -> str | None:
    if not handler_path.is_file():
        return None
    for line in handler_path.read_text(encoding="utf-8").splitlines()[:10]:
        if SPEC_HASH_MARKER in line:
            return line.split(SPEC_HASH_MARKER, 1)[1].strip()
    return None


def stamp_handler_hash(code: str, spec_sha256: str) -> str:
    """Ensure the handler source carries the spec SHA-256 sync comment on line 1."""
    lines = code.splitlines()
    marker_line = f"# {SPEC_HASH_MARKER} {spec_sha256}"
    if lines and SPEC_HASH_MARKER in lines[0]:
        lines[0] = marker_line
        return "\n".join(lines).rstrip() + "\n"
    return f"{marker_line}\n{code.rstrip()}\n"


def render_handler_stub(spec: ModuleSpec, spec_sha256: str) -> str:
    """Render a minimal type-safe stub handler for `--no-llm` mode."""
    lines: list[str] = [
        f"# {SPEC_HASH_MARKER} {spec_sha256}",
        f'"""Business logic handlers for the {spec.module} module (LLM sandbox)."""',
        "",
        "from __future__ import annotations",
        "",
    ]

    contract_imports: list[str] = []
    schema_imports: list[str] = []
    for route in spec.routes:
        contract_imports.append(f"{to_pascal(route.name)}Effects")
        if route.input:
            schema_imports.append(f"{to_pascal(route.name)}Input")
        if f"{route.output}Schema" not in schema_imports:
            schema_imports.append(f"{route.output}Schema")

    lines.append(
        f"from generated.{spec.module}.contract import {', '.join(sorted(set(contract_imports)))}"
    )
    lines.append(
        f"from generated.{spec.module}.schema import {', '.join(sorted(set(schema_imports)))}"
    )
    lines.append("")

    for route in spec.routes:
        return_type = (
            f"list[{route.output}Schema]" if route.output_many else f"{route.output}Schema"
        )
        effects_type = f"{to_pascal(route.name)}Effects"
        lines.append("")
        if route.input:
            input_type = f"{to_pascal(route.name)}Input"
            lines.append(
                f"def handle_{route.name}("
                f"payload: {input_type}, effects: {effects_type}"
                f") -> {return_type}:"
            )
        else:
            lines.append(f"def handle_{route.name}(effects: {effects_type}) -> {return_type}:")
        lines.append(f'    """Implement {route.method} {route.path}."""')
        lines.append(
            f'    raise NotImplementedError("Handler handle_{route.name} is not implemented yet")'
        )

    return "\n".join(lines) + "\n"


def generate_code(
    spec: ModuleSpec,
    spec_path: Path,
    *,
    dry_run: bool = False,
    templates_dir: Path | None = None,
) -> CodegenResult:
    """Render all deterministic files for the spec's target pack."""
    project_root = resolve_project_root(spec_path)
    if is_module_ejected(project_root, spec.module):
        raise RuntimeError(
            f"Module {spec.module!r} has been ejected and is no longer managed by jigspec."
        )

    spec_sha256 = spec.canonical_sha256()
    backend_root = _safe_resolve_under(project_root, spec.paths.backend)
    generated_root = _safe_resolve_under(backend_root, "generated")
    generated_dir = _safe_resolve_under(generated_root, spec.module)
    handler_path = _safe_resolve_under(backend_root, Path("handlers") / f"{spec.module}.py")

    frontend_file: Path | None = None
    sdk_file: Path | None = None

    prev_hash = get_previous_spec_hash(generated_dir)
    handler_hash = get_handler_spec_hash(handler_path)
    spec_changed = (prev_hash != spec_sha256) or (handler_hash != spec_sha256)

    env = _make_jinja_env(templates_dir=templates_dir)
    ctx = _build_context(spec, spec_sha256)

    # Core deterministic contract files shared by all 4 targets
    rendered_files: dict[Path, str] = {
        generated_root / "__init__.py": (
            f"{PY_HEADER_PREFIX}\n"
            '"""Deterministic generated modules — never edit manually."""\n'
        ),
        generated_dir / "__init__.py": (
            f"{PY_HEADER_PREFIX}\n"
            f"# {SPEC_HASH_MARKER} {spec_sha256}\n"
            f'"""Generated contract artifacts for module {spec.module} ({spec.target})."""\n'
        ),
        generated_dir / "schema.py": env.get_template("backend/schema_pyd.py.j2").render(**ctx),
        generated_dir / "contract.py": env.get_template("backend/contract.py.j2").render(**ctx),
        generated_dir / "test_prop.py": env.get_template("backend/test_prop.py.j2").render(**ctx),
    }

    if spec.target == "python-domain":
        rendered_files[generated_dir / "service.py"] = env.get_template(
            "domain/service.py.j2"
        ).render(**ctx)
    else:
        # Targets backed by FastAPI + SQLAlchemy 2.0
        rendered_files[generated_dir / "model.py"] = env.get_template(
            "backend/model_sa.py.j2"
        ).render(**ctx)
        rendered_files[generated_dir / "route.py"] = env.get_template(
            "backend/route_fastapi.py.j2"
        ).render(**ctx)

    if spec.target == "fullstack-react":
        frontend_dir = _safe_resolve_under(project_root, spec.paths.frontend)
        frontend_file = _safe_resolve_under(frontend_dir, f"{spec.module}.ts")
        rendered_files[frontend_file] = env.get_template("frontend/api_client.ts.j2").render(**ctx)
    elif spec.target == "python-ssr":
        rendered_files[generated_dir / "web.py"] = env.get_template(
            "ssr/web_fastapi.py.j2"
        ).render(**ctx)
        tpl_dir = generated_dir / "templates"
        rendered_files[tpl_dir / "index.html"] = env.get_template(
            "ssr/page.html.j2"
        ).render(**ctx)
        rendered_files[tpl_dir / "_list.html"] = env.get_template(
            "ssr/list_partial.html.j2"
        ).render(**ctx)
    elif spec.target == "python-sdk":
        sdk_dir = _safe_resolve_under(project_root, spec.paths.sdk)
        sdk_file = _safe_resolve_under(sdk_dir, f"{spec.module}_client.py")
        rendered_files[sdk_dir / "__init__.py"] = (
            f"{PY_HEADER_PREFIX}\n"
            '"""Generated typed Python HTTPX SDK clients."""\n'
        )
        rendered_files[sdk_file] = env.get_template("sdk/client_httpx.py.j2").render(**ctx)

    written: list[Path] = []
    if not dry_run:
        for path, content in rendered_files.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
            written.append(path)

        meta = {
            "module": spec.module,
            "target": spec.target,
            "spec_sha256": spec_sha256,
            "files": [str(p.relative_to(project_root)) for p in written],
        }
        meta_path = generated_dir / ".jigspec_meta.json"
        meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    else:
        written = list(rendered_files.keys())

    return CodegenResult(
        project_root=project_root,
        backend_root=backend_root,
        generated_dir=generated_dir,
        handler_path=handler_path,
        frontend_file=frontend_file,
        sdk_file=sdk_file,
        spec_sha256=spec_sha256,
        written_files=written,
        spec_changed=spec_changed,
        handler_exists=handler_path.is_file(),
    )


def _strip_generated_headers(text: str, *, comment_prefix: str) -> str:
    lines = text.splitlines()
    out: list[str] = []
    skipping_header = True
    for line in lines:
        if skipping_header and (
            line.startswith(f"{comment_prefix} AUTO-GENERATED")
            or line.startswith(f"{comment_prefix} {SPEC_HASH_MARKER}")
            or line.strip() == ""
        ):
            continue
        skipping_header = False
        out.append(line)
    return "\n".join(out).rstrip() + "\n"


def eject_module(module_name: str, project_root: Path) -> EjectResult:
    """Move a generated module out of `generated/`, strip headers, and unlink from CLI."""
    if not SNAKE_RE.match(module_name):
        raise ValueError(f"Invalid module name: {module_name!r}")

    root = project_root.resolve()
    backend_root = _safe_resolve_under(root, "backend")
    src_backend_dir = _safe_resolve_under(backend_root, Path("generated") / module_name)
    if not src_backend_dir.is_dir():
        raise FileNotFoundError(f"Generated module directory not found: {src_backend_dir}")

    dest_backend_dir = _safe_resolve_under(backend_root, module_name)
    if dest_backend_dir.exists():
        raise FileExistsError(f"Eject destination already exists: {dest_backend_dir}")

    dest_backend_dir.mkdir(parents=True, exist_ok=True)
    updated: list[Path] = []
    old_import = f"generated.{module_name}"

    for item in sorted(src_backend_dir.iterdir()):
        if item.name == ".jigspec_meta.json" or item.name == "__pycache__":
            continue
        if item.is_file() and item.suffix == ".py":
            cleaned = _strip_generated_headers(item.read_text(encoding="utf-8"), comment_prefix="#")
            cleaned = cleaned.replace(old_import, module_name)
            target = dest_backend_dir / item.name
            target.write_text(cleaned, encoding="utf-8")
            updated.append(target)
        elif item.is_dir() and item.name == "templates":
            dest_tpls = dest_backend_dir / "templates"
            shutil.copytree(item, dest_tpls)
            for html_file in sorted(dest_tpls.glob("*.html")):
                updated.append(html_file)

    shutil.rmtree(src_backend_dir)

    # Rewrite references in handlers/<module>.py, runtime/, and main.py if present.
    candidate_files: list[Path] = [
        backend_root / "handlers" / f"{module_name}.py",
        backend_root / "main.py",
    ]
    runtime_dir = backend_root / "runtime"
    if runtime_dir.is_dir():
        candidate_files.extend(sorted(runtime_dir.glob("*.py")))

    for candidate in candidate_files:
        if candidate.is_file():
            content = candidate.read_text(encoding="utf-8")
            new_content = content.replace(old_import, module_name)
            if new_content != content:
                candidate.write_text(new_content, encoding="utf-8")
                updated.append(candidate)

    # Move frontend API client out of src/generated/api/ into src/api/ if present.
    frontend_src = _safe_resolve_under(
        root, Path("frontend/src/generated/api") / f"{module_name}.ts"
    )
    frontend_dest: Path | None = None
    if frontend_src.is_file():
        frontend_dest = _safe_resolve_under(root, Path("frontend/src/api") / f"{module_name}.ts")
        frontend_dest.parent.mkdir(parents=True, exist_ok=True)
        cleaned_ts = _strip_generated_headers(
            frontend_src.read_text(encoding="utf-8"), comment_prefix="//"
        )
        frontend_dest.write_text(cleaned_ts, encoding="utf-8")
        frontend_src.unlink()
        updated.append(frontend_dest)

        # Update imports in frontend/src/*.tsx if present
        frontend_root = _safe_resolve_under(root, "frontend/src")
        for ts_file in frontend_root.rglob("*.ts*"):
            if ts_file == frontend_dest:
                continue
            text = ts_file.read_text(encoding="utf-8")
            replaced = text.replace(
                f"./generated/api/{module_name}", f"./api/{module_name}"
            )
            if replaced != text:
                ts_file.write_text(replaced, encoding="utf-8")
                updated.append(ts_file)

    # Move generated Python SDK client out of sdk/generated/ into sdk/ if present.
    sdk_src = _safe_resolve_under(root, Path("sdk/generated") / f"{module_name}_client.py")
    sdk_dest: Path | None = None
    if sdk_src.is_file():
        sdk_dest = _safe_resolve_under(root, Path("sdk") / f"{module_name}_client.py")
        sdk_dest.parent.mkdir(parents=True, exist_ok=True)
        cleaned_sdk = _strip_generated_headers(
            sdk_src.read_text(encoding="utf-8"), comment_prefix="#"
        )
        sdk_dest.write_text(cleaned_sdk, encoding="utf-8")
        sdk_src.unlink()
        updated.append(sdk_dest)

    _record_ejected(root, module_name)
    return EjectResult(
        module=module_name,
        backend_dest=dest_backend_dir,
        frontend_dest=frontend_dest,
        sdk_dest=sdk_dest,
        updated_files=updated,
    )


def route_has_effect(route: RouteSpec, effect: str) -> bool:
    return effect in route.effects
