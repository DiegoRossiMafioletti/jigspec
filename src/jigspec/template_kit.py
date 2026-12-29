"""Template discovery, export, AI-assisted extraction prompts, and closed-loop testing.

Designed to eliminate the Jinja2 learning-curve barrier for Tech Leads:
1. `list_builtin_templates()` — inspect all built-in `.j2` templates.
2. `copy_builtin_templates()` — export a single template or target pack into `--templates-dir`.
3. `build_template_extraction_prompt()` — generate a ready-to-use AI prompt that extracts a `.j2`
   template from validated production code using the exact `ModuleSpec` Jinja context.
4. `test_templates_dir()` — validate custom `.j2` overrides in an isolated workspace with
   Jinja rendering + `ruff` + `pyright --strict` + `Hypothesis`.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from jinja2 import TemplateError
from pydantic import BaseModel, Field

from jigspec.codegen import generate_code, scaffold_runtime
from jigspec.spec_schema import TargetName, load_spec
from jigspec.verifier import verify_module

TEMPLATES_ROOT = Path(__file__).resolve().parent / "templates"

TemplateStage = Literal["passed", "jinja", "ruff", "pyright", "pytest"]


@dataclass(frozen=True)
class TemplateInfo:
    """Metadata for a single built-in `.j2` template."""

    name: str
    group: str
    targets: tuple[str, ...]
    lines: int
    description: str


@dataclass(frozen=True)
class CopyTemplatesResult:
    """Summary of exporting built-in `.j2` templates to a project directory."""

    out_dir: Path
    copied: list[str]
    skipped: list[str]


class TemplateTestError(BaseModel):
    """Single compact failure diagnostic from `jigspec templates test`."""

    tool: str
    file: str | None = None
    line: int | None = None
    message: str


class TemplateTestResult(BaseModel):
    """Structured result of testing a custom `--templates-dir`."""

    ok: bool
    target: TargetName
    stage: TemplateStage
    templates_dir: str
    overrides_found: list[str] = Field(default_factory=list[str])
    errors: list[TemplateTestError] = Field(default_factory=list[TemplateTestError])

    def to_compact_json(self) -> str:
        return self.model_dump_json(exclude_none=True)


_TEMPLATE_META: dict[str, tuple[tuple[str, ...], str]] = {
    "backend/model_sa.py.j2": (
        ("fullstack-react", "python-ssr", "python-sdk"),
        "SQLAlchemy 2.0 ORM models (`Mapped`/`mapped_column`, FKs, indexes).",
    ),
    "backend/schema_pyd.py.j2": (
        ("fullstack-react", "python-ssr", "python-domain", "python-sdk"),
        "Pydantic v2 public schemas, input DTOs, pagination envelopes, preconditions.",
    ),
    "backend/contract.py.j2": (
        ("fullstack-react", "python-ssr", "python-domain", "python-sdk"),
        "Capability-scoped Effects Protocols, Actor, domain errors, in-memory Fakes.",
    ),
    "backend/route_fastapi.py.j2": (
        ("fullstack-react", "python-ssr", "python-sdk"),
        "FastAPI router with transaction commit/rollback, RBAC, and DomainError mapping.",
    ),
    "backend/test_prop.py.j2": (
        ("fullstack-react", "python-ssr", "python-domain", "python-sdk"),
        "Hypothesis property-based tests compiled from spec invariants.",
    ),
    "frontend/api_client.ts.j2": (
        ("fullstack-react",),
        "Typed TypeScript interfaces and fetch client with RequestOptions.",
    ),
    "sdk/client_httpx.py.j2": (
        ("python-sdk",),
        "Typed synchronous/async Python HTTPX SDK client with URL-encoded paths.",
    ),
    "domain/service.py.j2": (
        ("python-domain",),
        "Pure Python domain service entrypoint (zero HTTP/ORM dependencies).",
    ),
    "ssr/web_fastapi.py.j2": (
        ("python-ssr",),
        "FastAPI Jinja2 SSR & HTMX controller routes.",
    ),
    "ssr/page.html.j2": (
        ("python-ssr",),
        "Server-rendered HTML page template (HTMX-ready).",
    ),
    "ssr/list_partial.html.j2": (
        ("python-ssr",),
        "HTMX list partial HTML fragment.",
    ),
    "runtime/db.py.j2": (
        ("runtime",),
        "Editable SQLAlchemy 2.0 sync/async engine & DeclarativeBase scaffold.",
    ),
    "runtime/auth.py.j2": (
        ("runtime",),
        "Editable FastAPI auth dependency scaffold returning `Actor`.",
    ),
    "runtime/effects.py.j2": (
        ("runtime",),
        "Editable concrete SQLAlchemy repository implementing `<Module>Effects`.",
    ),
    "runtime/main.py.j2": (
        ("runtime",),
        "Editable FastAPI application entrypoint mounting generated routers.",
    ),
}

_JINJA_CONTEXT_REFERENCE = """\
## Available Jinja2 Context Variables & Helpers (`codegen.py`)

### Top-level Variables
- `spec` (`ModuleSpec`): validated spec (`spec.module`, `spec.target`, `spec.async_mode`,
  `spec.entities`, `spec.routes`, `spec.invariants`, `spec.paths`).
- `target` (`str`): `"fullstack-react" | "python-ssr" | "python-domain" | "python-sdk"`.
- `async_mode` (`bool`): `True` when `async: true` in `.spec.yaml`.
- `module` (`str`): snake_case module name (e.g. `"orders"`).
- `module_pascal` (`str`): PascalCase module name (e.g. `"Orders"`).
- `spec_sha256` (`str`): canonical SHA-256 hash of the `.spec.yaml` (MUST appear in header).
- `gen_pkg`, `handlers_pkg`, `runtime_pkg` (`str`): import prefixes for `paths.import_prefix`.
- `entities` (`list[EntitySpec]`): topologically sorted entities & DTOs.
- `persisted_entities` (`list[EntitySpec]`): entities with `persisted: true` (DB tables).
- `entities_by_name` (`dict[str, EntitySpec]`): lookup map by entity name.
- `routes` (`list[RouteSpec]`): route definitions (`name`, `method`, `path`, `status_code`,
  `auth`, `roles`, `path_params`, `query_params`, `effective_query_params()`, `input`,
  `preconditions`, `output`, `output_many`, `paginated`, `effects`).
- `invariants` / `invariants_by_route`: declared property-based invariants.
- `paginated_entities` (`list[str]`): entity names with `paginated: true` routes.
- Boolean import flags: `needs_datetime`, `needs_decimal`, `needs_literal`, `needs_auth`,
  `needs_optional_auth`, `needs_user_auth`, `needs_admin_auth`, `needs_fk`, `needs_indexes`,
  `needs_preconditions`.

### Helper Functions & Filters
- Filters: `| pascal`, `| camel`, `| snake`.
- Type helpers: `py_type(field, entity_name="")`, `sa_py_type(field)`, `pk_py_type(entity)`,
  `ts_type(field, entity_name="")`, `sa_column_type(field)`, `pydantic_field_args(field)`.
- URL helpers: `ts_path_expr(route)`, `py_path_expr(route)`.
- Test helpers: `hypothesis_strategy(field, entities_by_name)`, `op_symbol(op)`.
- Import sorting: `isort_names(names)` (keeps generated imports Ruff-clean).
"""


def list_builtin_templates(target: str | None = None) -> list[TemplateInfo]:
    """Return metadata for all built-in `.j2` templates, optionally filtered by target/group."""
    items: list[TemplateInfo] = []
    for path in sorted(TEMPLATES_ROOT.rglob("*.j2")):
        rel = path.relative_to(TEMPLATES_ROOT).as_posix()
        group = rel.split("/", 1)[0]
        targets, desc = _TEMPLATE_META.get(rel, ((group,), "Built-in jigspec template."))
        if target is not None and target != "all" and target not in targets and target != group:
            continue
        line_count = len(path.read_text(encoding="utf-8").splitlines())
        items.append(
            TemplateInfo(
                name=rel,
                group=group,
                targets=targets,
                lines=line_count,
                description=desc,
            )
        )
    return items


def resolve_template_name(name: str) -> str:
    """Resolve either a relative path (`backend/route_fastapi.py.j2`) or unique basename."""
    normalized = name.strip().lstrip("/")
    exact = TEMPLATES_ROOT / normalized
    if exact.is_file() and exact.suffix == ".j2":
        return exact.relative_to(TEMPLATES_ROOT).as_posix()

    matches = [
        p.relative_to(TEMPLATES_ROOT).as_posix()
        for p in sorted(TEMPLATES_ROOT.rglob("*.j2"))
        if p.name == normalized or p.stem == normalized
    ]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise ValueError(f"Ambiguous template name {name!r}; matches: {', '.join(matches)}")
    raise FileNotFoundError(
        f"Template {name!r} not found. Run `jigspec templates list` to see available templates."
    )


def copy_builtin_templates(
    selector: str,
    out_dir: Path,
    *,
    force: bool = False,
) -> CopyTemplatesResult:
    """Export one template, a group (`backend`, `runtime`), a target pack, or `all`."""
    sel = selector.strip()
    targets_or_groups = {
        "all",
        "fullstack-react",
        "python-ssr",
        "python-domain",
        "python-sdk",
        "backend",
        "frontend",
        "sdk",
        "domain",
        "ssr",
        "runtime",
    }
    if sel in targets_or_groups:
        selected = [info.name for info in list_builtin_templates(target=sel)]
    else:
        selected = [resolve_template_name(sel)]

    dest_root = out_dir.resolve()
    copied: list[str] = []
    skipped: list[str] = []

    for rel in selected:
        src = TEMPLATES_ROOT / rel
        dst = dest_root / rel
        if dst.exists() and not force:
            skipped.append(rel)
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        copied.append(rel)

    return CopyTemplatesResult(out_dir=dest_root, copied=copied, skipped=skipped)


def build_template_extraction_prompt(
    template_name: str,
    *,
    reference_files: list[Path] | None = None,
    notes: str | None = None,
    templates_dir_hint: str = "./templates",
) -> str:
    """Construct a structured AI prompt to extract a `.j2` override from validated company code."""
    resolved = resolve_template_name(template_name)
    builtin_src = (TEMPLATES_ROOT / resolved).read_text(encoding="utf-8").strip()
    targets, desc = _TEMPLATE_META.get(resolved, (("python-sdk",), ""))
    valid_targets = ("fullstack-react", "python-ssr", "python-domain", "python-sdk")
    test_target = next((t for t in targets if t in valid_targets), "python-sdk")

    sections: list[str] = [
        f"# AI Template-Extraction Brief: `{resolved}`",
        "",
        "You are helping a Tech Lead adapt a `jigspec` Jinja2 template so generated code matches "
        "an existing team's validated production conventions.",
        "",
        f"- **Target template override path:** `{templates_dir_hint}/{resolved}`",
        f"- **Template purpose:** {desc}",
        "",
        "## Strict Engineering Rules",
        "1. Preserve the exact `# AUTO-GENERATED — DO NOT EDIT` (or `// AUTO-GENERATED — DO NOT "
        "EDIT` for TypeScript) and `jigspec-spec-sha256: {{ spec_sha256 }}` header comments.",
        "2. **Never hardcode domain names, entities, routes, or secrets** from the reference "
        "code—parameterize everything using `spec`, `entities`, `routes`, and helpers below.",
        "3. Keep all business logic out of generated code; delegate to `handlers/<module>.py` "
        "through the injected `Effects` Protocol.",
        "4. Generated Python output MUST pass `ruff check` (line-length <= 100, sorted imports) "
        "and `pyright --strict` with zero errors across both sync and async specs.",
        "5. Write the resulting template to "
        f"`{templates_dir_hint}/{resolved}` and immediately verify it in a closed loop with:",
        "   ```bash",
        f"   jigspec templates test {templates_dir_hint} --target {test_target} --json",
        "   ```",
        "   Fix every reported `jinja`, `ruff`, `pyright`, or `pytest` error until `\"ok\": true`.",
        "",
        _JINJA_CONTEXT_REFERENCE.strip(),
        "",
        f"## Built-in Reference Template (`{resolved}`)",
        "```jinja",
        builtin_src,
        "```",
    ]

    if reference_files:
        sections.append("")
        sections.append("## Validated Production Reference Code (Extract Conventions From Here)")
        for ref_path in reference_files:
            resolved_ref = ref_path.resolve()
            if not resolved_ref.is_file():
                raise FileNotFoundError(f"Reference file not found: {ref_path}")
            lang = "typescript" if resolved_ref.suffix in (".ts", ".tsx") else "python"
            ref_src = resolved_ref.read_text(encoding="utf-8").strip()
            sections.extend(
                [
                    f"### `{ref_path}`",
                    f"```{lang}",
                    ref_src,
                    "```",
                ]
            )

    if notes and notes.strip():
        sections.extend(
            [
                "",
                "## Additional Team Conventions / Requirements",
                notes.strip(),
            ]
        )

    return "\n".join(sections).rstrip() + "\n"


# ---------------------------------------------------------------------------
# Self-contained reference specs + handlers for `jigspec templates test`
# ---------------------------------------------------------------------------

_REFERENCE_DOMAIN_SPEC = """\
module: quotes
version: 1
target: python-domain

paths:
  backend: backend

entities:
  - name: Quote
    persisted: false
    fields:
      - name: quote_id
        type: str
      - name: base_fee
        type: decimal
        precision: 10
        scale: 2
        gt: 0
      - name: total_cost
        type: decimal
        precision: 10
        scale: 2
        gt: 0

routes:
  - name: calculate_quote
    method: CALL
    path: /calculate_quote
    input:
      - name: base_fee
        type: decimal
        gt: 0
        le: 10000
      - name: surcharge
        type: decimal
        ge: 0
        le: 1000
    output: Quote
    effects: []

invariants:
  - name: quote_two_decimals
    route: calculate_quote
    description: total_cost is rounded to 2 decimal places
    check:
      kind: field_max_decimal_places
      field: total_cost
      places: 2
  - name: quote_covers_base
    route: calculate_quote
    description: total_cost is at least base_fee
    check:
      kind: field_gte_input
      field: total_cost
      input_field: base_fee
"""

_REFERENCE_DOMAIN_HANDLER = """\
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from generated.quotes.contract import CalculateQuoteEffects
from generated.quotes.schema import CalculateQuoteInput, QuoteSchema

_TWO = Decimal("0.01")


def handle_calculate_quote(
    payload: CalculateQuoteInput,
    effects: CalculateQuoteEffects,
) -> QuoteSchema:
    _ = effects
    raw = payload.base_fee + payload.surcharge
    total = max(raw, payload.base_fee).quantize(_TWO, rounding=ROUND_HALF_UP)
    if total < payload.base_fee:
        total = (total + _TWO).quantize(_TWO, rounding=ROUND_HALF_UP)
    return QuoteSchema(
        quote_id=f"q-{payload.base_fee}-{payload.surcharge}",
        base_fee=payload.base_fee,
        total_cost=total,
    )
"""


def _reference_crud_spec(target: TargetName) -> str:
    extra_path = ""
    if target == "fullstack-react":
        extra_path = "  frontend: frontend/src/generated/api\n"
    elif target == "python-sdk":
        extra_path = "  sdk: sdk/generated\n"
    return f"""\
module: items
version: 1
target: {target}

paths:
  backend: backend
{extra_path}
entities:
  - name: Item
    table: items
    lookup_fields: [sku]
    fields:
      - name: id
        type: uuid
        primary_key: true
        generated: true
      - name: sku
        type: str
        min_length: 2
        max_length: 32
        unique: true
      - name: price
        type: decimal
        precision: 10
        scale: 2
        gt: 0
      - name: status
        type: enum
        values: [active, archived]
        default: active

routes:
  - name: list_items
    method: GET
    path: /items
    output: Item
    output_many: true
    paginated: true
    effects: [db.read]

  - name: create_item
    method: POST
    path: /items
    status_code: 201
    input:
      - name: sku
        type: str
        min_length: 2
        max_length: 32
      - name: price
        type: decimal
        gt: 0
        le: 100000
    output: Item
    effects: [db.tx, evt.publish]

  - name: delete_item
    method: DELETE
    path: /items/{{id}}
    path_params:
      - name: id
        type: uuid
    output: null
    effects: [db.tx]

invariants:
  - name: item_active_on_create
    route: create_item
    description: New item starts with status active
    check:
      kind: field_eq
      field: status
      value: active
  - name: item_price_two_decimals
    route: create_item
    description: Stored price is rounded to at most 2 decimal places
    check:
      kind: field_max_decimal_places
      field: price
      places: 2
  - name: item_persisted
    route: create_item
    description: Created item is persisted via db.tx
    check:
      kind: effect_persisted
      entity: Item
  - name: item_event_published
    route: create_item
    description: Creating an item publishes items.created
    check:
      kind: effect_event_published
      topic: items.created
"""


_REFERENCE_CRUD_HANDLER = """\
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from uuid import uuid4

from generated.items.contract import (
    ConflictError,
    CreateItemEffects,
    DeleteItemEffects,
    ListItemsEffects,
    NotFoundError,
)
from generated.items.schema import CreateItemInput, ItemPage, ItemSchema

_TWO = Decimal("0.01")


def handle_list_items(
    skip: int,
    limit: int,
    effects: ListItemsEffects,
) -> ItemPage:
    rows = effects.list_items()
    return ItemPage(
        items=rows[skip : skip + limit],
        total=len(rows),
        skip=skip,
        limit=limit,
    )


def handle_create_item(
    payload: CreateItemInput,
    effects: CreateItemEffects,
) -> ItemSchema:
    if effects.find_item_by_sku(payload.sku) is not None:
        raise ConflictError("Duplicate SKU", code="ITEM_DUPLICATE", field="sku")
    item = ItemSchema(
        id=str(uuid4()),
        sku=payload.sku,
        price=max(Decimal("0.01"), payload.price.quantize(_TWO, rounding=ROUND_HALF_UP)),
        status="active",
    )
    saved = effects.save_item(item)
    effects.publish_event("items.created", {"id": saved.id, "sku": saved.sku})
    return saved


def handle_delete_item(
    id: str,
    effects: DeleteItemEffects,
) -> None:
    if not effects.delete_item(id):
        raise NotFoundError("Item not found", code="ITEM_NOT_FOUND")
"""


def _find_ruff_bin() -> str:
    sibling = Path(sys.executable).parent / "ruff"
    if sibling.is_file():
        return str(sibling)
    found = shutil.which("ruff")
    return found or "ruff"


def _run_ruff_check(paths: list[Path], *, project_root: Path) -> list[TemplateTestError]:
    py_files = [str(p) for p in paths if p.suffix == ".py" and p.is_file()]
    if not py_files:
        return []
    ruff_cfg = project_root / "ruff.toml"
    ruff_cfg.write_text(
        'target-version = "py312"\n'
        "line-length = 100\n\n"
        "[lint]\n"
        'select = ["E", "F", "I", "UP", "B", "SIM"]\n\n'
        "[lint.isort]\n"
        'known-first-party = ["generated", "handlers", "runtime"]\n',
        encoding="utf-8",
    )
    proc = subprocess.run(
        [
            _find_ruff_bin(),
            "check",
            "--config",
            str(ruff_cfg),
            "--output-format",
            "concise",
            *py_files,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode == 0:
        return []
    errors: list[TemplateTestError] = []
    for line in (proc.stdout + "\n" + proc.stderr).splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("Found ") or stripped.startswith("[*]"):
            continue
        errors.append(TemplateTestError(tool="ruff", message=stripped))
    return errors or [TemplateTestError(tool="ruff", message="ruff check failed")]


def test_templates_dir(
    templates_dir: Path,
    *,
    target: TargetName = "python-sdk",
) -> TemplateTestResult:
    """Validate custom `.j2` template overrides via Jinja -> Ruff -> Pyright -> Hypothesis."""
    resolved_dir = templates_dir.resolve()
    if not resolved_dir.is_dir():
        raise FileNotFoundError(f"Templates directory not found: {templates_dir}")

    overrides = sorted(
        p.relative_to(resolved_dir).as_posix() for p in resolved_dir.rglob("*.j2")
    )

    with tempfile.TemporaryDirectory(prefix="jigspec-tpl-test-") as tmp:
        root = Path(tmp)
        spec_name = "quotes" if target == "python-domain" else "items"
        spec_path = root / "specs" / f"{spec_name}.spec.yaml"
        spec_path.parent.mkdir(parents=True, exist_ok=True)
        spec_yaml = (
            _REFERENCE_DOMAIN_SPEC
            if target == "python-domain"
            else _reference_crud_spec(target)
        )
        spec_path.write_text(spec_yaml, encoding="utf-8")
        spec, _ = load_spec(spec_path)

        # Stage 1: Jinja rendering
        try:
            cg = generate_code(spec, spec_path, templates_dir=resolved_dir)
            if target != "python-domain":
                scaffold_runtime(spec, spec_path, templates_dir=resolved_dir)
        except (TemplateError, RuntimeError, ValueError) as exc:
            return TemplateTestResult(
                ok=False,
                target=target,
                stage="jinja",
                templates_dir=str(resolved_dir),
                overrides_found=overrides,
                errors=[TemplateTestError(tool="jinja2", message=str(exc))],
            )

        # Write matching reference handler
        handler_src = (
            _REFERENCE_DOMAIN_HANDLER
            if target == "python-domain"
            else _REFERENCE_CRUD_HANDLER
        )
        cg.handler_path.parent.mkdir(parents=True, exist_ok=True)
        (cg.handler_path.parent / "__init__.py").write_text("", encoding="utf-8")
        cg.handler_path.write_text(handler_src, encoding="utf-8")

        # Stage 2: Ruff lint on generated Python files
        ruff_targets = [*cg.written_files]
        runtime_dir = cg.backend_root / "runtime"
        if runtime_dir.is_dir():
            ruff_targets.extend(sorted(runtime_dir.glob("*.py")))
        ruff_errors = _run_ruff_check(ruff_targets, project_root=root)
        if ruff_errors:
            return TemplateTestResult(
                ok=False,
                target=target,
                stage="ruff",
                templates_dir=str(resolved_dir),
                overrides_found=overrides,
                errors=ruff_errors,
            )

        # Stage 3 & 4: Pyright --strict + Pytest/Hypothesis
        ver = verify_module(
            module=spec.module,
            backend_root=cg.backend_root,
            project_root=root,
        )
        if not ver.ok:
            stage: TemplateStage = "pyright" if ver.stage == "pyright" else "pytest"
            return TemplateTestResult(
                ok=False,
                target=target,
                stage=stage,
                templates_dir=str(resolved_dir),
                overrides_found=overrides,
                errors=[
                    TemplateTestError(
                        tool=e.tool,
                        file=e.file,
                        line=e.line,
                        message=(
                            f"{e.message} | counterexample: {e.counterexample}"
                            if e.counterexample
                            else e.message
                        ),
                    )
                    for e in ver.errors
                ],
            )

    return TemplateTestResult(
        ok=True,
        target=target,
        stage="passed",
        templates_dir=str(resolved_dir),
        overrides_found=overrides,
    )
