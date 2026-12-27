"""Pydantic v2 schema validating `.spec.yaml` contracts for jigspec."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SNAKE_RE = re.compile(r"^[a-z][a-z0-9_]*$")
PASCAL_RE = re.compile(r"^[A-Z][A-Za-z0-9]*$")
TOPIC_RE = re.compile(r"^[a-z][a-z0-9_.-]*$")
ROUTE_PATH_RE = re.compile(r"^/[a-zA-Z0-9_/{}-]*$")
PATH_PARAM_RE = re.compile(r"\{([a-z][a-z0-9_]*)\}")
ENUM_VALUE_RE = re.compile(r"^[a-zA-Z0-9_-]+$")
FK_RE = re.compile(r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")
IMPORT_PREFIX_RE = re.compile(r"^([a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*)?$")

FieldType = Literal["uuid", "str", "int", "float", "decimal", "bool", "datetime", "enum"]
EffectName = Literal["db.tx", "db.read", "evt.publish"]
HttpMethod = Literal["GET", "POST", "PUT", "PATCH", "DELETE", "CALL"]
TargetName = Literal["fullstack-react", "python-ssr", "python-domain", "python-sdk"]
AuthLevel = Literal["none", "authenticated", "admin"]
ActorField = Literal["subject_id", "tenant_id", "role"]


def _validate_relative_safe_path(value: str) -> str:
    candidate = Path(value)
    if candidate.is_absolute() or ".." in candidate.parts:
        raise ValueError(f"Path must be relative without '..' traversal: {value!r}")
    return value


class FieldSpec(BaseModel):
    """Single entity field definition with declarative constraints."""

    model_config = ConfigDict(extra="forbid")

    name: str
    type: FieldType
    primary_key: bool = False
    generated: bool = False
    required: bool = True
    secret: bool = False
    index: bool = False
    unique: bool = False
    foreign_key: str | None = None
    precision: int | None = None
    scale: int | None = None
    min_length: int | None = None
    max_length: int | None = None
    gt: float | None = None
    ge: float | None = None
    lt: float | None = None
    le: float | None = None
    values: list[str] = Field(default_factory=list)
    default: str | int | float | bool | None = None

    @field_validator("name")
    @classmethod
    def _check_name(cls, value: str) -> str:
        if not SNAKE_RE.match(value):
            raise ValueError(f"Field name must be snake_case: {value!r}")
        return value

    @field_validator("foreign_key")
    @classmethod
    def _check_fk(cls, value: str | None) -> str | None:
        if value is not None and not FK_RE.match(value):
            raise ValueError(f"foreign_key must be 'table.column' in snake_case: {value!r}")
        return value

    @field_validator("values")
    @classmethod
    def _check_enum_values(cls, values: list[str]) -> list[str]:
        for item in values:
            if not ENUM_VALUE_RE.match(item):
                raise ValueError(f"Invalid enum value: {item!r}")
        return values

    @model_validator(mode="after")
    def _check_constraints(self) -> FieldSpec:
        if self.type == "enum":
            if not self.values:
                raise ValueError(f"Enum field {self.name!r} must define non-empty 'values'")
            if self.default is not None and str(self.default) not in self.values:
                raise ValueError(
                    f"Default {self.default!r} for enum field {self.name!r} "
                    f"is not in {self.values!r}"
                )
        elif self.values:
            raise ValueError(f"Only enum fields may specify 'values' (got {self.name!r})")

        numeric_bounds = (self.gt, self.ge, self.lt, self.le)
        if any(b is not None for b in numeric_bounds) and self.type not in (
            "int",
            "float",
            "decimal",
        ):
            raise ValueError(
                f"Numeric bounds only valid for int/float/decimal field {self.name!r}"
            )

        if (self.precision is not None or self.scale is not None) and self.type != "decimal":
            raise ValueError(f"precision/scale only valid for decimal field {self.name!r}")

        str_bounds = (self.min_length, self.max_length)
        if any(b is not None for b in str_bounds) and self.type != "str":
            raise ValueError(f"Length bounds only valid for str field {self.name!r}")

        if self.primary_key and self.secret:
            raise ValueError(f"Primary key field {self.name!r} cannot be marked secret")

        return self


class EntitySpec(BaseModel):
    """Domain entity mapped to SQLAlchemy model, Pydantic schema, and TS/SDK DTO."""

    model_config = ConfigDict(extra="forbid")

    name: str
    table: str
    fields: list[FieldSpec] = Field(min_length=1)
    lookup_fields: list[str] = Field(default_factory=list[str])

    @field_validator("name")
    @classmethod
    def _check_name(cls, value: str) -> str:
        if not PASCAL_RE.match(value):
            raise ValueError(f"Entity name must be PascalCase: {value!r}")
        return value

    @field_validator("table")
    @classmethod
    def _check_table(cls, value: str) -> str:
        if not SNAKE_RE.match(value):
            raise ValueError(f"Table name must be snake_case: {value!r}")
        return value

    @model_validator(mode="after")
    def _check_fields(self) -> EntitySpec:
        names = [f.name for f in self.fields]
        if len(names) != len(set(names)):
            raise ValueError(f"Duplicate field names in entity {self.name!r}")
        pks = [f for f in self.fields if f.primary_key]
        if len(pks) != 1:
            raise ValueError(f"Entity {self.name!r} must define exactly one primary_key field")
        field_names = set(names)
        for lf in self.lookup_fields:
            if lf not in field_names:
                raise ValueError(
                    f"lookup_field {lf!r} does not exist on entity {self.name!r}"
                )
        return self

    def field_map(self) -> dict[str, FieldSpec]:
        return {f.name: f for f in self.fields}

    def public_fields(self) -> list[FieldSpec]:
        """Return fields exposed in API output schemas (excluding `secret: true`)."""
        return [f for f in self.fields if not f.secret]


class RouteInputField(BaseModel):
    """Input, path, or query field accepted by a route/operation."""

    model_config = ConfigDict(extra="forbid")

    name: str
    type: FieldType
    required: bool = True
    default: str | int | float | bool | None = None
    min_length: int | None = None
    max_length: int | None = None
    gt: float | None = None
    ge: float | None = None
    lt: float | None = None
    le: float | None = None
    values: list[str] = Field(default_factory=list)

    @field_validator("name")
    @classmethod
    def _check_name(cls, value: str) -> str:
        if not SNAKE_RE.match(value):
            raise ValueError(f"Input field name must be snake_case: {value!r}")
        return value

    @model_validator(mode="after")
    def _check_enum(self) -> RouteInputField:
        if self.type == "enum" and not self.values:
            raise ValueError(f"Enum input field {self.name!r} must define 'values'")
        return self


class RouteSpec(BaseModel):
    """HTTP route or domain operation contract binding input, output, auth, and effects."""

    model_config = ConfigDict(extra="forbid")

    name: str
    method: HttpMethod = "CALL"
    path: str = ""
    status_code: int = 200
    summary: str = ""
    auth: AuthLevel = "none"
    path_params: list[RouteInputField] = Field(default_factory=list[RouteInputField])
    query_params: list[RouteInputField] = Field(default_factory=list[RouteInputField])
    input: list[RouteInputField] = Field(default_factory=list[RouteInputField])
    output: str
    output_many: bool = False
    paginated: bool = False
    effects: list[EffectName] = Field(default_factory=list[EffectName])

    @field_validator("name")
    @classmethod
    def _check_name(cls, value: str) -> str:
        if not SNAKE_RE.match(value):
            raise ValueError(f"Route name must be snake_case: {value!r}")
        return value

    @field_validator("path")
    @classmethod
    def _check_path(cls, value: str) -> str:
        if value and not ROUTE_PATH_RE.match(value):
            raise ValueError(f"Invalid route path: {value!r}")
        return value

    @model_validator(mode="after")
    def _check_method_path(self) -> RouteSpec:
        if self.method != "CALL" and not self.path:
            raise ValueError(f"HTTP route {self.name!r} ({self.method}) must specify a 'path'")
        if self.method == "CALL" and not self.path:
            self.path = f"/{self.name}"

        # Validate path_params match placeholders in `path`
        placeholders = PATH_PARAM_RE.findall(self.path)
        declared = [p.name for p in self.path_params]
        if set(placeholders) != set(declared):
            raise ValueError(
                f"Route {self.name!r} path placeholders {placeholders!r} "
                f"must match path_params {declared!r}"
            )
        if self.paginated and not self.output_many:
            raise ValueError(f"Route {self.name!r} sets paginated=true without output_many=true")
        return self

    @field_validator("status_code")
    @classmethod
    def _check_status_code(cls, value: int) -> int:
        if not (200 <= value <= 599):
            raise ValueError(f"HTTP status_code out of range: {value}")
        return value


class FieldGtCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["field_gt"]
    field: str
    value: float


class FieldGteCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["field_gte"]
    field: str
    value: float


class FieldEqCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["field_eq"]
    field: str
    value: str | int | float | bool


class FieldMatchesInputCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["field_matches_input"]
    field: str
    input_field: str


class FieldMatchesActorCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["field_matches_actor"]
    field: str
    actor_field: ActorField


class FieldGteInputCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["field_gte_input"]
    field: str
    input_field: str


class FieldLteInputCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["field_lte_input"]
    field: str
    input_field: str


class FieldMaxDecimalPlacesCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["field_max_decimal_places"]
    field: str
    places: int = Field(ge=0, le=8)


class IdempotentCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["idempotent"]


class FieldNonEmptyCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["field_non_empty"]
    field: str


class EffectPersistedCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["effect_persisted"]
    entity: str


class EffectEventPublishedCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["effect_event_published"]
    topic: str

    @field_validator("topic")
    @classmethod
    def _check_topic(cls, value: str) -> str:
        if not TOPIC_RE.match(value):
            raise ValueError(f"Invalid event topic: {value!r}")
        return value


InvariantCheck = Annotated[
    FieldGtCheck
    | FieldGteCheck
    | FieldEqCheck
    | FieldMatchesInputCheck
    | FieldMatchesActorCheck
    | FieldGteInputCheck
    | FieldLteInputCheck
    | FieldMaxDecimalPlacesCheck
    | IdempotentCheck
    | FieldNonEmptyCheck
    | EffectPersistedCheck
    | EffectEventPublishedCheck,
    Field(discriminator="kind"),
]


class InvariantSpec(BaseModel):
    """Declarative property-based invariant compiled into Hypothesis tests."""

    model_config = ConfigDict(extra="forbid")

    name: str
    route: str
    description: str
    check: InvariantCheck

    @field_validator("name")
    @classmethod
    def _check_name(cls, value: str) -> str:
        if not SNAKE_RE.match(value):
            raise ValueError(f"Invariant name must be snake_case: {value!r}")
        return value


class PathsSpec(BaseModel):
    """Relative output paths and optional Python import prefix for existing repositories."""

    model_config = ConfigDict(extra="forbid")

    backend: str = "backend"
    frontend: str = "frontend/src/generated/api"
    sdk: str = "sdk/generated"
    import_prefix: str = ""

    @field_validator("backend", "frontend", "sdk")
    @classmethod
    def _check_paths(cls, value: str) -> str:
        return _validate_relative_safe_path(value)

    @field_validator("import_prefix")
    @classmethod
    def _check_import_prefix(cls, value: str) -> str:
        if not IMPORT_PREFIX_RE.match(value):
            raise ValueError(f"Invalid Python import_prefix: {value!r}")
        return value


class ModuleSpec(BaseModel):
    """Root contract specification loaded from a `.spec.yaml` file."""

    model_config = ConfigDict(extra="forbid")

    module: str
    version: int = 1
    target: TargetName = "fullstack-react"
    paths: PathsSpec = Field(default_factory=PathsSpec)
    entities: list[EntitySpec] = Field(min_length=1)
    routes: list[RouteSpec] = Field(min_length=1)
    invariants: list[InvariantSpec] = Field(default_factory=list[InvariantSpec])

    @field_validator("module")
    @classmethod
    def _check_module(cls, value: str) -> str:
        if not SNAKE_RE.match(value):
            raise ValueError(f"Module name must be snake_case: {value!r}")
        return value

    @model_validator(mode="after")
    def _cross_validate(self) -> ModuleSpec:
        entity_map: dict[str, EntitySpec] = {}
        for entity in self.entities:
            if entity.name in entity_map:
                raise ValueError(f"Duplicate entity name: {entity.name!r}")
            entity_map[entity.name] = entity

        route_map: dict[str, RouteSpec] = {}
        for route in self.routes:
            if route.name in route_map:
                raise ValueError(f"Duplicate route name: {route.name!r}")
            if route.output not in entity_map:
                raise ValueError(
                    f"Route {route.name!r} references unknown output entity {route.output!r}"
                )
            route_map[route.name] = route

        seen_invariants: set[str] = set()
        for inv in self.invariants:
            if inv.name in seen_invariants:
                raise ValueError(f"Duplicate invariant name: {inv.name!r}")
            seen_invariants.add(inv.name)
            if inv.route not in route_map:
                raise ValueError(f"Invariant {inv.name!r} references unknown route {inv.route!r}")
            route = route_map[inv.route]
            out_entity = entity_map[route.output]
            out_fields = {f.name: f for f in out_entity.public_fields()}
            in_fields = {f.name for f in route.input}

            check = inv.check
            if isinstance(
                check,
                (
                    FieldGtCheck,
                    FieldGteCheck,
                    FieldEqCheck,
                    FieldNonEmptyCheck,
                    FieldMaxDecimalPlacesCheck,
                ),
            ):
                if check.field not in out_fields:
                    raise ValueError(
                        f"Invariant {inv.name!r} references unknown or secret field "
                        f"{check.field!r} on {out_entity.name!r}"
                    )
            elif isinstance(
                check, (FieldMatchesInputCheck, FieldGteInputCheck, FieldLteInputCheck)
            ):
                if check.field not in out_fields:
                    raise ValueError(
                        f"Invariant {inv.name!r} references unknown output field {check.field!r}"
                    )
                if check.input_field not in in_fields:
                    raise ValueError(
                        f"Invariant {inv.name!r} references unknown input field "
                        f"{check.input_field!r} on route {route.name!r}"
                    )
            elif isinstance(check, FieldMatchesActorCheck):
                if check.field not in out_fields:
                    raise ValueError(
                        f"Invariant {inv.name!r} references unknown output field {check.field!r}"
                    )
                if route.auth == "none":
                    raise ValueError(
                        f"Invariant {inv.name!r} requires auth != 'none' on route {route.name!r}"
                    )
            elif isinstance(check, IdempotentCheck):
                pass
            elif isinstance(check, EffectPersistedCheck):
                if check.entity not in entity_map:
                    raise ValueError(
                        f"Invariant {inv.name!r} references unknown entity {check.entity!r}"
                    )
                if "db.tx" not in route.effects:
                    raise ValueError(
                        f"Invariant {inv.name!r} requires 'db.tx' effect on route {route.name!r}"
                    )
            else:
                if "evt.publish" not in route.effects:
                    raise ValueError(
                        f"Invariant {inv.name!r} requires 'evt.publish' effect on route "
                        f"{route.name!r}"
                    )

        return self

    def canonical_sha256(self) -> str:
        """Compute deterministic SHA-256 digest of the normalized specification."""
        canonical = self.model_dump_json(exclude_none=False)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def resolve_project_root(spec_path: Path) -> Path:
    """Resolve the project root directory from a spec file path.

    If the spec lives under a `specs/` directory, the project root is its parent;
    otherwise the spec file's parent directory is used.
    """
    resolved = spec_path.resolve()
    parent = resolved.parent
    if parent.name == "specs":
        return parent.parent
    return parent


def load_spec(spec_path: Path) -> tuple[ModuleSpec, str]:
    """Load and validate a `.spec.yaml` file, returning (ModuleSpec, sha256)."""
    if not spec_path.is_file():
        raise FileNotFoundError(f"Spec file not found: {spec_path}")
    raw_text = spec_path.read_text(encoding="utf-8")
    data: object = yaml.safe_load(raw_text)
    if not isinstance(data, dict):
        raise ValueError(f"Spec file must contain a YAML mapping: {spec_path}")
    spec = ModuleSpec.model_validate(data)
    return spec, spec.canonical_sha256()
