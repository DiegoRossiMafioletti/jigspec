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
ROLE_NAME_RE = re.compile(r"^[a-zA-Z0-9_.:-]+$")
FK_RE = re.compile(r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")
IMPORT_PREFIX_RE = re.compile(r"^([a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*)?$")

ScalarFieldType = Literal["uuid", "str", "int", "float", "decimal", "bool", "datetime", "enum"]
FieldType = Literal[
    "uuid", "str", "int", "float", "decimal", "bool", "datetime", "enum", "list", "dict", "ref"
]
OnDeleteAction = Literal["CASCADE", "SET NULL", "RESTRICT"]
EffectName = Literal["db.tx", "db.read", "evt.publish"]
HttpMethod = Literal["GET", "POST", "PUT", "PATCH", "DELETE", "CALL"]
TargetName = Literal["fullstack-react", "python-ssr", "python-domain", "python-sdk"]
AuthLevel = Literal["none", "optional", "authenticated", "admin"]
ActorField = Literal["subject_id", "tenant_id", "role"]
ComparisonOp = Literal["gt", "gte", "lt", "lte", "neq"]
ConditionalOp = Literal["required_if", "forbidden_if"]


def _validate_relative_safe_path(value: str) -> str:
    candidate = Path(value)
    if candidate.is_absolute() or ".." in candidate.parts:
        raise ValueError(f"Path must be relative without '..' traversal: {value!r}")
    return value


def _to_snake(pascal: str) -> str:
    s1 = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", pascal)
    return re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s1).lower()


class FieldSpec(BaseModel):
    """Single entity field definition with declarative constraints."""

    model_config = ConfigDict(extra="forbid")

    name: str
    type: FieldType
    items_type: ScalarFieldType | None = None
    items_ref: str | None = None
    value_type: ScalarFieldType | None = None
    ref: str | None = None
    primary_key: bool = False
    generated: bool = False
    required: bool = True
    secret: bool = False
    index: bool = False
    unique: bool = False
    foreign_key: str | None = None
    ondelete: OnDeleteAction | None = None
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

    @field_validator("ref", "items_ref")
    @classmethod
    def _check_ref_name(cls, value: str | None) -> str | None:
        if value is not None and not PASCAL_RE.match(value):
            raise ValueError(f"Referenced entity name must be PascalCase: {value!r}")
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
        if self.ondelete is not None and self.foreign_key is None:
            raise ValueError(f"Field {self.name!r} sets 'ondelete' without 'foreign_key'")

        if self.type == "list":
            if (self.items_type is None) == (self.items_ref is None):
                raise ValueError(
                    f"List field {self.name!r} must specify exactly one of "
                    "'items_type' or 'items_ref'"
                )
            if self.items_type == "enum" and not self.values:
                raise ValueError(f"List-of-enum field {self.name!r} must specify 'values'")
            if self.value_type is not None or self.ref is not None:
                raise ValueError(f"List field {self.name!r} cannot specify 'value_type' or 'ref'")
            if self.primary_key:
                raise ValueError(f"List field {self.name!r} cannot be a primary_key")
        elif self.type == "dict":
            if self.items_type is not None or self.items_ref is not None or self.ref is not None:
                raise ValueError(
                    f"Dict field {self.name!r} cannot specify 'items_type', 'items_ref', or 'ref'"
                )
            if self.value_type == "enum" and not self.values:
                raise ValueError(f"Dict-of-enum field {self.name!r} must specify 'values'")
            if self.primary_key:
                raise ValueError(f"Dict field {self.name!r} cannot be a primary_key")
        elif self.type == "ref":
            if self.ref is None:
                raise ValueError(f"Ref field {self.name!r} must specify 'ref'")
            if (
                self.items_type is not None
                or self.items_ref is not None
                or self.value_type is not None
            ):
                raise ValueError(
                    f"Ref field {self.name!r} cannot specify 'items_type', "
                    "'items_ref', or 'value_type'"
                )
            if self.primary_key:
                raise ValueError(f"Ref field {self.name!r} cannot be a primary_key")
        else:
            if (
                self.items_type is not None
                or self.items_ref is not None
                or self.value_type is not None
                or self.ref is not None
            ):
                raise ValueError(
                    f"Scalar field {self.name!r} cannot specify 'items_type', "
                    "'items_ref', 'value_type', or 'ref'"
                )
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
        if any(b is not None for b in str_bounds) and self.type not in ("str", "list", "dict"):
            raise ValueError(f"Length bounds only valid for str/list/dict field {self.name!r}")

        if self.primary_key and self.secret:
            raise ValueError(f"Primary key field {self.name!r} cannot be marked secret")

        return self


class EntitySpec(BaseModel):
    """Domain entity or non-persisted DTO (`persisted: false`)."""

    model_config = ConfigDict(extra="forbid")

    name: str
    persisted: bool = True
    table: str = ""
    fields: list[FieldSpec] = Field(min_length=1)
    lookup_fields: list[str] = Field(default_factory=list[str])
    filter_fields: list[str] = Field(default_factory=list[str])
    indexes: list[list[str]] = Field(default_factory=list[list[str]])

    @field_validator("name")
    @classmethod
    def _check_name(cls, value: str) -> str:
        if not PASCAL_RE.match(value):
            raise ValueError(f"Entity name must be PascalCase: {value!r}")
        return value

    @field_validator("table")
    @classmethod
    def _check_table(cls, value: str) -> str:
        if value and not SNAKE_RE.match(value):
            raise ValueError(f"Table name must be snake_case: {value!r}")
        return value

    @model_validator(mode="after")
    def _check_fields(self) -> EntitySpec:
        if self.persisted and not self.table:
            raise ValueError(f"Persisted entity {self.name!r} must define a 'table' name")
        if not self.table:
            self.table = f"{_to_snake(self.name)}s"

        names = [f.name for f in self.fields]
        if len(names) != len(set(names)):
            raise ValueError(f"Duplicate field names in entity {self.name!r}")

        pks = [f for f in self.fields if f.primary_key]
        if self.persisted and len(pks) != 1:
            raise ValueError(
                f"Persisted entity {self.name!r} must define exactly one primary_key field"
            )
        if not self.persisted and len(pks) > 1:
            raise ValueError(f"Entity {self.name!r} cannot define multiple primary_key fields")

        field_names = set(names)
        for lf in self.lookup_fields:
            if lf not in field_names:
                raise ValueError(
                    f"lookup_field {lf!r} does not exist on entity {self.name!r}"
                )
        for ff in self.filter_fields:
            if ff not in field_names:
                raise ValueError(
                    f"filter_field {ff!r} does not exist on entity {self.name!r}"
                )
        for idx_cols in self.indexes:
            if len(idx_cols) < 2:
                raise ValueError(
                    f"Composite index on {self.name!r} must specify at least 2 columns"
                )
            for col in idx_cols:
                if col not in field_names:
                    raise ValueError(
                        f"Index column {col!r} does not exist on entity {self.name!r}"
                    )
        return self

    def field_map(self) -> dict[str, FieldSpec]:
        return {f.name: f for f in self.fields}

    def pk_field(self) -> FieldSpec | None:
        return next((f for f in self.fields if f.primary_key), None)

    def public_fields(self) -> list[FieldSpec]:
        """Return fields exposed in API output schemas (excluding `secret: true`)."""
        return [f for f in self.fields if not f.secret]


class RouteInputField(BaseModel):
    """Input, path, or query field accepted by a route/operation."""

    model_config = ConfigDict(extra="forbid")

    name: str
    type: FieldType
    items_type: ScalarFieldType | None = None
    items_ref: str | None = None
    value_type: ScalarFieldType | None = None
    ref: str | None = None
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

    @field_validator("ref", "items_ref")
    @classmethod
    def _check_ref_name(cls, value: str | None) -> str | None:
        if value is not None and not PASCAL_RE.match(value):
            raise ValueError(f"Referenced entity name must be PascalCase: {value!r}")
        return value

    @model_validator(mode="after")
    def _check_types(self) -> RouteInputField:
        if self.type == "list":
            if (self.items_type is None) == (self.items_ref is None):
                raise ValueError(
                    f"List input field {self.name!r} must specify exactly one of "
                    "'items_type' or 'items_ref'"
                )
            if self.items_type == "enum" and not self.values:
                raise ValueError(f"List-of-enum input field {self.name!r} must specify 'values'")
        elif self.type == "dict":
            if self.value_type == "enum" and not self.values:
                raise ValueError(f"Dict-of-enum input field {self.name!r} must specify 'values'")
        elif self.type == "ref":
            if self.ref is None:
                raise ValueError(f"Ref input field {self.name!r} must specify 'ref'")
        elif self.type == "enum" and not self.values:
            raise ValueError(f"Enum input field {self.name!r} must define 'values'")
        return self


class ComparisonPrecondition(BaseModel):
    """Cross-field comparison precondition compiled to Pydantic validator & Hypothesis."""

    model_config = ConfigDict(extra="forbid")

    op: ComparisonOp
    left: str
    right: str
    message: str = ""

    @field_validator("left", "right")
    @classmethod
    def _check_field_names(cls, value: str) -> str:
        if not SNAKE_RE.match(value):
            raise ValueError(f"Precondition field must be snake_case: {value!r}")
        return value


class ConditionalPrecondition(BaseModel):
    """Conditional presence precondition (`required_if` / `forbidden_if`)."""

    model_config = ConfigDict(extra="forbid")

    op: ConditionalOp
    field: str
    when_field: str
    when_value: str | int | float | bool
    message: str = ""

    @field_validator("field", "when_field")
    @classmethod
    def _check_field_names(cls, value: str) -> str:
        if not SNAKE_RE.match(value):
            raise ValueError(f"Precondition field must be snake_case: {value!r}")
        return value


PreconditionSpec = Annotated[
    ComparisonPrecondition | ConditionalPrecondition,
    Field(discriminator="op"),
]


class RouteSpec(BaseModel):
    """HTTP route or domain operation contract binding input, output, auth, and effects."""

    model_config = ConfigDict(extra="forbid")

    name: str
    method: HttpMethod = "CALL"
    path: str = ""
    status_code: int = 200
    summary: str = ""
    auth: AuthLevel = "none"
    roles: list[str] = Field(default_factory=list[str])
    path_params: list[RouteInputField] = Field(default_factory=list[RouteInputField])
    query_params: list[RouteInputField] = Field(default_factory=list[RouteInputField])
    input: list[RouteInputField] = Field(default_factory=list[RouteInputField])
    preconditions: list[PreconditionSpec] = Field(default_factory=list[PreconditionSpec])
    output: str | None = None
    output_many: bool = False
    paginated: bool = False
    effects: list[EffectName] = Field(default_factory=list[EffectName])

    @field_validator("name")
    @classmethod
    def _check_name(cls, value: str) -> str:
        if not SNAKE_RE.match(value):
            raise ValueError(f"Route name must be snake_case: {value!r}")
        return value

    @field_validator("roles")
    @classmethod
    def _check_roles(cls, roles: list[str]) -> list[str]:
        for role in roles:
            if not ROLE_NAME_RE.match(role):
                raise ValueError(f"Invalid role name: {role!r}")
        return roles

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

        if self.output is None and "status_code" not in self.model_fields_set:
            self.status_code = 204
        if self.output is None and (self.output_many or self.paginated):
            raise ValueError(
                f"Route {self.name!r} with output=null cannot set output_many or paginated"
            )

        if self.roles and self.auth == "optional":
            raise ValueError(
                f"Route {self.name!r} cannot combine 'roles' with auth='optional'"
            )
        if self.roles and self.auth == "none":
            self.auth = "authenticated"

        placeholders = PATH_PARAM_RE.findall(self.path)
        declared = [p.name for p in self.path_params]
        if set(placeholders) != set(declared):
            raise ValueError(
                f"Route {self.name!r} path placeholders {placeholders!r} "
                f"must match path_params {declared!r}"
            )
        if self.paginated and not self.output_many:
            raise ValueError(f"Route {self.name!r} sets paginated=true without output_many=true")

        in_names = {f.name for f in self.input}
        for pre in self.preconditions:
            if isinstance(pre, ComparisonPrecondition):
                if pre.left not in in_names or pre.right not in in_names:
                    raise ValueError(
                        f"Precondition ({pre.left} {pre.op} {pre.right}) on route {self.name!r} "
                        f"must reference declared input fields"
                    )
            else:
                if pre.field not in in_names or pre.when_field not in in_names:
                    raise ValueError(
                        f"Precondition ({pre.op} {pre.field} when {pre.when_field}) on route "
                        f"{self.name!r} must reference declared input fields"
                    )
        return self

    def effective_query_params(self) -> list[RouteInputField]:
        """Return declared query params plus automatic `skip`/`limit` for paginated routes."""
        params = list(self.query_params)
        if not self.paginated:
            return params
        existing = {p.name for p in params}
        if "skip" not in existing:
            params.append(
                RouteInputField(name="skip", type="int", required=False, default=0, ge=0)
            )
        if "limit" not in existing:
            params.append(
                RouteInputField(
                    name="limit", type="int", required=False, default=20, ge=1, le=200
                )
            )
        return params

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

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    module: str
    version: int = 1
    target: TargetName = "fullstack-react"
    async_mode: bool = Field(default=False, alias="async")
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

        for entity in self.entities:
            for field in entity.fields:
                ref_name = field.ref or field.items_ref
                if ref_name is not None:
                    if ref_name not in entity_map:
                        raise ValueError(
                            f"Field {entity.name}.{field.name} references unknown entity "
                            f"{ref_name!r}"
                        )
                    if ref_name == entity.name:
                        raise ValueError(
                            f"Field {entity.name}.{field.name} cannot reference itself"
                        )

        route_map: dict[str, RouteSpec] = {}
        for route in self.routes:
            if route.name in route_map:
                raise ValueError(f"Duplicate route name: {route.name!r}")
            if route.output is not None and route.output not in entity_map:
                raise ValueError(
                    f"Route {route.name!r} references unknown output entity {route.output!r}"
                )
            for rf in (*route.path_params, *route.query_params, *route.input):
                ref_name = rf.ref or rf.items_ref
                if ref_name is not None and ref_name not in entity_map:
                    raise ValueError(
                        f"Route {route.name!r} field {rf.name!r} references unknown entity "
                        f"{ref_name!r}"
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
            out_entity = entity_map[route.output] if route.output is not None else None
            out_fields = (
                {f.name: f for f in out_entity.public_fields()} if out_entity is not None else {}
            )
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
                if out_entity is None:
                    raise ValueError(
                        f"Invariant {inv.name!r} cannot check output field on void route "
                        f"{route.name!r}"
                    )
                if check.field not in out_fields:
                    raise ValueError(
                        f"Invariant {inv.name!r} references unknown or secret field "
                        f"{check.field!r} on {out_entity.name!r}"
                    )
            elif isinstance(
                check, (FieldMatchesInputCheck, FieldGteInputCheck, FieldLteInputCheck)
            ):
                if out_entity is None:
                    raise ValueError(
                        f"Invariant {inv.name!r} cannot check output field on void route "
                        f"{route.name!r}"
                    )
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
                if out_entity is None:
                    raise ValueError(
                        f"Invariant {inv.name!r} cannot check output field on void route "
                        f"{route.name!r}"
                    )
                if check.field not in out_fields:
                    raise ValueError(
                        f"Invariant {inv.name!r} references unknown output field {check.field!r}"
                    )
                if route.auth not in ("authenticated", "admin"):
                    raise ValueError(
                        f"Invariant {inv.name!r} requires auth='authenticated' or 'admin' "
                        f"on route {route.name!r}"
                    )
            elif isinstance(check, IdempotentCheck):
                pass
            elif isinstance(check, EffectPersistedCheck):
                if out_entity is None:
                    raise ValueError(
                        f"Invariant {inv.name!r} requires a non-null output on route {route.name!r}"
                    )
                if check.entity not in entity_map:
                    raise ValueError(
                        f"Invariant {inv.name!r} references unknown entity {check.entity!r}"
                    )
                if not entity_map[check.entity].persisted:
                    raise ValueError(
                        f"Invariant {inv.name!r} references non-persisted entity {check.entity!r}"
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

        # Ensure entity references are acyclic
        self.ordered_entities()
        return self

    def ordered_entities(self) -> list[EntitySpec]:
        """Return entities in topological order (referenced DTOs before dependents)."""
        by_name = {e.name: e for e in self.entities}
        visited: set[str] = set()
        visiting: set[str] = set()
        result: list[EntitySpec] = []

        def _visit(name: str) -> None:
            if name in visited:
                return
            if name in visiting:
                raise ValueError(f"Circular entity reference detected involving {name!r}")
            visiting.add(name)
            ent = by_name[name]
            for f in ent.fields:
                dep = f.ref or f.items_ref
                if dep is not None and dep in by_name:
                    _visit(dep)
            visiting.remove(name)
            visited.add(name)
            result.append(ent)

        for entity in self.entities:
            _visit(entity.name)
        return result

    def persisted_entities(self) -> list[EntitySpec]:
        return [e for e in self.entities if e.persisted]

    def canonical_sha256(self) -> str:
        """Compute deterministic SHA-256 digest of the normalized specification."""
        canonical = self.model_dump_json(exclude_none=False, by_alias=True)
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
