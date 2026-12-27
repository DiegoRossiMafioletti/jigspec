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
