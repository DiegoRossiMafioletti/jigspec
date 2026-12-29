"""Automated tests for jigspec across all 4 targets, failure loops, overrides, and eject."""

from __future__ import annotations

import importlib.util
import json
import shutil
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from jigspec.cli import app
from jigspec.codegen import eject_module, generate_code, is_module_ejected
from jigspec.spec_schema import load_spec
from jigspec.verifier import verify_module

REPO_ROOT = Path(__file__).resolve().parent.parent
FULLSTACK_DIR = REPO_ROOT / "examples" / "fullstack-app"
SSR_DIR = REPO_ROOT / "examples" / "python-ssr"
DOMAIN_DIR = REPO_ROOT / "examples" / "python-domain"
SDK_DIR = REPO_ROOT / "examples" / "python-sdk"

runner = CliRunner()


@pytest.mark.parametrize(
    ("spec_rel", "expected_target"),
    [
        ("examples/fullstack-app/specs/orders.spec.yaml", "fullstack-react"),
        ("examples/python-ssr/specs/tasks.spec.yaml", "python-ssr"),
        ("examples/python-domain/specs/shipping.spec.yaml", "python-domain"),
        ("examples/python-sdk/specs/shipments.spec.yaml", "python-sdk"),
    ],
)
def test_build_and_verify_all_four_targets(spec_rel: str, expected_target: str) -> None:
    spec_path = REPO_ROOT / spec_rel
    spec, sha256 = load_spec(spec_path)
    assert spec.target == expected_target
    assert len(sha256) == 64

    result = runner.invoke(app, ["build", str(spec_path), "--no-llm"])
    assert result.exit_code == 0, result.output
    assert "PASS" in result.output

    verify_res = runner.invoke(app, ["verify", str(spec_path), "--json"])
    assert verify_res.exit_code == 0, verify_res.output
    payload = json.loads(verify_res.output)
    assert payload == {"ok": True, "stage": "passed", "errors": []}


def test_cli_dry_run_and_custom_templates_dir(tmp_path: Path) -> None:
    project = tmp_path / "domain_app"
    shutil.copytree(DOMAIN_DIR, project, ignore=shutil.ignore_patterns("__pycache__", "*.db"))
    spec_path = project / "specs" / "shipping.spec.yaml"

    # Dry run succeeds without writing
    dry = runner.invoke(app, ["build", str(spec_path), "--dry-run", "--no-llm"])
    assert dry.exit_code == 0, dry.output
    assert "shipping" in dry.output

    # Custom template override takes precedence via ChoiceLoader
    custom_tpls = tmp_path / "custom_templates" / "domain"
    custom_tpls.mkdir(parents=True)
    orig_tpl = (
        REPO_ROOT / "src" / "jigspec" / "templates" / "domain" / "service.py.j2"
    ).read_text(encoding="utf-8")
    (custom_tpls / "service.py.j2").write_text(
        orig_tpl + "\nCUSTOM_OVERRIDE_MARKER = True\n",
        encoding="utf-8",
    )

    spec, _ = load_spec(spec_path)
    cg = generate_code(spec, spec_path, templates_dir=tmp_path / "custom_templates")
    service_text = (cg.generated_dir / "service.py").read_text(encoding="utf-8")
    assert "CUSTOM_OVERRIDE_MARKER = True" in service_text


def test_verifier_fail_fast_on_pyright_error(tmp_path: Path) -> None:
    project = tmp_path / "app"
    shutil.copytree(
        FULLSTACK_DIR,
        project,
        ignore=shutil.ignore_patterns("node_modules", "dist", "__pycache__", "*.db"),
    )
    spec_path = project / "specs" / "orders.spec.yaml"
    spec, _ = load_spec(spec_path)
    generate_code(spec, spec_path)

    broken_handler = project / "backend" / "handlers" / "orders.py"
    broken_handler.write_text(
        '''"""Broken handler with a strict type error."""

from __future__ import annotations

from generated.orders.contract import CreateOrderEffects, ListOrdersEffects
from generated.orders.schema import CreateOrderInput, OrderSchema


def handle_create_order(
    payload: CreateOrderInput,
    effects: CreateOrderEffects,
) -> OrderSchema:
    return "not-an-order"  # intentional type error


def handle_list_orders(effects: ListOrdersEffects) -> list[OrderSchema]:
    return effects.list_orders()
''',
        encoding="utf-8",
    )

    verification = verify_module(
        module="orders",
        backend_root=project / "backend",
        project_root=project,
    )
    assert not verification.ok
    assert verification.stage == "pyright"
    assert len(verification.errors) >= 1
    assert all(err.tool == "pyright" for err in verification.errors)


def test_verifier_returns_hypothesis_counterexample_on_invariant_violation(tmp_path: Path) -> None:
    project = tmp_path / "app"
    shutil.copytree(
        FULLSTACK_DIR,
        project,
        ignore=shutil.ignore_patterns("node_modules", "dist", "__pycache__", "*.db"),
    )
    spec_path = project / "specs" / "orders.spec.yaml"
    spec, _ = load_spec(spec_path)
    generate_code(spec, spec_path)

    violating_handler = project / "backend" / "handlers" / "orders.py"
    violating_handler.write_text(
        '''"""Type-safe handler that deliberately violates an invariant."""

from __future__ import annotations

from uuid import uuid4

from generated.orders.contract import CreateOrderEffects, ListOrdersEffects
from generated.orders.schema import CreateOrderInput, OrderSchema


def handle_create_order(
    payload: CreateOrderInput,
    effects: CreateOrderEffects,
) -> OrderSchema:
    order = OrderSchema(
        id=str(uuid4()),
        customer_id=payload.customer_id,
        total=payload.total,
        status="cancelled",
    )
    saved = effects.save_order(order)
    effects.publish_event("order.created", {"order_id": saved.id})
    return saved


def handle_list_orders(effects: ListOrdersEffects) -> list[OrderSchema]:
    return effects.list_orders()
''',
        encoding="utf-8",
    )

    verification = verify_module(
        module="orders",
        backend_root=project / "backend",
        project_root=project,
    )
    assert not verification.ok
    assert verification.stage == "pytest"
    payload = json.loads(verification.to_compact_json())
    assert payload["ok"] is False
    assert payload["stage"] == "pytest"
    assert payload["errors"][0]["counterexample"] is not None
    assert "order_initial_status_pending" in payload["errors"][0]["message"]


def test_python_sdk_generated_client_roundtrip_with_mock_transport() -> None:
    spec_path = SDK_DIR / "specs" / "shipments.spec.yaml"
    spec, _ = load_spec(spec_path)
    cg = generate_code(spec, spec_path)
    assert cg.sdk_file is not None and cg.sdk_file.is_file()

    # Load generated SDK module dynamically and verify roundtrip via httpx.MockTransport
    mod_spec = importlib.util.spec_from_file_location("shipments_client_test", cg.sdk_file)
    assert mod_spec is not None and mod_spec.loader is not None
    mod: Any = importlib.util.module_from_spec(mod_spec)
    sys.modules["shipments_client_test"] = mod
    mod_spec.loader.exec_module(mod)

    stored: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/shipments":
            body = json.loads(request.content.decode("utf-8"))
            item = {
                "id": "shp-001",
                "tracking_ref": body["tracking_ref"],
                "weight_kg": str(body["weight_kg"]),
                "status": "created",
            }
            stored.append(item)
            return httpx.Response(201, json=item)
        if request.method == "GET" and request.url.path == "/shipments":
            return httpx.Response(200, json=stored)
        return httpx.Response(404, text="not found")

    transport = httpx.MockTransport(handler)
    with mod.ShipmentsClient(base_url="http://127.0.0.1:8000", transport=transport) as client:
        created = client.create_shipment(
            mod.CreateShipmentRequest(tracking_ref="TRK-42", weight_kg=Decimal("12.50"))
        )
        assert created.id == "shp-001"
        assert created.weight_kg == Decimal("12.50")
        assert created.status == "created"
        listed = client.list_shipments()
        assert len(listed) == 1
        assert listed[0].tracking_ref == "TRK-42"


def test_eject_module_detaches_backend_frontend_and_sdk(tmp_path: Path) -> None:
    # 1. Fullstack React eject
    fs_proj = tmp_path / "fullstack"
    shutil.copytree(
        FULLSTACK_DIR,
        fs_proj,
        ignore=shutil.ignore_patterns("node_modules", "dist", "__pycache__", "*.db"),
    )
    fs_spec_path = fs_proj / "specs" / "orders.spec.yaml"
    fs_spec, _ = load_spec(fs_spec_path)
    generate_code(fs_spec, fs_spec_path)

    fs_eject = eject_module("orders", fs_proj)
    assert not (fs_proj / "backend" / "generated" / "orders").exists()
    assert (fs_proj / "backend" / "orders" / "route.py").is_file()
    assert fs_eject.frontend_dest is not None and fs_eject.frontend_dest.is_file()
    assert "AUTO-GENERATED" not in (fs_proj / "backend" / "orders" / "route.py").read_text(
        encoding="utf-8"
    )
    assert is_module_ejected(fs_proj, "orders")
    with pytest.raises(RuntimeError, match="ejected"):
        generate_code(fs_spec, fs_spec_path)

    # 2. Python SDK eject
    sdk_proj = tmp_path / "sdk_app"
    shutil.copytree(SDK_DIR, sdk_proj, ignore=shutil.ignore_patterns("__pycache__", "*.db"))
    sdk_spec_path = sdk_proj / "specs" / "shipments.spec.yaml"
    sdk_spec, _ = load_spec(sdk_spec_path)
    generate_code(sdk_spec, sdk_spec_path)

    sdk_eject = eject_module("shipments", sdk_proj)
    assert sdk_eject.sdk_dest is not None and sdk_eject.sdk_dest.is_file()
    assert "AUTO-GENERATED" not in sdk_eject.sdk_dest.read_text(encoding="utf-8")


def test_cli_init_bootstraps_valid_project(tmp_path: Path) -> None:
    target_dir = tmp_path / "new_project"
    res = runner.invoke(app, ["init", str(target_dir), "--target", "python-domain"])
    assert res.exit_code == 0, res.output
    assert (target_dir / "AGENTS.md").is_file()
    assert (target_dir / "pyrightconfig.json").is_file()
    spec_file = target_dir / "specs" / "example.spec.yaml"
    assert spec_file.is_file()
    spec, _ = load_spec(spec_file)
    assert spec.module == "items"
    assert spec.target == "python-domain"


def test_v02_features_auth_path_query_pagination_secret_and_errors(tmp_path: Path) -> None:
    """Verify v0.2.0 production features end-to-end: bool defaults, table pluralization,
    optional fields, secret fields, foreign keys, auth Actor + field_matches_actor,
    path/query params, pagination, lookup_fields, and HTTP domain error mapping.
    """
    project = tmp_path / "multi_tenant_app"
    (project / "specs").mkdir(parents=True)
    (project / "backend" / "runtime").mkdir(parents=True)
    (project / "backend" / "handlers").mkdir(parents=True)

    spec_path = project / "specs" / "branches.spec.yaml"
    spec_path.write_text(
        """module: branches
version: 1
target: fullstack-react

paths:
  backend: backend
  frontend: frontend/src/generated/api

entities:
  - name: Branch
    table: branches
    lookup_fields: [code]
    fields:
      - name: id
        type: uuid
        primary_key: true
        generated: true
      - name: tenant_id
        type: uuid
        foreign_key: tenants.id
        index: true
      - name: code
        type: str
        min_length: 4
        max_length: 20
        unique: true
      - name: name
        type: str
        min_length: 1
        max_length: 120
      - name: nickname
        type: str
        required: false
        max_length: 80
      - name: api_secret_hash
        type: str
        required: false
        secret: true
      - name: is_active
        type: bool
        default: true
      - name: rate_pct
        type: decimal
        precision: 5
        scale: 2
        ge: 0
        le: 100

routes:
  - name: create_branch
    method: POST
    path: /branches
    status_code: 201
    auth: admin
    input:
      - name: code
        type: str
        min_length: 4
        max_length: 20
      - name: name
        type: str
        min_length: 1
        max_length: 120
      - name: nickname
        type: str
        required: false
        max_length: 80
      - name: rate_pct
        type: decimal
        ge: 0
        le: 100
    output: Branch
    effects: [db.tx]

  - name: list_branches
    method: GET
    path: /branches
    status_code: 200
    auth: authenticated
    query_params:
      - name: skip
        type: int
        ge: 0
        default: 0
      - name: limit
        type: int
        ge: 1
        le: 100
        default: 50
    output: Branch
    output_many: true
    paginated: true
    effects: [db.read]

  - name: get_branch
    method: GET
    path: /branches/{branch_id}
    status_code: 200
    auth: authenticated
    path_params:
      - name: branch_id
        type: uuid
    output: Branch
    effects: [db.read]

invariants:
  - name: branch_active_by_default
    route: create_branch
    description: New branches start active
    check:
      kind: field_eq
      field: is_active
      value: true

  - name: branch_belongs_to_actor_tenant
    route: create_branch
    description: Created branch must belong to the authenticated actor tenant
    check:
      kind: field_matches_actor
      field: tenant_id
      actor_field: tenant_id

  - name: branch_rate_two_decimals
    route: create_branch
    description: Rate must be quantized to 2 decimal places
    check:
      kind: field_max_decimal_places
      field: rate_pct
      places: 2

  - name: branch_persisted
    route: create_branch
    description: Branch must be persisted via db.tx
    check:
      kind: effect_persisted
      entity: Branch
""",
        encoding="utf-8",
    )

    (project / "backend" / "runtime" / "__init__.py").write_text("", encoding="utf-8")
    (project / "backend" / "runtime" / "db.py").write_text(
        "from sqlalchemy.orm import DeclarativeBase\nclass Base(DeclarativeBase):\n    pass\n",
        encoding="utf-8",
    )
    (project / "backend" / "runtime" / "auth.py").write_text(
        "from generated.branches.contract import Actor\n\n"
        "def get_current_actor() -> Actor:\n"
        '    return Actor(subject_id="u-1", tenant_id="t-1", role="user")\n\n'
        "def get_current_admin() -> Actor:\n"
        '    return Actor(subject_id="a-1", tenant_id="t-1", role="admin")\n',
        encoding="utf-8",
    )
    (project / "backend" / "runtime" / "effects.py").write_text(
        "from collections.abc import Iterator\n"
        "from generated.branches.contract import BranchesEffects, FakeBranchesEffects\n\n"
        "def get_branches_effects() -> Iterator[BranchesEffects]:\n"
        "    yield FakeBranchesEffects()\n",
        encoding="utf-8",
    )
    (project / "backend" / "handlers" / "__init__.py").write_text("", encoding="utf-8")
    (project / "backend" / "handlers" / "branches.py").write_text(
        '''"""Multi-tenant branch handlers."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from uuid import uuid4

from generated.branches.contract import (
    Actor,
    ConflictError,
    CreateBranchEffects,
    ForbiddenError,
    GetBranchEffects,
    ListBranchesEffects,
    NotFoundError,
)
from generated.branches.schema import BranchPage, BranchSchema, CreateBranchInput

_CENT = Decimal("0.01")


def handle_create_branch(
    payload: CreateBranchInput,
    actor: Actor,
    effects: CreateBranchEffects,
) -> BranchSchema:
    existing = effects.find_branch_by_code(payload.code)
    if existing is not None:
        raise ConflictError(f"Branch code {payload.code} already exists")
    branch = BranchSchema(
        id=str(uuid4()),
        tenant_id=actor.tenant_id,
        code=payload.code,
        name=payload.name,
        nickname=payload.nickname,
        is_active=True,
        rate_pct=payload.rate_pct.quantize(_CENT, rounding=ROUND_HALF_UP),
    )
    return effects.save_branch(branch)


def handle_list_branches(
    skip: int,
    limit: int,
    actor: Actor,
    effects: ListBranchesEffects,
) -> BranchPage:
    owned = [b for b in effects.list_branches() if b.tenant_id == actor.tenant_id]
    return BranchPage(
        items=owned[skip : skip + limit],
        total=len(owned),
        skip=skip,
        limit=limit,
    )


def handle_get_branch(
    branch_id: str,
    actor: Actor,
    effects: GetBranchEffects,
) -> BranchSchema:
    branch = effects.get_branch(branch_id)
    if branch is None:
        raise NotFoundError("Branch not found")
    if branch.tenant_id != actor.tenant_id:
        raise ForbiddenError("Branch belongs to another tenant")
    return branch
''',
        encoding="utf-8",
    )

    spec, _ = load_spec(spec_path)
    cg = generate_code(spec, spec_path)

    # Confirm secret field exists in SQLAlchemy Model, but NEVER in Pydantic Schema or TS client
    model_src = (cg.generated_dir / "model.py").read_text(encoding="utf-8")
    schema_src = (cg.generated_dir / "schema.py").read_text(encoding="utf-8")
    assert cg.frontend_file is not None
    ts_src = cg.frontend_file.read_text(encoding="utf-8")

    assert "api_secret_hash" in model_src
    assert 'ForeignKey("tenants.id")' in model_src
    assert "Numeric(5, 2)" in model_src
    assert "default=True" in model_src
    assert "api_secret_hash" not in schema_src
    assert "api_secret_hash" not in ts_src
    assert "BranchPage" in schema_src
    assert "BranchPage" in ts_src

    verification = verify_module(
        module="branches",
        backend_root=project / "backend",
        project_root=project,
    )
    assert verification.ok, verification.to_compact_json()
    assert verification.stage == "passed"


def test_v03_async_dto_preconditions_int_pk_rbac_lists_and_indexes(tmp_path: Path) -> None:
    """Verify all v0.3.0 features end-to-end: async: true, persisted: false DTO,
    cross-field preconditions (Pydantic + Hypothesis assume), int PK in get/delete,
    flexible RBAC roles + structured DomainError(code, field), list[T], composite indexes,
    and rich exception reporting in verifier.py.
    """
    project = tmp_path / "async_tiers_app"
    (project / "specs").mkdir(parents=True)
    (project / "backend" / "runtime").mkdir(parents=True)
    (project / "backend" / "handlers").mkdir(parents=True)

    spec_path = project / "specs" / "tiers.spec.yaml"
    spec_path.write_text(
        """module: tiers
version: 1
target: fullstack-react
async: true

paths:
  backend: backend
  frontend: frontend/src/generated/api

entities:
  - name: RateTier
    table: rate_tiers
    indexes:
      - [group_id, min_value]
    fields:
      - name: id
        type: int
        primary_key: true
        generated: true
      - name: group_id
        type: int
        ge: 1
        index: true
      - name: min_value
        type: decimal
        precision: 12
        scale: 2
        ge: 0
      - name: max_value
        type: decimal
        precision: 12
        scale: 2
        required: false
        gt: 0
      - name: rate
        type: decimal
        precision: 5
        scale: 4
        ge: 0
        le: 1
      - name: tags
        type: list
        items_type: str

  - name: TierSummary
    persisted: false
    fields:
      - name: tier_count
        type: int
        ge: 0
      - name: blended_factor
        type: decimal
        precision: 8
        scale: 6
        gt: 0
        le: 1
      - name: active_tags
        type: list
        items_type: str

routes:
  - name: create_tier
    method: POST
    path: /tiers
    status_code: 201
    roles: [admin, manager]
    input:
      - name: group_id
        type: int
        ge: 1
      - name: min_value
        type: decimal
        ge: 0
        le: 10000
      - name: max_value
        type: decimal
        required: false
        gt: 0
        le: 100000
      - name: rate
        type: decimal
        ge: 0
        le: 1
      - name: tags
        type: list
        items_type: str
        max_length: 5
    preconditions:
      - op: gt
        left: max_value
        right: min_value
        message: max_value must be strictly greater than min_value
    output: RateTier
    effects: [db.tx]

  - name: summarize_factors
    method: POST
    path: /tiers/summarize
    status_code: 200
    auth: authenticated
    input:
      - name: percentages
        type: list
        items_type: decimal
        min_length: 1
        max_length: 5
    output: TierSummary
    effects: [db.read]

invariants:
  - name: tier_persisted
    route: create_tier
    description: Created tier must be persisted via async db.tx
    check:
      kind: effect_persisted
      entity: RateTier

  - name: blended_factor_six_decimals
    route: summarize_factors
    description: Blended factor must have at most 6 decimal places
    check:
      kind: field_max_decimal_places
      field: blended_factor
      places: 6

  - name: blended_factor_positive
    route: summarize_factors
    description: Blended factor must remain positive
    check:
      kind: field_gt
      field: blended_factor
      value: 0
""",
        encoding="utf-8",
    )

    (project / "backend" / "runtime" / "__init__.py").write_text("", encoding="utf-8")
    (project / "backend" / "runtime" / "db.py").write_text(
        "from sqlalchemy.orm import DeclarativeBase\nclass Base(DeclarativeBase):\n    pass\n",
        encoding="utf-8",
    )
    (project / "backend" / "runtime" / "auth.py").write_text(
        "from generated.tiers.contract import Actor\n\n"
        "def get_current_actor() -> Actor:\n"
        '    return Actor(subject_id="u-1", tenant_id="t-1", role="manager", roles=("manager",))\n',
        encoding="utf-8",
    )
    (project / "backend" / "runtime" / "effects.py").write_text(
        "from collections.abc import AsyncIterator\n"
        "from generated.tiers.contract import FakeTiersEffects, TiersEffects\n\n"
        "_STORE = FakeTiersEffects()\n\n"
        "async def get_tiers_effects() -> AsyncIterator[TiersEffects]:\n"
        "    yield _STORE\n",
        encoding="utf-8",
    )
    (project / "backend" / "handlers" / "__init__.py").write_text("", encoding="utf-8")
    (project / "backend" / "handlers" / "tiers.py").write_text(
        '''"""Async tier handlers exercising v0.3.0 features."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from generated.tiers.contract import (
    Actor,
    ConflictError,
    CreateTierEffects,
    SummarizeFactorsEffects,
)
from generated.tiers.schema import (
    CreateTierInput,
    RateTierSchema,
    SummarizeFactorsInput,
    TierSummarySchema,
)

_SIX = Decimal("0.000001")
_HUNDRED = Decimal("100")


async def handle_create_tier(
    payload: CreateTierInput,
    actor: Actor,
    effects: CreateTierEffects,
) -> RateTierSchema:
    _ = actor
    existing = await effects.list_rate_tiers()
    for row in existing:
        if row.group_id == payload.group_id and row.min_value == payload.min_value:
            raise ConflictError(
                "Duplicate tier boundary",
                code="TIER_DUPLICATE",
                field="min_value",
            )
    next_id = max((r.id for r in existing), default=0) + 1
    tier = RateTierSchema(
        id=next_id,
        group_id=payload.group_id,
        min_value=payload.min_value,
        max_value=payload.max_value,
        rate=payload.rate,
        tags=payload.tags,
    )
    return await effects.save_rate_tier(tier)


async def handle_summarize_factors(
    payload: SummarizeFactorsInput,
    actor: Actor,
    effects: SummarizeFactorsEffects,
) -> TierSummarySchema:
    _ = actor
    tiers = await effects.list_rate_tiers()
    factor = Decimal("1")
    for pct in payload.percentages:
        clamped = min(max(pct, Decimal("0")), Decimal("99"))
        factor *= Decimal("1") - clamped / _HUNDRED
    quantized = max(Decimal("0.000001"), factor.quantize(_SIX, rounding=ROUND_HALF_UP))
    tags = sorted({tag for t in tiers for tag in t.tags})
    return TierSummarySchema(
        tier_count=len(tiers),
        blended_factor=quantized,
        active_tags=tags,
    )
''',
        encoding="utf-8",
    )

    spec, _ = load_spec(spec_path)
    cg = generate_code(spec, spec_path)

    model_src = (cg.generated_dir / "model.py").read_text(encoding="utf-8")
    contract_src = (cg.generated_dir / "contract.py").read_text(encoding="utf-8")
    schema_src = (cg.generated_dir / "schema.py").read_text(encoding="utf-8")
    route_src = (cg.generated_dir / "route.py").read_text(encoding="utf-8")

    # 1. persisted: false DTO excluded from model.py and DB methods in contract.py
    assert "RateTierModel" in model_src
    assert "TierSummaryModel" not in model_src
    assert 'Index("ix_rate_tiers_group_id_min_value"' in model_src
    assert "save_tier_summary" not in contract_src
    # 2. int PK derived dynamically on get/delete & async def generated
    assert "async def get_rate_tier(self, item_id: int)" in contract_src
    assert "async def delete_rate_tier(self, item_id: int)" in contract_src
    # 3. Precondition compiled into @model_validator
    assert "@model_validator" in schema_src
    # 4. RBAC role check + structured DomainError mapper in route.py
    assert "actor.has_role('admin', 'manager')" in route_src
    assert "_error_detail(exc)" in route_src

    verification = verify_module(
        module="tiers",
        backend_root=project / "backend",
        project_root=project,
    )
    assert verification.ok, verification.to_compact_json()
    assert verification.stage == "passed"


def test_v04_realworld_compatibility_suite(tmp_path: Path) -> None:
    """RealWorld (Conduit) compatibility test verifying v0.4.0 features:
    nested DTO (`ref`), 1:N `filter_fields`, `ondelete: CASCADE`, `auth: optional`,
    automatic `skip`/`limit` pagination end-to-end, `output: null` (`204 No Content`),
    TS path parameter interpolation + `RequestOptions`, and Ruff-clean generated code.
    """
    import subprocess
    import sys

    project = tmp_path / "realworld_app"
    (project / "specs").mkdir(parents=True)
    (project / "backend" / "runtime").mkdir(parents=True)
    (project / "backend" / "handlers").mkdir(parents=True)

    spec_path = project / "specs" / "articles.spec.yaml"
    spec_path.write_text(
        """module: articles
version: 1
target: fullstack-react

paths:
  backend: backend
  frontend: frontend/src/generated/api

entities:
  - name: Article
    table: articles
    filter_fields: [author_username]
    indexes:
      - [author_username, created_at]
    fields:
      - name: slug
        type: str
        primary_key: true
        generated: true
        min_length: 1
        max_length: 255
      - name: title
        type: str
        min_length: 1
        max_length: 200
      - name: body
        type: str
        min_length: 1
      - name: tag_list
        type: list
        items_type: str
        required: false
      - name: author_username
        type: str
        index: true
      - name: author
        type: ref
        ref: Profile
      - name: favorited
        type: bool
        default: false
      - name: favorites_count
        type: int
        ge: 0
        default: 0
      - name: created_at
        type: datetime
        generated: true

  - name: Profile
    persisted: false
    fields:
      - name: username
        type: str
      - name: bio
        type: str
        required: false
      - name: following
        type: bool
        default: false

  - name: Comment
    table: comments
    filter_fields: [article_slug]
    fields:
      - name: id
        type: int
        primary_key: true
        generated: true
      - name: article_slug
        type: str
        foreign_key: articles.slug
        ondelete: CASCADE
        index: true
      - name: body
        type: str
        min_length: 1
      - name: author
        type: ref
        ref: Profile
      - name: created_at
        type: datetime
        generated: true

routes:
  - name: list_articles
    method: GET
    path: /articles
    auth: optional
    query_params:
      - name: tag
        type: str
        required: false
      - name: author
        type: str
        required: false
    output: Article
    output_many: true
    paginated: true
    effects: [db.read]

  - name: get_article
    method: GET
    path: /articles/{slug}
    auth: optional
    path_params:
      - name: slug
        type: str
        min_length: 1
    output: Article
    effects: [db.read]

  - name: create_article
    method: POST
    path: /articles
    status_code: 201
    auth: authenticated
    input:
      - name: title
        type: str
        min_length: 1
        max_length: 200
      - name: body
        type: str
        min_length: 1
      - name: tag_list
        type: list
        items_type: str
        required: false
    output: Article
    effects: [db.tx, evt.publish]

  - name: delete_article
    method: DELETE
    path: /articles/{slug}
    auth: authenticated
    path_params:
      - name: slug
        type: str
        min_length: 1
    output: null
    effects: [db.tx]

  - name: list_comments
    method: GET
    path: /articles/{slug}/comments
    auth: optional
    path_params:
      - name: slug
        type: str
        min_length: 1
    output: Comment
    output_many: true
    effects: [db.read]

invariants:
  - name: list_articles_pagination_bounds
    route: list_articles
    description: Paginated list response preserves non-negative total
    check:
      kind: field_gte
      field: favorites_count
      value: 0

  - name: article_author_matches_actor
    route: create_article
    description: Created article author_username equals authenticated subject_id
    check:
      kind: field_matches_actor
      field: author_username
      actor_field: subject_id

  - name: article_persisted
    route: create_article
    description: Created article is persisted
    check:
      kind: effect_persisted
      entity: Article

  - name: article_event_published
    route: create_article
    description: Creating an article publishes articles.created
    check:
      kind: effect_event_published
      topic: articles.created
""",
        encoding="utf-8",
    )

    # Remove output-field invariant on paginated route (ArticlePage has total, not favorites_count)
    spec_text = spec_path.read_text(encoding="utf-8").replace(
        """  - name: list_articles_pagination_bounds
    route: list_articles
    description: Paginated list response preserves non-negative total
    check:
      kind: field_gte
      field: favorites_count
      value: 0

""",
        "",
    )
    spec_path.write_text(spec_text, encoding="utf-8")

    (project / "backend" / "runtime" / "__init__.py").write_text("", encoding="utf-8")
    (project / "backend" / "runtime" / "db.py").write_text(
        "from sqlalchemy.orm import DeclarativeBase\nclass Base(DeclarativeBase):\n    pass\n",
        encoding="utf-8",
    )
    (project / "backend" / "runtime" / "auth.py").write_text(
        "from generated.articles.contract import Actor\n\n"
        "def get_current_actor() -> Actor:\n"
        '    return Actor(subject_id="alice", tenant_id="default", role="user")\n\n'
        "def get_optional_actor() -> Actor | None:\n"
        "    return None\n",
        encoding="utf-8",
    )
    (project / "backend" / "runtime" / "effects.py").write_text(
        "from generated.articles.contract import ArticlesEffects, FakeArticlesEffects\n\n"
        "_STORE = FakeArticlesEffects()\n\n"
        "def get_articles_effects() -> ArticlesEffects:\n"
        "    return _STORE\n",
        encoding="utf-8",
    )
    (project / "backend" / "handlers" / "__init__.py").write_text("", encoding="utf-8")
    (project / "backend" / "handlers" / "articles.py").write_text(
        '''"""RealWorld-compatible article handlers exercising v0.4.0 features."""

from __future__ import annotations

from datetime import UTC, datetime
import re

from generated.articles.contract import (
    Actor,
    CreateArticleEffects,
    DeleteArticleEffects,
    ForbiddenError,
    GetArticleEffects,
    ListArticlesEffects,
    ListCommentsEffects,
    NotFoundError,
)
from generated.articles.schema import (
    ArticlePage,
    ArticleSchema,
    CommentSchema,
    CreateArticleInput,
    ProfileSchema,
)


def handle_list_articles(
    tag: str | None,
    author: str | None,
    skip: int,
    limit: int,
    actor: Actor | None,
    effects: ListArticlesEffects,
) -> ArticlePage:
    _ = actor
    items = (
        effects.list_articles_by_author_username(author)
        if author is not None
        else effects.list_articles()
    )
    if tag is not None:
        items = [a for a in items if a.tag_list and tag in a.tag_list]
    return ArticlePage(
        items=items[skip : skip + limit],
        total=len(items),
        skip=skip,
        limit=limit,
    )


def handle_get_article(
    slug: str,
    actor: Actor | None,
    effects: GetArticleEffects,
) -> ArticleSchema:
    _ = actor
    article = effects.get_article(slug)
    if article is None:
        raise NotFoundError("Article not found")
    return article


def handle_create_article(
    payload: CreateArticleInput,
    actor: Actor,
    effects: CreateArticleEffects,
) -> ArticleSchema:
    slug = re.sub(r"[^a-z0-9]+", "-", payload.title.lower()).strip("-") or "article"
    article = ArticleSchema(
        slug=slug,
        title=payload.title,
        body=payload.body,
        tag_list=payload.tag_list,
        author_username=actor.subject_id,
        author=ProfileSchema(username=actor.subject_id, bio=None, following=False),
        favorited=False,
        favorites_count=0,
        created_at=datetime.now(UTC),
    )
    saved = effects.save_article(article)
    effects.publish_event("articles.created", {"slug": saved.slug})
    return saved


def handle_delete_article(
    slug: str,
    actor: Actor,
    effects: DeleteArticleEffects,
) -> None:
    article = effects.get_article(slug)
    if article is None:
        raise NotFoundError("Article not found")
    if article.author_username != actor.subject_id:
        raise ForbiddenError("Only the author can delete this article")
    effects.delete_article(slug)


def handle_list_comments(
    slug: str,
    actor: Actor | None,
    effects: ListCommentsEffects,
) -> list[CommentSchema]:
    _ = actor
    return effects.list_comments_by_article_slug(slug)
''',
        encoding="utf-8",
    )

    spec, _ = load_spec(spec_path)
    cg = generate_code(spec, spec_path)

    model_src = (cg.generated_dir / "model.py").read_text(encoding="utf-8")
    schema_src = (cg.generated_dir / "schema.py").read_text(encoding="utf-8")
    contract_src = (cg.generated_dir / "contract.py").read_text(encoding="utf-8")
    route_src = (cg.generated_dir / "route.py").read_text(encoding="utf-8")
    assert cg.frontend_file is not None
    ts_src = cg.frontend_file.read_text(encoding="utf-8")

    # Topological ordering: ProfileSchema emitted before ArticleSchema
    assert schema_src.index("class ProfileSchema") < schema_src.index("class ArticleSchema")
    # ondelete: CASCADE in model.py
    assert 'ForeignKey("articles.slug", ondelete="CASCADE")' in model_src
    # 1:N filter_fields generated in contract.py
    assert "list_comments_by_article_slug" in contract_src
    assert "list_articles_by_author_username" in contract_src
    # auth: optional + 204 No Content + auto skip/limit pagination in route.py
    assert "get_optional_actor" in route_src
    assert "response_model=None," in route_src
    assert "status_code=204," in route_src
    assert "skip: Annotated[int, Query(ge=0.0)] = 0," in route_src
    assert "limit: Annotated[int, Query(ge=1.0, le=200.0)] = 20," in route_src
    # TS client P0 fixes: path interpolation + skip/limit + void 204 + RequestOptions
    assert "${encodeURIComponent(String(slug))}" in ts_src
    assert "{slug}" not in ts_src
    assert "Promise<void>" in ts_src
    assert "RequestOptions" in ts_src
    assert "skip?: number;" in ts_src
    assert "limit?: number;" in ts_src

    verification = verify_module(
        module="articles",
        backend_root=project / "backend",
        project_root=project,
    )
    assert verification.ok, verification.to_compact_json()
    assert verification.stage == "passed"

    # Generated files must pass ruff cleanly with 0 errors
    ruff_bin = str(Path(sys.executable).parent / "ruff")
    ruff_proc = subprocess.run(
        [
            ruff_bin,
            "check",
            "--config",
            str(REPO_ROOT / "pyproject.toml"),
            str(cg.generated_dir),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert ruff_proc.returncode == 0, ruff_proc.stdout + ruff_proc.stderr


def test_v04_async_sdk_dict_scopes_and_conditional_preconditions(tmp_path: Path) -> None:
    """Verify v0.4.0 async SaaS/SDK features:
    `roles` with `:` scopes, `type: dict` with `value_type: int`, `required_if` /
    `forbidden_if` preconditions, `AsyncDiscountsClient` + `bearer_token` + URL `quote(...)`,
    `output: null` (`204`), dotted exception parsing in verifier.py, and Ruff-clean code.
    """
    import subprocess
    import sys

    project = tmp_path / "async_discounts_app"
    (project / "specs").mkdir(parents=True)
    (project / "backend" / "runtime").mkdir(parents=True)
    (project / "backend" / "handlers").mkdir(parents=True)

    spec_path = project / "specs" / "discounts.spec.yaml"
    spec_path.write_text(
        """module: discounts
version: 1
target: python-sdk
async: true

paths:
  backend: backend
  sdk: sdk/generated

entities:
  - name: Discount
    table: discounts
    lookup_fields: [code]
    filter_fields: [organization_id]
    indexes:
      - [organization_id, code]
    fields:
      - name: id
        type: uuid
        primary_key: true
        generated: true
      - name: organization_id
        type: uuid
        foreign_key: organizations.id
        ondelete: CASCADE
        index: true
      - name: name
        type: str
        min_length: 1
        max_length: 255
      - name: code
        type: str
        required: false
        min_length: 3
        max_length: 64
      - name: duration
        type: enum
        values: [once, forever, repeating]
      - name: duration_in_months
        type: int
        required: false
        ge: 1
        le: 999
      - name: amounts
        type: dict
        value_type: int
        required: false
      - name: starts_at
        type: datetime
        required: false
      - name: ends_at
        type: datetime
        required: false
      - name: redemptions_count
        type: int
        ge: 0
        default: 0

routes:
  - name: list_discounts
    method: GET
    path: /discounts
    roles: [discounts:read]
    query_params:
      - name: organization_id
        type: uuid
        required: false
    output: Discount
    output_many: true
    paginated: true
    effects: [db.read]

  - name: create_discount
    method: POST
    path: /discounts
    status_code: 201
    roles: [discounts:write]
    input:
      - name: name
        type: str
        min_length: 1
        max_length: 255
      - name: code
        type: str
        required: false
        min_length: 3
        max_length: 64
      - name: duration
        type: enum
        values: [once, forever, repeating]
      - name: duration_in_months
        type: int
        required: false
        ge: 1
        le: 999
      - name: amounts
        type: dict
        value_type: int
        required: false
      - name: starts_at
        type: datetime
        required: false
      - name: ends_at
        type: datetime
        required: false
    preconditions:
      - op: lt
        left: starts_at
        right: ends_at
        message: starts_at must be before ends_at
      - op: required_if
        field: duration_in_months
        when_field: duration
        when_value: repeating
        message: duration_in_months is required when duration is repeating
    output: Discount
    effects: [db.tx]

  - name: delete_discount
    method: DELETE
    path: /discounts/{id}
    roles: [discounts:write]
    path_params:
      - name: id
        type: uuid
    output: null
    effects: [db.tx]

invariants:
  - name: discount_zero_redemptions
    route: create_discount
    description: Created discount starts with zero redemptions
    check:
      kind: field_eq
      field: redemptions_count
      value: 0

  - name: discount_persisted
    route: create_discount
    description: Created discount is persisted
    check:
      kind: effect_persisted
      entity: Discount
""",
        encoding="utf-8",
    )

    (project / "backend" / "runtime" / "__init__.py").write_text("", encoding="utf-8")
    (project / "backend" / "runtime" / "db.py").write_text(
        "from sqlalchemy.orm import DeclarativeBase\nclass Base(DeclarativeBase):\n    pass\n",
        encoding="utf-8",
    )
    (project / "backend" / "runtime" / "auth.py").write_text(
        "from generated.discounts.contract import Actor\n\n"
        "async def get_current_actor() -> Actor:\n"
        '    return Actor(subject_id="u-1", tenant_id="org-1", role="discounts:write", '
        'roles=("discounts:read", "discounts:write"))\n',
        encoding="utf-8",
    )
    (project / "backend" / "runtime" / "effects.py").write_text(
        "from generated.discounts.contract import DiscountsEffects, FakeDiscountsEffects\n\n"
        "_STORE = FakeDiscountsEffects()\n\n"
        "async def get_discounts_effects() -> DiscountsEffects:\n"
        "    return _STORE\n",
        encoding="utf-8",
    )
    (project / "backend" / "handlers" / "__init__.py").write_text("", encoding="utf-8")
    handler_path = project / "backend" / "handlers" / "discounts.py"
    handler_path.write_text(
        '''"""Async discount handlers exercising v0.4.0 features."""

from __future__ import annotations

from uuid import uuid4

from generated.discounts.contract import (
    Actor,
    CreateDiscountEffects,
    DeleteDiscountEffects,
    ListDiscountsEffects,
    NotFoundError,
    ValidationDomainError,
)
from generated.discounts.schema import (
    CreateDiscountInput,
    DiscountPage,
    DiscountSchema,
)


async def handle_list_discounts(
    organization_id: str | None,
    skip: int,
    limit: int,
    actor: Actor,
    effects: ListDiscountsEffects,
) -> DiscountPage:
    org_id = organization_id or actor.tenant_id
    items = await effects.list_discounts_by_organization_id(org_id)
    return DiscountPage(
        items=items[skip : skip + limit],
        total=len(items),
        skip=skip,
        limit=limit,
    )


async def handle_create_discount(
    payload: CreateDiscountInput,
    actor: Actor,
    effects: CreateDiscountEffects,
) -> DiscountSchema:
    if payload.duration == "repeating" and payload.duration_in_months is None:
        raise ValidationDomainError("duration_in_months is required when duration is repeating")
    discount = DiscountSchema(
        id=str(uuid4()),
        organization_id=actor.tenant_id,
        name=payload.name,
        code=payload.code,
        duration=payload.duration,
        duration_in_months=payload.duration_in_months,
        amounts=payload.amounts,
        starts_at=payload.starts_at,
        ends_at=payload.ends_at,
        redemptions_count=0,
    )
    return await effects.save_discount(discount)


async def handle_delete_discount(
    id: str,
    actor: Actor,
    effects: DeleteDiscountEffects,
) -> None:
    existing = await effects.get_discount(id)
    if existing is None or existing.organization_id != actor.tenant_id:
        raise NotFoundError("Discount not found")
    await effects.delete_discount(id)
''',
        encoding="utf-8",
    )

    spec, _ = load_spec(spec_path)
    cg = generate_code(spec, spec_path)

    assert cg.sdk_file is not None
    sdk_src = cg.sdk_file.read_text(encoding="utf-8")
    route_src = (cg.generated_dir / "route.py").read_text(encoding="utf-8")
    schema_src = (cg.generated_dir / "schema.py").read_text(encoding="utf-8")

    assert "actor.has_role('discounts:write')" in route_src
    assert "amounts: dict[str, int] | None" in schema_src
    assert "class AsyncDiscountsClient:" in sdk_src
    assert "bearer_token: str | None = None" in sdk_src
    assert "quote(str(id), safe='')" in sdk_src
    assert "skip: int = 0," in sdk_src
    assert "limit: int = 20," in sdk_src
    assert ") -> None:" in sdk_src
    assert "@model_validator" in sdk_src

    # Verify clean pass with Pyright strict + Hypothesis
    verification = verify_module(
        module="discounts",
        backend_root=project / "backend",
        project_root=project,
    )
    assert verification.ok, verification.to_compact_json()
    assert verification.stage == "passed"

    # Verify generated backend + SDK pass Ruff with 0 errors
    ruff_bin = str(Path(sys.executable).parent / "ruff")
    ruff_proc = subprocess.run(
        [
            ruff_bin,
            "check",
            "--config",
            str(REPO_ROOT / "pyproject.toml"),
            str(cg.generated_dir),
            str(cg.sdk_file),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert ruff_proc.returncode == 0, ruff_proc.stdout + ruff_proc.stderr

    # Verify dotted exception names (e.g. generated.discounts.contract.ValidationDomainError)
    # are preserved verbatim in verifier.py JSON instead of falling back to "Assertion failed".
    handler_path.write_text(
        handler_path.read_text(encoding="utf-8").replace(
            "return await effects.save_discount(discount)",
            'raise ValidationDomainError("Custom business error")',
        ),
        encoding="utf-8",
    )
    failed = verify_module(
        module="discounts",
        backend_root=project / "backend",
        project_root=project,
    )
    assert not failed.ok
    assert failed.stage == "pytest"
    assert any("Custom business error" in err.message for err in failed.errors), (
        failed.to_compact_json()
    )


def test_v05_scaffold_runtime_sync_and_async_pyright_ruff_and_sqlite(tmp_path: Path) -> None:
    """Verify `scaffold-runtime` generates Pyright-strict + Ruff-clean concrete SQLAlchemy
    adapters for both sync and async specs, respects non-overwrite semantics, and runs
    end-to-end against a real SQLite database via FastAPI TestClient.
    """
    import importlib
    import os
    import subprocess
    import sys

    from fastapi.testclient import TestClient

    from jigspec.codegen import init_project, scaffold_runtime

    # --- 1. Sync spec with real SQLite E2E ---
    sync_proj = tmp_path / "sync_bookmarks"
    init_project(sync_proj, target="fullstack-react")
    (sync_proj / "backend" / "handlers").mkdir(parents=True)
    spec_path = sync_proj / "specs" / "bookmarks.spec.yaml"
    spec_path.write_text(
        """module: bookmarks
version: 1
target: fullstack-react

paths:
  backend: backend
  frontend: frontend/src/generated/api

entities:
  - name: TagMeta
    persisted: false
    fields:
      - name: label
        type: str

  - name: Bookmark
    table: bookmarks
    lookup_fields: [slug]
    filter_fields: [folder]
    fields:
      - name: id
        type: uuid
        primary_key: true
        generated: true
      - name: slug
        type: str
        unique: true
        min_length: 1
        max_length: 64
      - name: folder
        type: str
        index: true
      - name: meta
        type: ref
        ref: TagMeta

routes:
  - name: create_bookmark
    method: POST
    path: /bookmarks
    status_code: 201
    input:
      - name: slug
        type: str
        min_length: 1
        max_length: 64
      - name: folder
        type: str
        min_length: 1
      - name: label
        type: str
        min_length: 1
    output: Bookmark
    effects: [db.tx, evt.publish]

  - name: list_bookmarks
    method: GET
    path: /bookmarks
    query_params:
      - name: folder
        type: str
        required: false
    output: Bookmark
    output_many: true
    paginated: true
    effects: [db.read]

  - name: delete_bookmark
    method: DELETE
    path: /bookmarks/{id}
    path_params:
      - name: id
        type: uuid
    output: null
    effects: [db.tx]

invariants:
  - name: bookmark_persisted
    route: create_bookmark
    description: Created bookmark is persisted
    check:
      kind: effect_persisted
      entity: Bookmark
""",
        encoding="utf-8",
    )

    spec, spec_sha = load_spec(spec_path)
    cg = generate_code(spec, spec_path)
    sc = scaffold_runtime(spec, spec_path)
    assert len(sc.written) == 4  # runtime/__init__.py, db.py, effects.py, main.py
    assert not sc.skipped

    # Re-running without --force must skip all existing files
    sc2 = scaffold_runtime(spec, spec_path)
    assert not sc2.written
    assert len(sc2.skipped) == len(sc.written)

    (sync_proj / "backend" / "handlers" / "__init__.py").write_text("", encoding="utf-8")
    (sync_proj / "backend" / "handlers" / "bookmarks.py").write_text(
        f'''# jigspec-spec-sha256: {spec_sha}
"""Bookmarks handler."""

from __future__ import annotations

from uuid import uuid4

from generated.bookmarks.contract import (
    ConflictError,
    CreateBookmarkEffects,
    DeleteBookmarkEffects,
    ListBookmarksEffects,
    NotFoundError,
)
from generated.bookmarks.schema import (
    BookmarkPage,
    BookmarkSchema,
    CreateBookmarkInput,
    TagMetaSchema,
)


def handle_create_bookmark(
    payload: CreateBookmarkInput,
    effects: CreateBookmarkEffects,
) -> BookmarkSchema:
    if effects.find_bookmark_by_slug(payload.slug) is not None:
        raise ConflictError("Duplicate slug")
    bm = BookmarkSchema(
        id=str(uuid4()),
        slug=payload.slug,
        folder=payload.folder,
        meta=TagMetaSchema(label=payload.label),
    )
    saved = effects.save_bookmark(bm)
    effects.publish_event("bookmarks.created", {{"id": saved.id}})
    return saved


def handle_list_bookmarks(
    folder: str | None,
    skip: int,
    limit: int,
    effects: ListBookmarksEffects,
) -> BookmarkPage:
    items = (
        effects.list_bookmarks_by_folder(folder)
        if folder is not None
        else effects.list_bookmarks()
    )
    return BookmarkPage(items=items[skip : skip + limit], total=len(items), skip=skip, limit=limit)


def handle_delete_bookmark(id: str, effects: DeleteBookmarkEffects) -> None:
    if not effects.delete_bookmark(id):
        raise NotFoundError("Bookmark not found")
''',
        encoding="utf-8",
    )

    # Pyright strict + Ruff on generated + runtime + main.py
    pyright_bin = str(Path(sys.executable).parent / "pyright")
    ruff_bin = str(Path(sys.executable).parent / "ruff")
    env = os.environ.copy()
    env["PYTHONPATH"] = str(sync_proj / "backend")

    pr = subprocess.run(
        [
            pyright_bin,
            "--pythonpath",
            sys.executable,
            "-p",
            str(sync_proj / "pyrightconfig.json"),
            str(sync_proj / "backend"),
        ],
        capture_output=True,
        text=True,
        cwd=str(sync_proj),
        env=env,
        check=False,
    )
    assert pr.returncode == 0, pr.stdout + pr.stderr

    rf = subprocess.run(
        [
            ruff_bin,
            "check",
            "--config",
            str(REPO_ROOT / "pyproject.toml"),
            str(sync_proj / "backend"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert rf.returncode == 0, rf.stdout + rf.stderr

    # Real SQLite end-to-end HTTP test via FastAPI TestClient
    db_file = sync_proj / "test.db"
    old_db_url = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = f"sqlite:///{db_file}"
    sys.path.insert(0, str(sync_proj / "backend"))
    # Clear any cached top-level modules from other tests
    for mod_name in list(sys.modules):
        if mod_name in ("main", "runtime", "generated", "handlers") or mod_name.startswith(
            ("runtime.", "generated.", "handlers.")
        ):
            del sys.modules[mod_name]
    try:
        main_mod = importlib.import_module("main")
        with TestClient(main_mod.app) as client:
            assert client.get("/health").json() == {"status": "ok"}
            created = client.post(
                "/bookmarks",
                json={"slug": "python-docs", "folder": "dev", "label": "reference"},
            )
            assert created.status_code == 201, created.text
            bm_id = created.json()["id"]
            assert created.json()["meta"] == {"label": "reference"}

            listed = client.get("/bookmarks?folder=dev&skip=0&limit=10")
            assert listed.status_code == 200
            assert listed.json()["total"] == 1

            deleted = client.delete(f"/bookmarks/{bm_id}")
            assert deleted.status_code == 204
            assert client.get("/bookmarks").json()["total"] == 0
    finally:
        sys.path.remove(str(sync_proj / "backend"))
        if old_db_url is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = old_db_url
        for mod_name in list(sys.modules):
            if mod_name in ("main", "runtime", "generated", "handlers") or mod_name.startswith(
                ("runtime.", "generated.", "handlers.")
            ):
                del sys.modules[mod_name]

    # --- 2. Async spec with auth: optional + roles + Pyright strict + Ruff ---
    async_proj = tmp_path / "async_notes"
    init_project(async_proj, target="python-sdk")
    (async_proj / "backend" / "handlers").mkdir(parents=True)
    async_spec_path = async_proj / "specs" / "notes.spec.yaml"
    async_spec_path.write_text(
        """module: notes
version: 1
target: python-sdk
async: true

entities:
  - name: Note
    table: notes
    fields:
      - name: id
        type: uuid
        primary_key: true
        generated: true
      - name: body
        type: str
        min_length: 1

routes:
  - name: list_notes
    method: GET
    path: /notes
    auth: optional
    output: Note
    output_many: true
    effects: [db.read]
  - name: create_note
    method: POST
    path: /notes
    status_code: 201
    roles: [notes:write]
    input:
      - name: body
        type: str
        min_length: 1
    output: Note
    effects: [db.tx]
""",
        encoding="utf-8",
    )
    a_spec, a_sha = load_spec(async_spec_path)
    generate_code(a_spec, async_spec_path)
    a_sc = scaffold_runtime(a_spec, async_spec_path)
    assert any(p.name == "auth.py" for p in a_sc.written)
    (async_proj / "backend" / "handlers" / "__init__.py").write_text("", encoding="utf-8")
    (async_proj / "backend" / "handlers" / "notes.py").write_text(
        f"# jigspec-spec-sha256: {a_sha}\n"
        "from __future__ import annotations\n"
        "from uuid import uuid4\n"
        "from generated.notes.contract import Actor, CreateNoteEffects, ListNotesEffects\n"
        "from generated.notes.schema import CreateNoteInput, NoteSchema\n\n"
        "async def handle_list_notes(\n"
        "    actor: Actor | None, effects: ListNotesEffects\n"
        ") -> list[NoteSchema]:\n"
        "    _ = actor\n"
        "    return await effects.list_notes()\n\n"
        "async def handle_create_note(\n"
        "    payload: CreateNoteInput, actor: Actor, effects: CreateNoteEffects\n"
        ") -> NoteSchema:\n"
        "    _ = actor\n"
        "    return await effects.save_note(NoteSchema(id=str(uuid4()), body=payload.body))\n",
        encoding="utf-8",
    )
    env2 = os.environ.copy()
    env2["PYTHONPATH"] = str(async_proj / "backend")
    pr2 = subprocess.run(
        [
            pyright_bin,
            "--pythonpath",
            sys.executable,
            "-p",
            str(async_proj / "pyrightconfig.json"),
            str(async_proj / "backend"),
        ],
        capture_output=True,
        text=True,
        cwd=str(async_proj),
        env=env2,
        check=False,
    )
    assert pr2.returncode == 0, pr2.stdout + pr2.stderr

    rf2 = subprocess.run(
        [
            ruff_bin,
            "check",
            "--config",
            str(REPO_ROOT / "pyproject.toml"),
            str(async_proj / "backend" / "runtime"),
            str(async_proj / "backend" / "main.py"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert rf2.returncode == 0, rf2.stdout + rf2.stderr
    _ = cg


def test_v05_check_drift_guard_and_from_openapi_and_llm_benchmark(tmp_path: Path) -> None:
    """Verify `jigspec check`, `jigspec from-openapi`, and `run_llm_benchmark.py --dry-run`."""
    import json
    import subprocess
    import sys

    from jigspec.codegen import check_spec
    from jigspec.openapi_importer import import_openapi

    # 1. All 4 built-in examples pass `check_spec` cleanly
    for rel in (
        "examples/fullstack-app/specs/orders.spec.yaml",
        "examples/python-ssr/specs/tasks.spec.yaml",
        "examples/python-domain/specs/shipping.spec.yaml",
        "examples/python-sdk/specs/shipments.spec.yaml",
    ):
        sp = REPO_ROOT / rel
        spec, _ = load_spec(sp)
        rep = check_spec(spec, sp)
        assert rep.ok, rep.to_compact_json()

    # 2. Drift detection catches manual edits, missing files, and stale handler hashes
    proj = tmp_path / "drift_app"
    (proj / "specs").mkdir(parents=True)
    (proj / "backend" / "handlers").mkdir(parents=True)
    sp = proj / "specs" / "widgets.spec.yaml"
    sp.write_text(
        """module: widgets
version: 1
target: python-domain

entities:
  - name: Widget
    persisted: false
    fields:
      - name: name
        type: str

routes:
  - name: echo_widget
    method: CALL
    input:
      - name: name
        type: str
    output: Widget
""",
        encoding="utf-8",
    )
    spec, sha = load_spec(sp)
    cg = generate_code(spec, sp)
    cg.handler_path.write_text(
        f"# jigspec-spec-sha256: {sha}\n"
        "from __future__ import annotations\n"
        "from generated.widgets.contract import EchoWidgetEffects\n"
        "from generated.widgets.schema import EchoWidgetInput, WidgetSchema\n"
        "def handle_echo_widget(\n"
        "    payload: EchoWidgetInput, effects: EchoWidgetEffects\n"
        ") -> WidgetSchema:\n"
        "    _ = effects\n"
        "    return WidgetSchema(name=payload.name)\n",
        encoding="utf-8",
    )
    assert check_spec(spec, sp).ok

    # Tamper with generated/schema.py and handler hash, delete service.py
    schema_file = cg.generated_dir / "schema.py"
    schema_file.write_text(schema_file.read_text(encoding="utf-8") + "\n# manual edit\n")
    (cg.generated_dir / "service.py").unlink()
    cg.handler_path.write_text("# jigspec-spec-sha256: deadbeef\n", encoding="utf-8")

    drift = check_spec(spec, sp)
    assert not drift.ok
    kinds = {issue.kind for issue in drift.issues}
    assert {"drifted", "missing", "stale_handler"} <= kinds

    # 3. OpenAPI 3.1 importer -> valid ModuleSpec -> deterministic codegen
    oa_file = tmp_path / "petstore.openapi.yaml"
    oa_file.write_text(
        """openapi: 3.1.0
info:
  title: Sample API
  version: 1.0.0
paths:
  /pets:
    get:
      operationId: listPets
      parameters:
        - name: limit
          in: query
          required: false
          schema:
            type: integer
            minimum: 1
      responses:
        '200':
          description: ok
          content:
            application/json:
              schema:
                type: array
                items:
                  $ref: '#/components/schemas/Pet'
    post:
      operationId: createPet
      security:
        - BearerAuth: []
      requestBody:
        required: true
        content:
          application/json:
            schema:
              type: object
              required: [petName]
              properties:
                petName:
                  type: string
                  minLength: 1
                nickname:
                  anyOf:
                    - type: string
                    - type: 'null'
      responses:
        '201':
          description: created
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/Pet'
  /pets/{petId}:
    delete:
      operationId: deletePet
      security:
        - BearerAuth: []
      parameters:
        - name: petId
          in: path
          required: true
          schema:
            type: string
            format: uuid
      responses:
        '204':
          description: deleted
components:
  schemas:
    OwnerInfo:
      type: object
      required: [displayName]
      properties:
        displayName:
          type: string
    Pet:
      type: object
      required: [id, petName, owner]
      properties:
        id:
          type: string
          format: uuid
        petName:
          type: string
        owner:
          $ref: '#/components/schemas/OwnerInfo'
""",
        encoding="utf-8",
    )
    imported_spec, imported_yaml = import_openapi(
        oa_file,
        module="pets",
        target="python-sdk",
        async_mode=True,
    )
    assert imported_spec.module == "pets"
    assert imported_spec.async_mode is True
    assert {e.name for e in imported_spec.entities} == {"Pet", "OwnerInfo"}
    assert len(imported_spec.routes) == 3
    del_route = next(r for r in imported_spec.routes if r.name == "delete_pet")
    assert del_route.output is None
    assert del_route.status_code == 204
    assert del_route.auth == "authenticated"

    oa_proj = tmp_path / "oa_proj"
    oa_spec_path = oa_proj / "specs" / "pets.spec.yaml"
    oa_spec_path.parent.mkdir(parents=True)
    oa_spec_path.write_text(imported_yaml, encoding="utf-8")
    reloaded, _ = load_spec(oa_spec_path)
    oa_cg = generate_code(reloaded, oa_spec_path)
    assert oa_cg.sdk_file is not None and oa_cg.sdk_file.is_file()

    # 4. Live LLM benchmark harness --dry-run executes cleanly
    bench_proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "benchmarks" / "run_llm_benchmark.py"), "--dry-run"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert bench_proc.returncode == 0, bench_proc.stdout + bench_proc.stderr
    bench_data = json.loads(bench_proc.stdout)
    assert bench_data["module"] == "coupons"
    assert bench_data["deterministic_generated_lines"] > 400
    assert bench_data["runtime_scaffold_lines"] > 100


def test_v06_mcp_server_stdio_end_to_end(tmp_path: Path) -> None:
    """Verify `jigspec mcp` JSON-RPC 2.0 stdio server end-to-end across all core tools."""
    import json
    import subprocess
    import sys

    proj = tmp_path / "mcp_app"
    (proj / "specs").mkdir(parents=True)
    sp = proj / "specs" / "notes.spec.yaml"
    sp.write_text(
        """module: notes
version: 1
target: python-domain

entities:
  - name: Note
    persisted: false
    fields:
      - name: text
        type: str

routes:
  - name: echo_note
    method: CALL
    input:
      - name: text
        type: str
    output: Note
""",
        encoding="utf-8",
    )

    requests = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2025-03-26", "clientInfo": {"name": "pytest"}},
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "ping"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "jigspec_build", "arguments": {"spec_path": str(sp)}},
        },
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {
                "name": "jigspec_verify",
                "arguments": {
                    "spec_path": str(REPO_ROOT / "examples/python-domain/specs/shipping.spec.yaml")
                },
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {
                "name": "jigspec_check",
                "arguments": {"target_path": str(REPO_ROOT / "examples")},
            },
        },
    ]

    jigspec_bin = str(Path(sys.executable).parent / "jigspec")
    proc = subprocess.run(
        [jigspec_bin, "mcp"],
        input="\n".join(json.dumps(r) for r in requests) + "\n",
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    responses = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    by_id = {r["id"]: r for r in responses}

    assert by_id[1]["result"]["serverInfo"]["name"] == "jigspec"
    assert by_id[2]["result"] == {}
    tool_names = {t["name"] for t in by_id[3]["result"]["tools"]}
    assert {
        "jigspec_build",
        "jigspec_verify",
        "jigspec_check",
        "jigspec_scaffold_runtime",
        "jigspec_from_openapi",
        "jigspec_eject",
    } <= tool_names

    assert by_id[4]["result"]["isError"] is False
    build_payload = json.loads(by_id[4]["result"]["content"][0]["text"])
    assert build_payload["ok"] is True
    assert build_payload["created_stub"] is True
    assert (proj / "backend" / "handlers" / "notes.py").is_file()

    assert by_id[5]["result"]["isError"] is False
    verify_payload = json.loads(by_id[5]["result"]["content"][0]["text"])
    assert verify_payload["ok"] is True
    assert verify_payload["stage"] == "passed"

    from typing import cast

    assert by_id[6]["result"]["isError"] is False
    check_payload: object = json.loads(by_id[6]["result"]["content"][0]["text"])
    assert isinstance(check_payload, list)
    for item_obj in cast(list[dict[str, object]], check_payload):
        assert item_obj["ok"] is True


def test_v06_guard_hook_and_install_agent(tmp_path: Path) -> None:
    """Verify Antigravity + Claude PreToolUse guard hook and non-destructive `install-agent`."""
    import json
    import subprocess
    import sys

    from jigspec.agent_install import evaluate_guard_hook, install_agent_integration

    # 1. Antigravity PreToolUse guard denies generated/ and allows handlers/ & specs/
    deny_ag = evaluate_guard_hook(
        json.dumps(
            {
                "toolCall": {
                    "name": "edit_file",
                    "args": {"Path": "/repo/backend/generated/orders/route.py"},
                }
            }
        ),
        fmt="antigravity",
    )
    assert deny_ag["decision"] == "deny"

    deny_ts = evaluate_guard_hook(
        json.dumps(
            {
                "toolCall": {
                    "name": "write_file",
                    "args": {"Path": "/repo/frontend/src/generated/api/orders.ts"},
                }
            }
        ),
        fmt="antigravity",
    )
    assert deny_ts["decision"] == "deny"

    allow_ag = evaluate_guard_hook(
        json.dumps(
            {
                "toolCall": {
                    "name": "edit_file",
                    "args": {"Path": "/repo/backend/handlers/orders.py"},
                }
            }
        ),
        fmt="antigravity",
    )
    assert allow_ag["decision"] == "allow"

    # 2. Claude Code PreToolUse guard denies generated/ and allows handlers/
    deny_cl = evaluate_guard_hook(
        json.dumps({"tool_input": {"file_path": "/repo/sdk/generated/shipments_client.py"}}),
        fmt="claude",
    )
    assert deny_cl["hookSpecificOutput"]["permissionDecision"] == "deny"  # type: ignore[index]

    allow_cl = evaluate_guard_hook(
        json.dumps({"tool_input": {"file_path": "/repo/specs/orders.spec.yaml"}}),
        fmt="claude",
    )
    assert allow_cl == {}

    # 3. Real CLI `jigspec guard-hook --format antigravity` over stdin/stdout
    jigspec_bin = str(Path(sys.executable).parent / "jigspec")
    hook_proc = subprocess.run(
        [jigspec_bin, "guard-hook", "--format", "antigravity"],
        input=json.dumps({"toolCall": {"args": {"Path": "backend/generated/x/schema.py"}}}),
        capture_output=True,
        text=True,
        check=False,
    )
    assert hook_proc.returncode == 0
    assert json.loads(hook_proc.stdout)["decision"] == "deny"

    # 4. Non-destructive `install-agent --agent all --with-mcp` preserves existing configs
    proj = tmp_path / "agent_proj"
    (proj / ".agents").mkdir(parents=True)
    (proj / ".claude").mkdir(parents=True)
    (proj / ".agents" / "hooks.json").write_text(
        json.dumps({"existing-hook": {"PreToolUse": []}}),
        encoding="utf-8",
    )
    (proj / ".mcp.json").write_text(
        json.dumps({"mcpServers": {"other": {"command": "other-mcp"}}}),
        encoding="utf-8",
    )

    res = install_agent_integration(proj, agent="all", with_mcp=True)
    assert res.written
    assert (proj / ".agents" / "skills" / "jigspec" / "SKILL.md").is_file()
    assert (proj / ".claude" / "skills" / "jigspec" / "SKILL.md").is_file()
    assert (proj / "AGENTS.md").is_file()
    assert (proj / "CLAUDE.md").is_file()

    hooks_data = json.loads((proj / ".agents" / "hooks.json").read_text(encoding="utf-8"))
    assert "existing-hook" in hooks_data
    assert "jigspec-generated-guard" in hooks_data

    claude_settings = json.loads((proj / ".claude" / "settings.json").read_text(encoding="utf-8"))
    assert claude_settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"] == (
        "jigspec guard-hook --format claude"
    )

    mcp_data = json.loads((proj / ".mcp.json").read_text(encoding="utf-8"))
    assert "other" in mcp_data["mcpServers"]
    assert mcp_data["mcpServers"]["jigspec"] == {"command": "jigspec", "args": ["mcp"]}


def test_v061_llm_runner_config_think_stripping_and_stub_prompt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify v0.6.1 local/thinking-model improvements in llm_runner.py."""
    from jigspec.codegen import render_handler_stub
    from jigspec.llm_runner import LLMConfig, build_surgical_prompt, extract_python_code

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("JIGSPEC_LLM_BASE_URL", "http://127.0.0.1:11434/v1")
    monkeypatch.setenv("JIGSPEC_LLM_MODEL", "qwen2.5-coder:7b")
    monkeypatch.setenv("JIGSPEC_LLM_TEMPERATURE", "0.2")
    monkeypatch.setenv("JIGSPEC_LLM_MAX_TOKENS", "4096")
    monkeypatch.setenv("JIGSPEC_LLM_REASONING_EFFORT", "NONE")

    cfg = LLMConfig.from_env()
    assert cfg is not None
    assert cfg.api_key == "ollama"
    assert cfg.model == "qwen2.5-coder:7b"
    assert cfg.temperature == 0.2
    assert cfg.max_tokens == 4096
    assert cfg.reasoning_effort == "none"

    extracted = extract_python_code(
        "<think>Let me analyze the contract carefully.</think>\n"
        "```python\ndef handle_x() -> int:\n    return 1\n```\n"
    )
    assert extracted == "def handle_x() -> int:\n    return 1\n"
    assert "<think>" not in extracted

    spec_path = REPO_ROOT / "examples" / "python-domain" / "specs" / "shipping.spec.yaml"
    spec, sha = load_spec(spec_path)
    stub = render_handler_stub(spec, sha)
    sys_p, user_p = build_surgical_prompt(
        spec=spec,
        schema_code="class CalculateShippingInput: ...",
        contract_code="class CalculateShippingEffects: pass",
        handler_stub=stub,
        current_handler=None,
    )
    assert "NEVER redefine any class" in sys_p
    assert "## Required Handler Signatures" in user_p
    assert "def handle_calculate_shipping(" in user_p


def test_v070_templates_list_copy_prompt_test_and_mcp(tmp_path: Path) -> None:
    """Verify v0.7.0 Tech Lead template kit: list, copy, AI extraction prompt,
    closed-loop template testing (passed, jinja error, ruff error), and MCP tools.
    """
    import json

    from jigspec.mcp_server import handle_jsonrpc_message
    from jigspec.template_kit import (
        build_template_extraction_prompt,
        copy_builtin_templates,
        list_builtin_templates,
        test_templates_dir,
    )

    # 1. list_builtin_templates
    all_tpls = list_builtin_templates()
    assert len(all_tpls) >= 15
    domain_tpls = list_builtin_templates(target="python-domain")
    assert any(t.name == "domain/service.py.j2" for t in domain_tpls)
    assert all(t.name != "frontend/api_client.ts.j2" for t in domain_tpls)

    # 2. copy_builtin_templates (basename resolution, skip existing, force overwrite)
    out_dir = tmp_path / "custom_tpls"
    res1 = copy_builtin_templates("service.py.j2", out_dir)
    assert res1.copied == ["domain/service.py.j2"]
    assert res1.skipped == []
    assert (out_dir / "domain" / "service.py.j2").is_file()

    res2 = copy_builtin_templates("domain/service.py.j2", out_dir)
    assert res2.copied == []
    assert res2.skipped == ["domain/service.py.j2"]

    res3 = copy_builtin_templates("domain/service.py.j2", out_dir, force=True)
    assert res3.copied == ["domain/service.py.j2"]

    # 3. build_template_extraction_prompt with a real validated reference file
    ref_file = tmp_path / "golden_router.py"
    ref_file.write_text(
        '"""Golden router."""\n\nfrom fastapi import APIRouter\nrouter = APIRouter()\n',
        encoding="utf-8",
    )
    prompt = build_template_extraction_prompt(
        "backend/route_fastapi.py.j2",
        reference_files=[ref_file],
        notes="Attach X-Request-ID header.",
        templates_dir_hint="./company-templates",
    )
    assert "# AI Template-Extraction Brief: `backend/route_fastapi.py.j2`" in prompt
    assert "## Available Jinja2 Context Variables & Helpers" in prompt
    assert "from fastapi import APIRouter" in prompt
    assert "Attach X-Request-ID header." in prompt
    assert "jigspec templates test ./company-templates --target" in prompt

    # 4. test_templates_dir PASS on valid override (both python-domain and python-sdk CRUD)
    ok_res = test_templates_dir(out_dir, target="python-domain")
    assert ok_res.ok, ok_res.to_compact_json()
    assert ok_res.stage == "passed"
    assert ok_res.overrides_found == ["domain/service.py.j2"]

    sdk_res = test_templates_dir(out_dir, target="python-sdk")
    assert sdk_res.ok, sdk_res.to_compact_json()
    assert sdk_res.stage == "passed"

    # 5. test_templates_dir fails fast at `ruff` on unused import
    service_tpl = out_dir / "domain" / "service.py.j2"
    orig_src = service_tpl.read_text(encoding="utf-8")
    service_tpl.write_text(
        orig_src.replace(
            "from __future__ import annotations\n",
            "from __future__ import annotations\n\nimport os\n",
            1,
        ),
        encoding="utf-8",
    )
    ruff_fail = test_templates_dir(out_dir, target="python-domain")
    assert not ruff_fail.ok
    assert ruff_fail.stage == "ruff"
    assert any("F401" in e.message for e in ruff_fail.errors)

    # 6. test_templates_dir fails fast at `jinja` on broken template syntax
    service_tpl.write_text("{% if broken %}\n", encoding="utf-8")
    jinja_fail = test_templates_dir(out_dir, target="python-domain")
    assert not jinja_fail.ok
    assert jinja_fail.stage == "jinja"

    # Restore valid template and verify MCP tools (`jigspec_templates_prompt` & `_test`)
    service_tpl.write_text(orig_src, encoding="utf-8")
    list_resp = handle_jsonrpc_message({"jsonrpc": "2.0", "id": 10, "method": "tools/list"})
    assert list_resp is not None
    tool_names = {t["name"] for t in list_resp["result"]["tools"]}  # type: ignore[index]
    assert "jigspec_templates_prompt" in tool_names
    assert "jigspec_templates_test" in tool_names

    mcp_prompt = handle_jsonrpc_message(
        {
            "jsonrpc": "2.0",
            "id": 11,
            "method": "tools/call",
            "params": {
                "name": "jigspec_templates_prompt",
                "arguments": {
                    "template_name": "domain/service.py.j2",
                    "reference_files": [str(ref_file)],
                },
            },
        }
    )
    assert mcp_prompt is not None
    assert not mcp_prompt["result"]["isError"]  # type: ignore[index]
    assert "golden_router.py" in mcp_prompt["result"]["content"][0]["text"]  # type: ignore[index]

    mcp_test = handle_jsonrpc_message(
        {
            "jsonrpc": "2.0",
            "id": 12,
            "method": "tools/call",
            "params": {
                "name": "jigspec_templates_test",
                "arguments": {
                    "templates_dir": str(out_dir),
                    "target": "python-domain",
                },
            },
        }
    )
    assert mcp_test is not None
    assert not mcp_test["result"]["isError"]  # type: ignore[index]
    payload = json.loads(mcp_test["result"]["content"][0]["text"])  # type: ignore[index]
    assert payload["ok"] is True
    assert payload["stage"] == "passed"







