"""OpenAPI 3.x (JSON/YAML) to `.spec.yaml` draft importer for incremental adoption."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import cast

import yaml

from jigspec.spec_schema import (
    ENUM_VALUE_RE,
    ModuleSpec,
    TargetName,
)

_NON_ALNUM_RE = re.compile(r"[^a-zA-Z0-9]+")
_CAMEL_1_RE = re.compile(r"(.)([A-Z][a-z]+)")
_CAMEL_2_RE = re.compile(r"([a-z0-9])([A-Z])")
_PATH_PARAM_RE = re.compile(r"\{([^}]+)\}")

_SUPPORTED_METHODS = ("get", "post", "put", "patch", "delete")


def _as_dict(value: object) -> dict[str, object]:
    if isinstance(value, dict):
        return cast(dict[str, object], value)
    return {}


def _as_list(value: object) -> list[object]:
    if isinstance(value, list):
        return cast(list[object], value)
    return []


def _to_snake(name: str) -> str:
    step1 = _CAMEL_1_RE.sub(r"\1_\2", name)
    step2 = _CAMEL_2_RE.sub(r"\1_\2", step1)
    cleaned = _NON_ALNUM_RE.sub("_", step2).strip("_").lower()
    if not cleaned:
        return "field"
    if cleaned[0].isdigit():
        return f"f_{cleaned}"
    return cleaned


def _to_pascal(name: str) -> str:
    parts = [p for p in _NON_ALNUM_RE.split(_CAMEL_1_RE.sub(r"\1_\2", name)) if p]
    joined = "".join(p[0].upper() + p[1:] for p in parts if p)
    if not joined:
        return "Resource"
    if joined[0].isdigit():
        return f"Entity{joined}"
    return joined


def _resolve_ref(doc: dict[str, object], obj: dict[str, object]) -> dict[str, object]:
    ref = obj.get("$ref")
    if not isinstance(ref, str) or not ref.startswith("#/"):
        return obj
    current: object = doc
    for part in ref[2:].split("/"):
        mapping = _as_dict(current)
        if not mapping:
            return {}
        current = mapping.get(part)
    resolved = _as_dict(current)
    if "$ref" in resolved:
        return _resolve_ref(doc, resolved)
    return resolved


def _ref_schema_name(obj: dict[str, object]) -> str | None:
    ref = obj.get("$ref")
    if isinstance(ref, str) and ref.startswith("#/components/schemas/"):
        return _to_pascal(ref.rsplit("/", 1)[-1])
    return None


def _unwrap_nullable(
    doc: dict[str, object],
    raw: dict[str, object],
) -> tuple[dict[str, object], bool]:
    """Unwrap OpenAPI 3.1 `anyOf: [T, {type: null}]` or 3.0 `nullable: true`."""
    schema = _resolve_ref(doc, raw)
    nullable = bool(schema.get("nullable", False))
    any_of = _as_list(schema.get("anyOf"))
    if any_of:
        non_null: list[dict[str, object]] = []
        for branch_obj in any_of:
            branch = _as_dict(branch_obj)
            resolved_b = _resolve_ref(doc, branch)
            if resolved_b.get("type") == "null":
                nullable = True
            else:
                non_null.append(branch)
        if len(non_null) == 1:
            return non_null[0], nullable
    return raw, nullable


def _map_scalar_type(schema: dict[str, object]) -> tuple[str, list[str]]:
    raw_enum = _as_list(schema.get("enum"))
    if raw_enum:
        vals = [str(v) for v in raw_enum if ENUM_VALUE_RE.match(str(v))]
        if vals:
            return "enum", vals

    t = schema.get("type")
    fmt = schema.get("format")
    if t == "integer":
        return "int", []
    if t == "number":
        return "float", []
    if t == "boolean":
        return "bool", []
    if t == "string":
        if fmt == "uuid":
            return "uuid", []
        if fmt in ("date-time", "date"):
            return "datetime", []
        return "str", []
    return "str", []


def _schema_to_field_dict(
    doc: dict[str, object],
    raw_name: str,
    raw_schema: dict[str, object],
    *,
    required: bool,
    known_entities: set[str],
    allow_refs: bool = True,
) -> dict[str, object]:
    unwrapped, nullable = _unwrap_nullable(doc, raw_schema)
    eff_required = required and not nullable
    ref_name = _ref_schema_name(unwrapped)
    resolved = _resolve_ref(doc, unwrapped)

    field: dict[str, object] = {"name": _to_snake(raw_name)}
    if not eff_required:
        field["required"] = False

    if allow_refs and ref_name is not None and ref_name in known_entities:
        field["type"] = "ref"
        field["ref"] = ref_name
        return field

    schema_type = resolved.get("type")
    if schema_type == "array":
        items_raw = _as_dict(resolved.get("items"))
        items_unwrapped, _ = _unwrap_nullable(doc, items_raw)
        items_ref = _ref_schema_name(items_unwrapped)
        field["type"] = "list"
        if allow_refs and items_ref is not None and items_ref in known_entities:
            field["items_ref"] = items_ref
        else:
            item_t, item_vals = _map_scalar_type(_resolve_ref(doc, items_unwrapped))
            field["items_type"] = item_t
            if item_vals:
                field["values"] = item_vals
        return field

    if schema_type == "object" and "additionalProperties" in resolved:
        field["type"] = "dict"
        add_props_dict = _as_dict(resolved.get("additionalProperties"))
        if add_props_dict:
            val_t, val_vals = _map_scalar_type(_resolve_ref(doc, add_props_dict))
            field["value_type"] = val_t
            if val_vals:
                field["values"] = val_vals
        return field

    scalar_t, enum_vals = _map_scalar_type(resolved)
    field["type"] = scalar_t
    if enum_vals:
        field["values"] = enum_vals

    if scalar_t == "str":
        if isinstance(resolved.get("minLength"), int):
            field["min_length"] = resolved["minLength"]
        if isinstance(resolved.get("maxLength"), int):
            field["max_length"] = resolved["maxLength"]
    elif scalar_t in ("int", "float"):
        if isinstance(resolved.get("minimum"), (int, float)):
            field["ge"] = resolved["minimum"]
        if isinstance(resolved.get("maximum"), (int, float)):
            field["le"] = resolved["maximum"]
        if isinstance(resolved.get("exclusiveMinimum"), (int, float)):
            field["gt"] = resolved["exclusiveMinimum"]
        if isinstance(resolved.get("exclusiveMaximum"), (int, float)):
            field["lt"] = resolved["exclusiveMaximum"]

    default = resolved.get("default")
    if isinstance(default, (str, int, float, bool)) and (
        scalar_t != "enum" or str(default) in enum_vals
    ):
        field["default"] = default

    return field


def _extract_json_schema(doc: dict[str, object], container: dict[str, object]) -> dict[str, object]:
    resolved = _resolve_ref(doc, container)
    content = _as_dict(resolved.get("content"))
    json_media = _as_dict(content.get("application/json"))
    return _as_dict(json_media.get("schema"))


def import_openapi(
    openapi_path: Path,
    *,
    module: str,
    target: TargetName = "fullstack-react",
    async_mode: bool = False,
    tag_filter: str | None = None,
) -> tuple[ModuleSpec, str]:
    """Parse an OpenAPI 3.x JSON/YAML document into a validated `ModuleSpec` and YAML text."""
    if not openapi_path.is_file():
        raise FileNotFoundError(f"OpenAPI file not found: {openapi_path}")

    raw_text = openapi_path.read_text(encoding="utf-8")
    loaded: object = (
        json.loads(raw_text)
        if openapi_path.suffix.lower() == ".json"
        else yaml.safe_load(raw_text)
    )
    doc = _as_dict(loaded)
    if "paths" not in doc:
        raise ValueError("Invalid OpenAPI document: missing top-level 'paths' object")

    components = _as_dict(doc.get("components"))
    raw_schemas = _as_dict(components.get("schemas"))

    # Pre-collect valid object component names so `$ref` fields can link cleanly.
    candidate_objects: dict[str, dict[str, object]] = {}
    for raw_name, schema_obj in raw_schemas.items():
        schema = _resolve_ref(doc, _as_dict(schema_obj))
        props = _as_dict(schema.get("properties"))
        if props:
            candidate_objects[_to_pascal(raw_name)] = schema

    known_entities = set(candidate_objects.keys())
    entities_by_name: dict[str, dict[str, object]] = {}

    for entity_name, schema in candidate_objects.items():
        props = _as_dict(schema.get("properties"))
        req_set = {str(r) for r in _as_list(schema.get("required"))}
        fields: list[dict[str, object]] = []
        seen_f: set[str] = set()
        for prop_name, prop_schema_obj in props.items():
            fdict = _schema_to_field_dict(
                doc,
                prop_name,
                _as_dict(prop_schema_obj),
                required=(prop_name in req_set),
                known_entities=known_entities - {entity_name},
            )
            fname = str(fdict["name"])
            if fname in seen_f:
                continue
            seen_f.add(fname)
            fields.append(fdict)

        if not fields:
            continue

        pk_candidate = next(
            (
                f
                for f in fields
                if f["name"] in ("id", "slug")
                and f["type"] in ("uuid", "int", "str")
            ),
            None,
        )
        if pk_candidate is not None:
            pk_candidate["primary_key"] = True
            pk_candidate["generated"] = True
            pk_candidate.pop("required", None)
            entities_by_name[entity_name] = {
                "name": entity_name,
                "table": f"{_to_snake(entity_name)}s",
                "fields": fields,
            }
        else:
            entities_by_name[entity_name] = {
                "name": entity_name,
                "persisted": False,
                "fields": fields,
            }

    routes: list[dict[str, object]] = []
    used_route_names: set[str] = set()
    used_entities: set[str] = set()

    paths = _as_dict(doc.get("paths"))
    for raw_path, path_item_obj in paths.items():
        path_item = _as_dict(path_item_obj)
        shared_params = _as_list(path_item.get("parameters"))
        for method_lower in _SUPPORTED_METHODS:
            if method_lower not in path_item:
                continue
            op = _as_dict(path_item.get(method_lower))
            tags = [str(t).lower() for t in _as_list(op.get("tags"))]
            if tag_filter and tag_filter.lower() not in tags:
                continue

            # Normalize path placeholders to snake_case
            norm_path = _PATH_PARAM_RE.sub(
                lambda m: "{" + _to_snake(m.group(1)) + "}",
                raw_path,
            )
            op_id = op.get("operationId")
            base_name = (
                _to_snake(str(op_id))
                if isinstance(op_id, str) and op_id.strip()
                else _to_snake(f"{method_lower}_{norm_path}")
            )
            route_name = base_name
            suffix = 2
            while route_name in used_route_names:
                route_name = f"{base_name}_{suffix}"
                suffix += 1
            used_route_names.add(route_name)

            # Parameters (path + query)
            path_params: list[dict[str, object]] = []
            query_params: list[dict[str, object]] = []
            seen_pp: set[str] = set()
            seen_qp: set[str] = set()
            all_params = [*shared_params, *_as_list(op.get("parameters"))]
            for p_obj in all_params:
                p = _resolve_ref(doc, _as_dict(p_obj))
                p_in = p.get("in")
                p_name_raw = str(p.get("name", ""))
                if not p_name_raw:
                    continue
                p_schema = _as_dict(p.get("schema"))
                fdict = _schema_to_field_dict(
                    doc,
                    p_name_raw,
                    p_schema,
                    required=bool(p.get("required", p_in == "path")),
                    known_entities=set(),
                    allow_refs=False,
                )
                fname = str(fdict["name"])
                if p_in == "path" and fname not in seen_pp:
                    fdict.pop("required", None)
                    path_params.append(fdict)
                    seen_pp.add(fname)
                elif p_in == "query" and fname not in seen_qp:
                    query_params.append(fdict)
                    seen_qp.add(fname)

            # Ensure every placeholder in norm_path has a matching path_param
            for placeholder in _PATH_PARAM_RE.findall(norm_path):
                if placeholder not in seen_pp:
                    path_params.append({"name": placeholder, "type": "str"})
                    seen_pp.add(placeholder)

            # Request body -> input fields
            input_fields: list[dict[str, object]] = []
            req_body = _as_dict(op.get("requestBody"))
            if req_body:
                body_schema = _resolve_ref(doc, _extract_json_schema(doc, req_body))
                props = _as_dict(body_schema.get("properties"))
                req_set = {str(r) for r in _as_list(body_schema.get("required"))}
                seen_in: set[str] = set()
                for prop_name, prop_schema_obj in props.items():
                    fdict = _schema_to_field_dict(
                        doc,
                        prop_name,
                        _as_dict(prop_schema_obj),
                        required=(prop_name in req_set),
                        known_entities=set(entities_by_name.keys()),
                    )
                    fname = str(fdict["name"])
                    if fname not in seen_in:
                        seen_in.add(fname)
                        input_fields.append(fdict)

            # Success response -> output entity & status_code
            responses = _as_dict(op.get("responses"))
            status_code = 200
            output_entity: str | None = None
            output_many = False
            for code_str in ("200", "201", "202", "204"):
                if code_str not in responses:
                    continue
                status_code = int(code_str)
                if status_code == 204:
                    output_entity = None
                    break
                resp_schema = _extract_json_schema(doc, _as_dict(responses[code_str]))
                ref_name = _ref_schema_name(resp_schema)
                if ref_name and ref_name in entities_by_name:
                    output_entity = ref_name
                    break
                resolved_resp = _resolve_ref(doc, resp_schema)
                if resolved_resp.get("type") == "array":
                    items_ref = _ref_schema_name(_as_dict(resolved_resp.get("items")))
                    if items_ref and items_ref in entities_by_name:
                        output_entity = items_ref
                        output_many = True
                        break
                # Inline object response -> synthesize DTO
                inline_props = _as_dict(resolved_resp.get("properties"))
                if inline_props:
                    synth_name = _to_pascal(f"{route_name}_response")
                    if synth_name not in entities_by_name:
                        synth_fields: list[dict[str, object]] = []
                        req_set = {str(r) for r in _as_list(resolved_resp.get("required"))}
                        for pname, pschema in inline_props.items():
                            synth_fields.append(
                                _schema_to_field_dict(
                                    doc,
                                    pname,
                                    _as_dict(pschema),
                                    required=(pname in req_set),
                                    known_entities=set(entities_by_name.keys()),
                                )
                            )
                        if synth_fields:
                            entities_by_name[synth_name] = {
                                "name": synth_name,
                                "persisted": False,
                                "fields": synth_fields,
                            }
                    if synth_name in entities_by_name:
                        output_entity = synth_name
                        break
                break

            if output_entity is not None:
                used_entities.add(output_entity)
            elif status_code != 204:
                status_code = 204

            has_security = bool(_as_list(op.get("security")))
            route_dict: dict[str, object] = {
                "name": route_name,
                "method": method_lower.upper(),
                "path": norm_path,
                "status_code": status_code,
                "output": output_entity,
                "effects": ["db.read"] if method_lower == "get" else ["db.tx"],
            }
            summary = op.get("summary")
            if isinstance(summary, str) and summary.strip():
                route_dict["summary"] = summary.strip()
            if has_security:
                route_dict["auth"] = "authenticated"
            if path_params:
                route_dict["path_params"] = path_params
            if query_params:
                route_dict["query_params"] = query_params
            if input_fields:
                route_dict["input"] = input_fields
            if output_many:
                route_dict["output_many"] = True

            routes.append(route_dict)

    if not routes:
        raise ValueError("No supported HTTP routes found in OpenAPI document")

    # Include referenced entities transitively so the output spec stays clean & minimal
    selected_entities: list[dict[str, object]] = []
    queue = list(used_entities)
    # Also include entities referenced by route input fields
    for r in routes:
        for inp in _as_list(r.get("input")):
            d = _as_dict(inp)
            ref = d.get("ref") or d.get("items_ref")
            if isinstance(ref, str) and ref in entities_by_name:
                queue.append(ref)

    added: set[str] = set()
    while queue:
        ename = queue.pop(0)
        if ename in added or ename not in entities_by_name:
            continue
        added.add(ename)
        ent = entities_by_name[ename]
        selected_entities.append(ent)
        for fobj in _as_list(ent.get("fields")):
            f = _as_dict(fobj)
            dep = f.get("ref") or f.get("items_ref")
            if isinstance(dep, str) and dep in entities_by_name and dep not in added:
                queue.append(dep)

    if not selected_entities:
        # Fallback DTO if all imported routes were 204 void routes
        selected_entities.append(
            {
                "name": "StatusResult",
                "persisted": False,
                "fields": [{"name": "ok", "type": "bool", "default": True}],
            }
        )

    spec_payload: dict[str, object] = {
        "module": module,
        "version": 1,
        "target": target,
        "async": async_mode,
        "entities": selected_entities,
        "routes": routes,
    }
    spec = ModuleSpec.model_validate(spec_payload)
    yaml_text = yaml.safe_dump(
        spec_payload,
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
    )
    return spec, yaml_text
