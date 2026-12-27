"""Deterministic Python & TypeScript code generator with SHA-256 tracking."""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, cast

from jinja2 import BaseLoader, ChoiceLoader, Environment, FileSystemLoader, PackageLoader
from pydantic import BaseModel, Field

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
class ScaffoldResult:
    """Summary of scaffolding editable runtime adapters outside `generated/`."""

    project_root: Path
    written: list[Path]
    skipped: list[Path]


class DriftIssue(BaseModel):
    """Single drift or staleness finding reported by `jigspec check`."""

    kind: Literal["missing", "drifted", "missing_handler", "stale_handler"]
    file: str
    message: str


class DriftReport(BaseModel):
    """Structured outcome of `jigspec check` for a single `.spec.yaml`."""

    ok: bool
    module: str
    spec_sha256: str
    issues: list[DriftIssue] = Field(default_factory=list[DriftIssue])

    def to_compact_json(self) -> str:
        return self.model_dump_json(exclude_none=True)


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


_SCALAR_PY_MAP = {
    "uuid": "str",
    "str": "str",
    "int": "int",
    "float": "float",
    "decimal": "Decimal",
    "bool": "bool",
    "datetime": "datetime",
}

_SCALAR_TS_MAP = {
    "uuid": "string",
    "str": "string",
    "int": "number",
    "float": "number",
    "decimal": "string",
    "bool": "boolean",
    "datetime": "string",
}

_OP_MAP = {
    "gt": ">",
    "gte": ">=",
    "lt": "<",
    "lte": "<=",
    "neq": "!=",
}


def op_symbol(op: str) -> str:
    return _OP_MAP[op]


def py_type(
    field: FieldSpec | RouteInputField,
    entity_name: str = "",
    *,
    ref_suffix: str = "Schema",
) -> str:
    if field.type == "list":
        if field.items_ref is not None:
            return f"list[{field.items_ref}{ref_suffix}]"
        item_t = field.items_type or "str"
        if item_t == "enum":
            literals = ", ".join(repr(v) for v in field.values)
            return f"list[Literal[{literals}]]"
        return f"list[{_SCALAR_PY_MAP[item_t]}]"
    if field.type == "dict":
        if field.value_type is None:
            return "dict[str, object]"
        if field.value_type == "enum":
            literals = ", ".join(repr(v) for v in field.values)
            return f"dict[str, Literal[{literals}]]"
        return f"dict[str, {_SCALAR_PY_MAP[field.value_type]}]"
    if field.type == "ref":
        return f"{field.ref}{ref_suffix}"
    if field.type == "enum":
        if entity_name:
            return f"{entity_name}{to_pascal(field.name)}"
        literals = ", ".join(repr(v) for v in field.values)
        return f"Literal[{literals}]"
    return _SCALAR_PY_MAP[field.type]


def sa_py_type(field: FieldSpec) -> str:
    """Python annotation type for SQLAlchemy `Mapped[...]` columns."""
    if field.type == "list":
        if field.items_ref is not None:
            return "list[dict[str, object]]"
        item_t = field.items_type or "str"
        if item_t == "enum":
            return "list[str]"
        return f"list[{_SCALAR_PY_MAP[item_t]}]"
    if field.type == "dict":
        if field.value_type is None:
            return "dict[str, object]"
        if field.value_type == "enum":
            return "dict[str, str]"
        return f"dict[str, {_SCALAR_PY_MAP[field.value_type]}]"
    if field.type == "ref":
        return "dict[str, object]"
    if field.type == "enum":
        return "str"
    return _SCALAR_PY_MAP[field.type]


def pk_py_type(entity: EntitySpec) -> str:
    pk = entity.pk_field()
    if pk is None:
        return "str"
    return "str" if pk.type == "enum" else py_type(pk)


def ts_type(field: FieldSpec | RouteInputField, entity_name: str = "") -> str:
    if field.type == "list":
        if field.items_ref is not None:
            return f"{field.items_ref}[]"
        item_t = field.items_type or "str"
        if item_t == "enum":
            union = " | ".join(f'"{v}"' for v in field.values)
            return f"({union})[]"
        return f"{_SCALAR_TS_MAP[item_t]}[]"
    if field.type == "dict":
        if field.value_type is None:
            return "Record<string, unknown>"
        if field.value_type == "enum":
            union = " | ".join(f'"{v}"' for v in field.values)
            return f"Record<string, {union}>"
        return f"Record<string, {_SCALAR_TS_MAP[field.value_type]}>"
    if field.type == "ref":
        return field.ref or "unknown"
    if field.type == "enum":
        if entity_name:
            return f"{entity_name}{to_pascal(field.name)}"
        return " | ".join(f'"{v}"' for v in field.values)
    return _SCALAR_TS_MAP[field.type]


def ts_path_expr(route: RouteSpec) -> str:
    """Interpolate `{param}` placeholders into TypeScript template literal expressions."""
    expr = route.path
    for pp in route.path_params:
        expr = expr.replace(
            "{" + pp.name + "}",
            f"${{encodeURIComponent(String({pp.name}))}}",
        )
    return expr


def py_path_expr(route: RouteSpec) -> str:
    """Interpolate `{param}` placeholders into URL-encoded Python f-string expressions."""
    expr = route.path
    for pp in route.path_params:
        expr = expr.replace(
            "{" + pp.name + "}",
            f"{{quote(str({pp.name}), safe='')}}",
        )
    return expr


def sa_column_type(field: FieldSpec) -> str:
    if field.type in ("list", "dict", "ref"):
        return "JSON"
    if field.type == "uuid":
        return "String(36)"
    if field.type == "str":
        length = field.max_length or 255
        return f"String({length})"
    if field.type == "enum":
        max_len = max((len(v) for v in field.values), default=32)
        return f"String({max(max_len, 32)})"
    if field.type == "decimal":
        precision = field.precision if field.precision is not None else 18
        scale = field.scale if field.scale is not None else 4
        return f"Numeric({precision}, {scale})"
    mapping = {
        "int": "Integer",
        "float": "Float",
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
    if field.default is not None:
        parts.insert(0, f"default={field.default!r}")
    elif not field.required:
        parts.insert(0, "default=None")
    return ", ".join(parts)


def _scalar_hypothesis_strategy(scalar_type: str, values: list[str] | None = None) -> str:
    item_strat_map = {
        "str": (
            "st.text(\n"
            "            alphabet=st.characters(min_codepoint=97, max_codepoint=122),\n"
            "            min_size=1,\n"
            "            max_size=12,\n"
            "        )"
        ),
        "uuid": "st.uuids().map(str)",
        "int": "st.integers(min_value=0, max_value=1000)",
        "float": (
            "st.floats(\n"
            "            min_value=0.0,\n"
            "            max_value=1000.0,\n"
            "            allow_nan=False,\n"
            "            allow_infinity=False,\n"
            "        )"
        ),
        "decimal": (
            "st.decimals(\n"
            '            min_value=Decimal("0.00"),\n'
            '            max_value=Decimal("100.00"),\n'
            "            allow_nan=False,\n"
            "            allow_infinity=False,\n"
            "            places=2,\n"
            "        )"
        ),
        "bool": "st.booleans()",
        "enum": f"st.sampled_from({(values or [])!r})",
        "datetime": "st.datetimes()",
    }
    return item_strat_map[scalar_type]


def _entity_builds_strategy(
    entity_name: str,
    entities_by_name: dict[str, EntitySpec],
) -> str:
    ent = entities_by_name[entity_name]
    args = [
        f"{f.name}={hypothesis_strategy(f, entities_by_name)}"
        for f in ent.public_fields()
    ]
    return f"st.builds({entity_name}Schema, {', '.join(args)})"


def hypothesis_strategy(
    field: FieldSpec | RouteInputField,
    entities_by_name: dict[str, EntitySpec] | None = None,
) -> str:
    ent_map = entities_by_name or {}
    base: str
    if field.type == "str":
        min_size = field.min_length if field.min_length is not None else 1
        max_size = min(field.max_length, 32) if field.max_length is not None else 32
        base = (
            "st.text(\n"
            "        alphabet=st.characters(min_codepoint=97, max_codepoint=122),\n"
            f"        min_size={min_size},\n"
            f"        max_size={max_size},\n"
            "    )"
        )
    elif field.type == "uuid":
        base = "st.uuids().map(str)"
    elif field.type == "int":
        min_v = int(field.gt + 1) if field.gt is not None else (
            int(field.ge) if field.ge is not None else 0
        )
        max_v = int(field.lt - 1) if field.lt is not None else (
            int(field.le) if field.le is not None else 10_000
        )
        base = f"st.integers(min_value={min_v}, max_value={max_v})"
    elif field.type == "float":
        min_v = field.gt if field.gt is not None else (
            field.ge if field.ge is not None else 0.0
        )
        exclude_min = field.gt is not None
        max_v = field.lt if field.lt is not None else (
            field.le if field.le is not None else 100_000.0
        )
        exclude_max = field.lt is not None
        base = (
            "st.floats(\n"
            f"        min_value={min_v},\n"
            f"        max_value={max_v},\n"
            f"        exclude_min={exclude_min},\n"
            f"        exclude_max={exclude_max},\n"
            "        allow_nan=False,\n"
            "        allow_infinity=False,\n"
            "    )"
        )
    elif field.type == "decimal":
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
        base = (
            "st.decimals(\n"
            f'        min_value=Decimal("{min_raw:.2f}"),\n'
            f'        max_value=Decimal("{max_raw:.2f}"),\n'
            "        allow_nan=False,\n"
            "        allow_infinity=False,\n"
            "        places=2,\n"
            "    )"
        )
    elif field.type == "list":
        if field.items_ref is not None:
            inner = _entity_builds_strategy(field.items_ref, ent_map)
        else:
            inner = _scalar_hypothesis_strategy(field.items_type or "str", field.values)
        min_items = field.min_length if field.min_length is not None else 0
        max_items = min(field.max_length, 8) if field.max_length is not None else 5
        base = (
            f"st.lists(\n"
            f"        {inner},\n"
            f"        min_size={min_items},\n"
            f"        max_size={max_items},\n"
            "    )"
        )
    elif field.type == "dict":
        val_strat = (
            _scalar_hypothesis_strategy(field.value_type, field.values)
            if field.value_type is not None
            else _scalar_hypothesis_strategy("str")
        )
        min_items = field.min_length if field.min_length is not None else 0
        max_items = min(field.max_length, 6) if field.max_length is not None else 4
        key_strat = (
            "st.text(\n"
            "            alphabet=st.characters(min_codepoint=97, max_codepoint=122),\n"
            "            min_size=1,\n"
            "            max_size=8,\n"
            "        )"
        )
        base = (
            f"st.dictionaries(\n"
            f"        keys={key_strat},\n"
            f"        values={val_strat},\n"
            f"        min_size={min_items},\n"
            f"        max_size={max_items},\n"
            "    )"
        )
    elif field.type == "ref" and field.ref is not None:
        base = _entity_builds_strategy(field.ref, ent_map)
    elif field.type == "bool":
        base = "st.booleans()"
    elif field.type == "enum":
        base = f"st.sampled_from({field.values!r})"
    else:
        base = "st.datetimes()"

    if not field.required and field.default is None:
        return f"st.one_of(\n        st.none(),\n        {base},\n    )"
    return base


def _safe_resolve_under(base: Path, relative: str | Path) -> Path:
    base_resolved = base.resolve()
    target = (base_resolved / relative).resolve()
    if not target.is_relative_to(base_resolved):
        raise ValueError(f"Path escapes project boundary: {target}")
    return target


def _isort_names(names: list[str]) -> list[str]:
    return sorted(names, key=lambda s: (not s.isupper(), s.lower(), s))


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
    env.filters["py_repr"] = repr
    return env


def _build_context(spec: ModuleSpec, spec_sha256: str) -> dict[str, Any]:
    entities_by_name: dict[str, EntitySpec] = {e.name: e for e in spec.entities}
    all_effects: set[str] = set()
    for route in spec.routes:
        all_effects.update(route.effects)

    invariants_by_route: dict[str, list[Any]] = {r.name: [] for r in spec.routes}
    for inv in spec.invariants:
        invariants_by_route[inv.route].append(inv)

    ordered_entities = spec.ordered_entities()
    persisted_entities = spec.persisted_entities()

    def _uses_type(f: FieldSpec | RouteInputField, t: str) -> bool:
        return (
            f.type == t
            or (f.type == "list" and f.items_type == t)
            or (f.type == "dict" and f.value_type == t)
        )

    def _collect_ref_schemas(fields: list[RouteInputField], acc: set[str]) -> None:
        for f in fields:
            ref_name = f.ref or f.items_ref
            if ref_name is not None and ref_name not in acc:
                acc.add(ref_name)
                for ef in entities_by_name[ref_name].public_fields():
                    sub_ref = ef.ref or ef.items_ref
                    if sub_ref is not None and sub_ref not in acc:
                        acc.add(sub_ref)

    test_ref_entities: set[str] = set()
    for r in spec.routes:
        if invariants_by_route[r.name]:
            route_fields = [*r.path_params, *r.effective_query_params(), *r.input]
            _collect_ref_schemas(route_fields, test_ref_entities)

    def _uses_type_in_tests(t: str) -> bool:
        for r in spec.routes:
            if not invariants_by_route[r.name]:
                continue
            for f in (*r.path_params, *r.effective_query_params(), *r.input):
                if _uses_type(f, t):
                    return True
        for ref_name in test_ref_entities:
            for ef in entities_by_name[ref_name].public_fields():
                if _uses_type(ef, t):
                    return True
        return False

    needs_datetime = any(
        _uses_type(f, "datetime")
        for e in spec.entities
        for f in e.fields
    ) or any(
        _uses_type(f, "datetime")
        for r in spec.routes
        for f in (*r.path_params, *r.effective_query_params(), *r.input)
    )

    needs_decimal = any(
        _uses_type(f, "decimal")
        for e in spec.entities
        for f in e.fields
    ) or any(
        _uses_type(f, "decimal")
        for r in spec.routes
        for f in (*r.path_params, *r.effective_query_params(), *r.input)
    )

    needs_decimal_in_tests = _uses_type_in_tests("decimal") or any(
        inv.check.kind == "field_max_decimal_places"
        for inv in spec.invariants
    )

    needs_literal_in_tests = _uses_type_in_tests("enum")
    needs_datetime_in_tests = _uses_type_in_tests("datetime")

    needs_literal = any(
        _uses_type(f, "enum")
        for e in spec.entities
        for f in e.public_fields()
    ) or any(
        _uses_type(f, "enum")
        for r in spec.routes
        for f in (*r.path_params, *r.effective_query_params(), *r.input)
    )

    needs_auth = any(r.auth != "none" for r in spec.routes)
    needs_auth_in_tests = any(
        r.auth != "none" for r in spec.routes if invariants_by_route[r.name]
    )
    needs_optional_auth = any(r.auth == "optional" for r in spec.routes)
    needs_user_auth = any(r.auth == "authenticated" for r in spec.routes)
    needs_admin_auth = any(r.auth == "admin" for r in spec.routes)
    paginated_entities = sorted({r.output for r in spec.routes if r.paginated and r.output})
    needs_fk = any(f.foreign_key is not None for e in persisted_entities for f in e.fields)
    needs_indexes = any(bool(e.indexes) for e in persisted_entities)
    needs_preconditions = any(bool(r.preconditions) for r in spec.routes)
    needs_preconditions_in_tests = any(
        bool(r.preconditions) for r in spec.routes if invariants_by_route[r.name]
    )
    needs_decimal_in_contract = any(
        e.field_map()[lf].type == "decimal"
        for e in persisted_entities
        for lf in (*e.lookup_fields, *e.filter_fields)
    )
    needs_datetime_in_contract = any(
        e.field_map()[lf].type == "datetime"
        for e in persisted_entities
        for lf in (*e.lookup_fields, *e.filter_fields)
    )

    prefix = f"{spec.paths.import_prefix}." if spec.paths.import_prefix else ""
    gen_pkg = f"{prefix}generated.{spec.module}"
    handlers_pkg = f"{prefix}handlers.{spec.module}"
    runtime_pkg = f"{prefix}runtime"

    primary_entity = spec.entities[0]
    create_route = next((r for r in spec.routes if r.method == "POST"), None)
    list_route = next((r for r in spec.routes if r.method == "GET" and r.output_many), None)

    return {
        "spec": spec,
        "target": spec.target,
        "async_mode": spec.async_mode,
        "module": spec.module,
        "module_pascal": to_pascal(spec.module),
        "spec_sha256": spec_sha256,
        "gen_pkg": gen_pkg,
        "handlers_pkg": handlers_pkg,
        "runtime_pkg": runtime_pkg,
        "entities": ordered_entities,
        "persisted_entities": persisted_entities,
        "primary_entity": primary_entity,
        "create_route": create_route,
        "list_route": list_route,
        "entities_by_name": entities_by_name,
        "test_ref_entities": sorted(test_ref_entities),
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
        "needs_auth": needs_auth,
        "needs_auth_in_tests": needs_auth_in_tests,
        "needs_optional_auth": needs_optional_auth,
        "needs_user_auth": needs_user_auth,
        "needs_admin_auth": needs_admin_auth,
        "paginated_entities": paginated_entities,
        "needs_fk": needs_fk,
        "needs_indexes": needs_indexes,
        "needs_preconditions": needs_preconditions,
        "needs_preconditions_in_tests": needs_preconditions_in_tests,
        "needs_decimal_in_contract": needs_decimal_in_contract,
        "needs_datetime_in_contract": needs_datetime_in_contract,
        "py_type": py_type,
        "sa_py_type": sa_py_type,
        "pk_py_type": pk_py_type,
        "ts_type": ts_type,
        "ts_path_expr": ts_path_expr,
        "py_path_expr": py_path_expr,
        "sa_column_type": sa_column_type,
        "pydantic_field_args": pydantic_field_args,
        "hypothesis_strategy": hypothesis_strategy,
        "op_symbol": op_symbol,
        "isort_names": _isort_names,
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


def _format_from_import(module: str, names: list[str]) -> list[str]:
    unique = sorted(set(names))
    if not unique:
        return []
    single = f"from {module} import {', '.join(unique)}"
    if len(single) <= 100:
        return [single]
    return [f"from {module} import (", *(f"    {name}," for name in unique), ")"]


def render_handler_stub(spec: ModuleSpec, spec_sha256: str) -> str:
    """Render a minimal type-safe, Ruff-clean stub handler for `--no-llm` mode."""
    prefix = f"{spec.paths.import_prefix}." if spec.paths.import_prefix else ""
    gen_pkg = f"{prefix}generated.{spec.module}"

    lines: list[str] = [
        f"# {SPEC_HASH_MARKER} {spec_sha256}",
        f'"""Business logic handlers for the {spec.module} module (LLM sandbox)."""',
        "",
        "from __future__ import annotations",
        "",
    ]

    needs_stub_literal = any(
        f.type == "enum" or f.items_type == "enum" or f.value_type == "enum"
        for r in spec.routes
        for f in (*r.path_params, *r.effective_query_params())
    )
    needs_stub_datetime = any(
        f.type == "datetime" or f.items_type == "datetime"
        for r in spec.routes
        for f in (*r.path_params, *r.effective_query_params())
    )
    needs_stub_decimal = any(
        f.type == "decimal" or f.items_type == "decimal"
        for r in spec.routes
        for f in (*r.path_params, *r.effective_query_params())
    )
    if needs_stub_datetime:
        lines.append("from datetime import datetime")
    if needs_stub_decimal:
        lines.append("from decimal import Decimal")
    if needs_stub_literal:
        lines.append("from typing import Literal")
    if needs_stub_datetime or needs_stub_decimal or needs_stub_literal:
        lines.append("")

    contract_imports: list[str] = []
    schema_imports: list[str] = []
    if any(r.auth != "none" for r in spec.routes):
        contract_imports.append("Actor")
    for route in spec.routes:
        contract_imports.append(f"{to_pascal(route.name)}Effects")
        if route.input:
            schema_imports.append(f"{to_pascal(route.name)}Input")
        if route.output is not None:
            out_name = f"{route.output}Page" if route.paginated else f"{route.output}Schema"
            schema_imports.append(out_name)

    lines.extend(_format_from_import(f"{gen_pkg}.contract", contract_imports))
    lines.extend(_format_from_import(f"{gen_pkg}.schema", schema_imports))

    for route in spec.routes:
        if route.output is None:
            return_type = "None"
        elif route.paginated:
            return_type = f"{route.output}Page"
        elif route.output_many:
            return_type = f"list[{route.output}Schema]"
        else:
            return_type = f"{route.output}Schema"
        effects_type = f"{to_pascal(route.name)}Effects"

        params: list[str] = []
        for pp in route.path_params:
            params.append(f"{pp.name}: {py_type(pp)}")
        if route.input:
            params.append(f"payload: {to_pascal(route.name)}Input")
        for qp in route.effective_query_params():
            if qp.default is not None:
                qp_t = py_type(qp)
            else:
                qp_t = py_type(qp) if qp.required else f"{py_type(qp)} | None"
            params.append(f"{qp.name}: {qp_t}")
        if route.auth == "optional":
            params.append("actor: Actor | None")
        elif route.auth != "none":
            params.append("actor: Actor")
        params.append(f"effects: {effects_type}")

        fn_kw = "async def" if spec.async_mode else "def"
        lines.append("")
        lines.append("")
        sig = f"{fn_kw} handle_{route.name}({', '.join(params)}) -> {return_type}:"
        if len(sig) <= 100:
            lines.append(sig)
        else:
            lines.append(f"{fn_kw} handle_{route.name}(")
            for p in params:
                lines.append(f"    {p},")
            lines.append(f") -> {return_type}:")
        lines.append(f'    """Implement {route.method} {route.path}."""')
        lines.append(
            f'    raise NotImplementedError("Handler handle_{route.name} is not implemented yet")'
        )

    return "\n".join(lines) + "\n"


def init_project(project_dir: Path, target: str = "python-domain") -> list[Path]:
    """Bootstrap specs/, AGENTS.md, and pyrightconfig.json in a new or existing repo."""
    root = project_dir.resolve()
    root.mkdir(parents=True, exist_ok=True)
    created: list[Path] = []

    specs_dir = root / "specs"
    specs_dir.mkdir(exist_ok=True)

    sample_spec = specs_dir / "example.spec.yaml"
    if not sample_spec.exists():
        sample_spec.write_text(
            f"""module: items
version: 1
target: {target}

paths:
  backend: backend

entities:
  - name: Item
    table: items
    fields:
      - name: id
        type: uuid
        primary_key: true
        generated: true
      - name: name
        type: str
        min_length: 1
        max_length: 120
      - name: active
        type: bool
        default: true

routes:
  - name: create_item
    method: {"CALL" if target == "python-domain" else "POST"}
    {"path: /items" if target != "python-domain" else ""}
    status_code: 201
    summary: Create a new item
    input:
      - name: name
        type: str
        min_length: 1
        max_length: 120
    output: Item
    effects: {"[]" if target == "python-domain" else "[db.tx]"}

invariants:
  - name: item_active_by_default
    route: create_item
    description: Created items start active
    check:
      kind: field_eq
      field: active
      value: true
""",
            encoding="utf-8",
        )
        created.append(sample_spec)

    agents_md = root / "AGENTS.md"
    if not agents_md.exists():
        agents_md.write_text(
            "# AGENTS.md — Rules for Using `jigspec`\n\n"
            "1. **Never edit `generated/`**: edit `.spec.yaml` and run `jigspec build <spec>`.\n"
            "2. **Keep `.spec.yaml` declarative**: entities, routes, effects, invariants only.\n"
            "3. **Write logic only in `handlers/<module>.py`**: obey the injected `Effects`.\n"
            "4. **No direct I/O in handlers**: raise domain errors (`NotFoundError`, etc.).\n"
            "5. **Always verify via CLI**: run `jigspec verify <spec>` before finishing.\n"
            "6. **Need an escape hatch?** Run `jigspec eject <module> --project-dir .`.\n",
            encoding="utf-8",
        )
        created.append(agents_md)

    pyright_cfg = root / "pyrightconfig.json"
    if not pyright_cfg.exists():
        pyright_cfg.write_text(
            json.dumps(
                {
                    "pythonVersion": "3.12",
                    "typeCheckingMode": "strict",
                    "include": ["backend"],
                    "executionEnvironments": [{"root": "backend", "extraPaths": ["backend"]}],
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        created.append(pyright_cfg)

    return created


def _render_deterministic_files(
    spec: ModuleSpec,
    project_root: Path,
    backend_root: Path,
    generated_root: Path,
    generated_dir: Path,
    spec_sha256: str,
    *,
    templates_dir: Path | None = None,
) -> tuple[dict[Path, str], Path | None, Path | None]:
    """Render all deterministic files for a spec in memory without touching disk."""
    frontend_file: Path | None = None
    sdk_file: Path | None = None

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
        # Targets backed by FastAPI + SQLAlchemy 2.0 (only emit model.py if persisted entities)
        if spec.persisted_entities():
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

    _ = backend_root
    return rendered_files, frontend_file, sdk_file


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

    prev_hash = get_previous_spec_hash(generated_dir)
    handler_hash = get_handler_spec_hash(handler_path)
    spec_changed = (prev_hash != spec_sha256) or (handler_hash != spec_sha256)

    rendered_files, frontend_file, sdk_file = _render_deterministic_files(
        spec,
        project_root,
        backend_root,
        generated_root,
        generated_dir,
        spec_sha256,
        templates_dir=templates_dir,
    )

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


def scaffold_runtime(
    spec: ModuleSpec,
    spec_path: Path,
    *,
    force: bool = False,
    templates_dir: Path | None = None,
) -> ScaffoldResult:
    """Scaffold editable concrete runtime adapters (`runtime/` + `main.py`) once."""
    project_root = resolve_project_root(spec_path)
    spec_sha256 = spec.canonical_sha256()
    backend_root = _safe_resolve_under(project_root, spec.paths.backend)
    runtime_dir = _safe_resolve_under(backend_root, "runtime")

    env = _make_jinja_env(templates_dir=templates_dir)
    ctx = _build_context(spec, spec_sha256)

    candidates: dict[Path, str] = {
        runtime_dir / "__init__.py": '"""Editable concrete runtime adapters."""\n',
        runtime_dir / "effects.py": env.get_template("runtime/effects.py.j2").render(**ctx),
    }

    if spec.target != "python-domain":
        if spec.persisted_entities():
            candidates[runtime_dir / "db.py"] = env.get_template("runtime/db.py.j2").render(**ctx)
        if ctx["needs_auth"]:
            candidates[runtime_dir / "auth.py"] = env.get_template("runtime/auth.py.j2").render(
                **ctx
            )
        candidates[backend_root / "main.py"] = env.get_template("runtime/main.py.j2").render(**ctx)

    written: list[Path] = []
    skipped: list[Path] = []
    for path, content in candidates.items():
        if path.exists() and not force:
            skipped.append(path)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        written.append(path)

    return ScaffoldResult(project_root=project_root, written=written, skipped=skipped)


def check_spec(
    spec: ModuleSpec,
    spec_path: Path,
    *,
    templates_dir: Path | None = None,
) -> DriftReport:
    """Check whether generated files and handler hash match `.spec.yaml` without writing."""
    project_root = resolve_project_root(spec_path)
    spec_sha256 = spec.canonical_sha256()
    if is_module_ejected(project_root, spec.module):
        return DriftReport(ok=True, module=spec.module, spec_sha256=spec_sha256, issues=[])

    backend_root = _safe_resolve_under(project_root, spec.paths.backend)
    generated_root = _safe_resolve_under(backend_root, "generated")
    generated_dir = _safe_resolve_under(generated_root, spec.module)
    handler_path = _safe_resolve_under(backend_root, Path("handlers") / f"{spec.module}.py")

    rendered_files, _, _ = _render_deterministic_files(
        spec,
        project_root,
        backend_root,
        generated_root,
        generated_dir,
        spec_sha256,
        templates_dir=templates_dir,
    )

    issues: list[DriftIssue] = []
    for path, expected in rendered_files.items():
        rel = str(path.relative_to(project_root))
        if not path.is_file():
            issues.append(
                DriftIssue(
                    kind="missing",
                    file=rel,
                    message="Generated file is missing; run `jigspec build`.",
                )
            )
        else:
            actual = path.read_text(encoding="utf-8")
            if actual != expected:
                issues.append(
                    DriftIssue(
                        kind="drifted",
                        file=rel,
                        message=(
                            "Generated file differs from `.spec.yaml` output "
                            "(manual edit in generated/ or stale build)."
                        ),
                    )
                )

    rel_handler = str(handler_path.relative_to(project_root))
    if not handler_path.is_file():
        issues.append(
            DriftIssue(
                kind="missing_handler",
                file=rel_handler,
                message="Handler file does not exist.",
            )
        )
    else:
        handler_hash = get_handler_spec_hash(handler_path)
        if handler_hash != spec_sha256:
            issues.append(
                DriftIssue(
                    kind="stale_handler",
                    file=rel_handler,
                    message=(
                        f"Handler spec hash ({handler_hash or 'missing'}) does not match "
                        f"current spec ({spec_sha256[:12]})."
                    ),
                )
            )

    return DriftReport(
        ok=len(issues) == 0,
        module=spec.module,
        spec_sha256=spec_sha256,
        issues=issues,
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
