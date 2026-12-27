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



