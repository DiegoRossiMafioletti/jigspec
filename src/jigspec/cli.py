"""Typer CLI entrypoint for jigspec (`build`, `verify`, `eject`)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Annotated

import typer
from pydantic import ValidationError
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from jigspec.agent_install import (
    AgentTarget,
    HookFormat,
    evaluate_guard_hook,
    install_agent_integration,
)
from jigspec.codegen import (
    DriftReport,
    check_spec,
    eject_module,
    generate_code,
    init_project,
    render_handler_stub,
    scaffold_runtime,
)
from jigspec.llm_runner import LLMConfig, generate_handler_with_llm
from jigspec.mcp_server import serve_stdio
from jigspec.openapi_importer import import_openapi
from jigspec.spec_schema import TargetName, load_spec, resolve_project_root
from jigspec.template_kit import (
    build_template_extraction_prompt,
    copy_builtin_templates,
    list_builtin_templates,
    test_templates_dir,
)
from jigspec.verifier import verify_module

app = typer.Typer(
    name="jigspec",
    help="Contract-driven meta-framework separating deterministic codegen from an LLM sandbox.",
    no_args_is_help=True,
)
templates_app = typer.Typer(
    name="templates",
    help="List, export, AI-extract, and closed-loop test custom `.j2` templates.",
    no_args_is_help=True,
)
app.add_typer(templates_app, name="templates")
console = Console()


@app.command("init")
def init_cmd(
    project_dir: Annotated[
        Path,
        typer.Argument(help="Target directory to initialize."),
    ] = Path("."),
    target: Annotated[
        TargetName,
        typer.Option(
            "--target",
            help="Default target pack for the starter spec.",
        ),
    ] = "python-domain",
) -> None:
    """Bootstrap specs/, AGENTS.md, and strict pyrightconfig.json in a project."""
    created = init_project(project_dir, target=target)
    if not created:
        console.print("[yellow]Project already initialized (no files overwritten).[/yellow]")
        return
    console.print(f"[bold green]Initialized jigspec project[/bold green] ({target}):")
    for path in created:
        console.print(f"  + {path}")


@app.command("build")
def build_cmd(
    spec_path: Annotated[
        Path,
        typer.Argument(help="Path to the `.spec.yaml` contract file."),
    ],
    max_retries: Annotated[
        int,
        typer.Option(
            "--max-retries",
            min=0,
            max=10,
            help="Maximum LLM repair iterations when verification fails.",
        ),
    ] = 3,
    dry_run: Annotated[
        bool,
        typer.Option(
            "--dry-run",
            help="Validate spec and preview files without writing or running verification.",
        ),
    ] = False,
    no_llm: Annotated[
        bool,
        typer.Option(
            "--no-llm",
            help="Skip LLM generation; create a typed stub in handlers/ if missing.",
        ),
    ] = False,
    templates_dir: Annotated[
        Path | None,
        typer.Option(
            "--templates-dir",
            help="Optional directory with custom `.j2` template overrides.",
        ),
    ] = None,
) -> None:
    """Validate spec, generate deterministic code, synthesize/verify handler in a closed loop."""
    try:
        spec, spec_sha256 = load_spec(spec_path)
    except (FileNotFoundError, ValueError, ValidationError) as exc:
        console.print(f"[bold red]Spec error:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc

    try:
        cg = generate_code(spec, spec_path, dry_run=dry_run, templates_dir=templates_dir)
    except (FileNotFoundError, RuntimeError, ValueError) as exc:
        console.print(f"[bold red]Codegen error:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc

    needs_handler_work = (not cg.handler_exists) or cg.spec_changed
    llm_config = None if no_llm else LLMConfig.from_env()

    if dry_run:
        table = Table(title=f"jigspec build --dry-run ({spec.module})")
        table.add_column("Target")
        table.add_column("Status")
        for path in cg.written_files:
            table.add_row(str(path.relative_to(cg.project_root)), "would generate")
        action = (
            "would call LLM"
            if (needs_handler_work and llm_config is not None)
            else ("would create stub (--no-llm)" if not cg.handler_exists else "up to date")
        )
        table.add_row(str(cg.handler_path.relative_to(cg.project_root)), action)
        console.print(table)
        console.print(f"[dim]spec-sha256: {spec_sha256}[/dim]")
        return

    console.print(
        f"[bold green]Generated[/bold green] {len(cg.written_files)} deterministic files for "
        f"[cyan]{spec.module}[/cyan] ([magenta]{spec.target}[/magenta], "
        f"[dim]sha256: {spec_sha256[:12]}[/dim])"
    )

    # Handler synthesis stage (only when missing or spec hash changed)
    if needs_handler_work:
        if no_llm:
            if not cg.handler_exists:
                cg.handler_path.parent.mkdir(parents=True, exist_ok=True)
                cg.handler_path.write_text(
                    render_handler_stub(spec, spec_sha256), encoding="utf-8"
                )
                console.print(
                    f"[yellow]Created handler stub (--no-llm):[/yellow] "
                    f"{cg.handler_path.relative_to(cg.project_root)}"
                )
            else:
                console.print(
                    "[yellow]Spec changed; skipping LLM regeneration (--no-llm).[/yellow]"
                )
        elif llm_config is not None:
            console.print(
                f"[cyan]Invoking LLM[/cyan] ({llm_config.model}) for "
                f"{cg.handler_path.relative_to(cg.project_root)}..."
            )
            generate_handler_with_llm(
                config=llm_config,
                spec=spec,
                spec_sha256=spec_sha256,
                generated_dir=cg.generated_dir,
                handler_path=cg.handler_path,
            )
        else:
            if not cg.handler_exists:
                cg.handler_path.parent.mkdir(parents=True, exist_ok=True)
                cg.handler_path.write_text(
                    render_handler_stub(spec, spec_sha256), encoding="utf-8"
                )
                console.print(
                    "[yellow]No OPENAI_API_KEY or JIGSPEC_LLM_BASE_URL set; "
                    "created stub handler (use --no-llm to silence this notice).[/yellow]"
                )
            else:
                console.print(
                    "[yellow]No LLM configured; verifying existing handler as-is.[/yellow]"
                )

    # Closed verification loop (Pyright strict -> Hypothesis pytest)
    attempt = 0
    while True:
        result = verify_module(
            module=spec.module,
            backend_root=cg.backend_root,
            project_root=cg.project_root,
        )
        if result.ok:
            console.print(
                Panel.fit(
                    f"[bold green]PASS[/bold green] — Pyright (strict) + Hypothesis passed for "
                    f"[cyan]{spec.module}[/cyan]",
                    border_style="green",
                )
            )
            return

        console.print(
            f"[bold red]Verification failed[/bold red] at stage [yellow]{result.stage}[/yellow] "
            f"(attempt {attempt + 1}/{max_retries + 1}):"
        )
        console.print(result.to_compact_json())

        if llm_config is None or attempt >= max_retries:
            raise typer.Exit(code=1)

        attempt += 1
        console.print(
            f"[cyan]Retrying handler fix with LLM[/cyan] (retry {attempt}/{max_retries})..."
        )
        generate_handler_with_llm(
            config=llm_config,
            spec=spec,
            spec_sha256=spec_sha256,
            generated_dir=cg.generated_dir,
            handler_path=cg.handler_path,
            last_verification=result,
        )


@app.command("verify")
def verify_cmd(
    spec_path: Annotated[
        Path,
        typer.Argument(help="Path to the `.spec.yaml` contract file."),
    ],
    json_output: Annotated[
        bool,
        typer.Option(
            "--json",
            help="Always print compact JSON output (even on success).",
        ),
    ] = False,
) -> None:
    """Run Pyright (strict) + Hypothesis property tests for the module."""
    try:
        spec, _ = load_spec(spec_path)
    except (FileNotFoundError, ValueError, ValidationError) as exc:
        console.print(f"[bold red]Spec error:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc

    project_root = resolve_project_root(spec_path)
    backend_root = (project_root / spec.paths.backend).resolve()
    result = verify_module(
        module=spec.module,
        backend_root=backend_root,
        project_root=project_root,
    )

    if json_output or not result.ok:
        # Print clean raw JSON so downstream agents/scripts can parse stdout directly.
        typer.echo(result.to_compact_json())
    else:
        console.print(
            f"[bold green]PASS[/bold green] — Pyright (strict) + Hypothesis passed for "
            f"[cyan]{spec.module}[/cyan]"
        )

    if not result.ok:
        raise typer.Exit(code=1)


@app.command("eject")
def eject_cmd(
    module_name: Annotated[
        str,
        typer.Argument(help="Module name to eject out of `generated/`."),
    ],
    project_dir: Annotated[
        Path,
        typer.Option(
            "--project-dir",
            help="Project root containing `backend/` and `frontend/`.",
        ),
    ] = Path("."),
) -> None:
    """Move a module out of `generated/`, remove AUTO-GENERATED headers, and detach from CLI."""
    try:
        result = eject_module(module_name, project_dir)
    except (FileNotFoundError, FileExistsError, ValueError) as exc:
        console.print(f"[bold red]Eject error:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc

    console.print(
        f"[bold green]Ejected module[/bold green] [cyan]{result.module}[/cyan] "
        f"-> {result.backend_dest}"
    )
    if result.frontend_dest is not None:
        console.print(f"[bold green]Frontend client moved[/bold green] -> {result.frontend_dest}")
    if result.sdk_dest is not None:
        console.print(f"[bold green]Python SDK client moved[/bold green] -> {result.sdk_dest}")
    console.print(f"Updated {len(result.updated_files)} files and unlinked module from jigspec.")


@app.command("scaffold-runtime")
def scaffold_runtime_cmd(
    spec_path: Annotated[
        Path,
        typer.Argument(help="Path to the `.spec.yaml` contract file."),
    ],
    force: Annotated[
        bool,
        typer.Option(
            "--force",
            help="Overwrite existing files in `runtime/` and `main.py`.",
        ),
    ] = False,
    templates_dir: Annotated[
        Path | None,
        typer.Option(
            "--templates-dir",
            help="Optional directory with custom `.j2` template overrides.",
        ),
    ] = None,
) -> None:
    """Scaffold editable concrete runtime adapters (`runtime/` + `main.py`) for a module."""
    try:
        spec, _ = load_spec(spec_path)
        result = scaffold_runtime(spec, spec_path, force=force, templates_dir=templates_dir)
    except (FileNotFoundError, ValueError, ValidationError) as exc:
        console.print(f"[bold red]Scaffold error:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc

    if result.written:
        console.print(
            f"[bold green]Scaffolded runtime[/bold green] for [cyan]{spec.module}[/cyan]:"
        )
        for path in result.written:
            console.print(f"  + {path.relative_to(result.project_root)}")
    if result.skipped:
        console.print("[yellow]Skipped existing files (use --force to overwrite):[/yellow]")
        for path in result.skipped:
            console.print(f"  = {path.relative_to(result.project_root)}")


@app.command("check")
def check_cmd(
    target_path: Annotated[
        Path,
        typer.Argument(help="Path to a `.spec.yaml` file or directory to check for drift."),
    ],
    json_output: Annotated[
        bool,
        typer.Option(
            "--json",
            help="Emit compact JSON drift report for CI.",
        ),
    ] = False,
    templates_dir: Annotated[
        Path | None,
        typer.Option(
            "--templates-dir",
            help="Optional directory with custom `.j2` template overrides.",
        ),
    ] = None,
) -> None:
    """Verify generated files and handler hashes match `.spec.yaml` (CI drift guard)."""
    if target_path.is_dir():
        spec_files = sorted(target_path.rglob("*.spec.yaml"))
    elif target_path.is_file():
        spec_files = [target_path]
    else:
        console.print(f"[bold red]Path not found:[/bold red] {target_path}")
        raise typer.Exit(code=1)

    if not spec_files:
        console.print(f"[yellow]No `.spec.yaml` files found under {target_path}.[/yellow]")
        raise typer.Exit(code=1)

    all_ok = True
    reports: list[DriftReport] = []
    for sp in spec_files:
        try:
            spec, _ = load_spec(sp)
            report = check_spec(spec, sp, templates_dir=templates_dir)
        except (FileNotFoundError, ValueError, ValidationError) as exc:
            console.print(f"[bold red]Spec error ({sp}):[/bold red] {exc}")
            raise typer.Exit(code=1) from exc
        reports.append(report)
        if not report.ok:
            all_ok = False

    if json_output:
        if len(reports) == 1:
            typer.echo(reports[0].to_compact_json())
        else:
            typer.echo("[" + ",".join(r.to_compact_json() for r in reports) + "]")
    else:
        for report in reports:
            if report.ok:
                console.print(
                    f"[bold green]OK[/bold green] — [cyan]{report.module}[/cyan] "
                    f"is in sync ([dim]{report.spec_sha256[:12]}[/dim])"
                )
            else:
                table = Table(title=f"Drift detected in {report.module}")
                table.add_column("Kind")
                table.add_column("File")
                table.add_column("Detail")
                for issue in report.issues:
                    table.add_row(issue.kind, issue.file, issue.message)
                console.print(table)

    if not all_ok:
        raise typer.Exit(code=1)


@app.command("from-openapi")
def from_openapi_cmd(
    openapi_path: Annotated[
        Path,
        typer.Argument(help="Path to an OpenAPI 3.x `.json` or `.yaml` file."),
    ],
    module: Annotated[
        str,
        typer.Option("--module", "-m", help="Target snake_case module name."),
    ],
    out: Annotated[
        Path,
        typer.Option("--out", "-o", help="Output path for the generated `.spec.yaml`."),
    ],
    target: Annotated[
        TargetName,
        typer.Option("--target", help="Target pack (`fullstack-react`, `python-sdk`, etc.)."),
    ] = "fullstack-react",
    async_mode: Annotated[
        bool,
        typer.Option("--async", help="Enable `async: true` in the generated spec."),
    ] = False,
    tag: Annotated[
        str | None,
        typer.Option("--tag", help="Optional OpenAPI tag to filter routes by."),
    ] = None,
) -> None:
    """Import an OpenAPI 3.x document into a validated `.spec.yaml` draft."""
    try:
        spec, yaml_text = import_openapi(
            openapi_path,
            module=module,
            target=target,
            async_mode=async_mode,
            tag_filter=tag,
        )
    except (FileNotFoundError, ValueError, ValidationError) as exc:
        console.print(f"[bold red]OpenAPI import error:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(yaml_text, encoding="utf-8")
    console.print(
        f"[bold green]Imported OpenAPI[/bold green] -> [cyan]{out}[/cyan] "
        f"({len(spec.entities)} entities, {len(spec.routes)} routes)"
    )


@app.command("mcp")
def mcp_cmd() -> None:
    """Start the zero-dependency MCP JSON-RPC 2.0 server over stdio."""
    serve_stdio()


@app.command("guard-hook")
def guard_hook_cmd(
    fmt: Annotated[
        HookFormat,
        typer.Option(
            "--format",
            help="Agent hook JSON contract (`antigravity` or `claude`).",
        ),
    ] = "antigravity",
) -> None:
    """PreToolUse hook command blocking AI agent edits inside `generated/`."""
    payload = sys.stdin.read()
    decision = evaluate_guard_hook(payload, fmt=fmt)
    typer.echo(json.dumps(decision))


@app.command("install-agent")
def install_agent_cmd(
    project_dir: Annotated[
        Path,
        typer.Option(
            "--project-dir",
            help="Project root where agent skills, hooks, and MCP configs will be installed.",
        ),
    ] = Path("."),
    agent: Annotated[
        AgentTarget,
        typer.Option(
            "--agent",
            help="Target AI coding agent (`antigravity`, `claude`, or `all`).",
        ),
    ] = "all",
    with_mcp: Annotated[
        bool,
        typer.Option(
            "--with-mcp/--no-mcp",
            help="Also write/merge MCP server configuration (`jigspec mcp`).",
        ),
    ] = True,
    force: Annotated[
        bool,
        typer.Option(
            "--force",
            help="Overwrite existing SKILL.md / AGENTS.md / CLAUDE.md files.",
        ),
    ] = False,
) -> None:
    """Install jigspec Skill, `generated/` PreToolUse guard hook, and MCP config."""
    result = install_agent_integration(
        project_dir,
        agent=agent,
        with_mcp=with_mcp,
        force=force,
    )
    console.print(
        f"[bold green]Installed jigspec agent integration[/bold green] "
        f"([cyan]{agent}[/cyan]) in {result.project_root}:"
    )
    for path in result.written:
        console.print(f"  + {path.relative_to(result.project_root)}")
    if result.skipped:
        console.print("[yellow]Skipped existing files (use --force to overwrite):[/yellow]")
        for path in result.skipped:
            console.print(f"  = {path.relative_to(result.project_root)}")
    if with_mcp and agent in ("antigravity", "all"):
        console.print(
            "[dim]Tip (Antigravity global MCP): copy the `mcpServers.jigspec` entry from "
            ".agents/mcp_config.json into ~/.gemini/config/mcp_config.json to enable `jigspec` "
            "tools globally.[/dim]"
        )


@templates_app.command("list")
def templates_list_cmd(
    target: Annotated[
        str | None,
        typer.Option(
            "--target",
            help="Filter by target or group (`fullstack-react`, `python-sdk`, `runtime`, etc.).",
        ),
    ] = None,
) -> None:
    """List built-in `.j2` templates with target membership and line counts."""
    items = list_builtin_templates(target=target)
    table = Table(title="Built-in jigspec Templates")
    table.add_column("Template", style="cyan")
    table.add_column("Targets", style="magenta")
    table.add_column("LOC", justify="right")
    table.add_column("Purpose")
    for item in items:
        table.add_row(item.name, ", ".join(item.targets), str(item.lines), item.description)
    console.print(table)


@templates_app.command("copy")
def templates_copy_cmd(
    selector: Annotated[
        str,
        typer.Argument(
            help="Template path/basename (e.g. `backend/route_fastapi.py.j2`), target pack "
            "(`python-sdk`), group (`runtime`), or `all`.",
        ),
    ],
    out: Annotated[
        Path,
        typer.Option(
            "--out",
            help="Destination directory to pass later to `--templates-dir`.",
        ),
    ] = Path("templates"),
    force: Annotated[
        bool,
        typer.Option(
            "--force",
            help="Overwrite existing template files in `--out`.",
        ),
    ] = False,
) -> None:
    """Export built-in `.j2` templates so Tech Leads can override only what they need."""
    try:
        res = copy_builtin_templates(selector, out, force=force)
    except (FileNotFoundError, ValueError) as exc:
        console.print(f"[bold red]Template copy error:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc

    console.print(
        f"[bold green]Exported templates[/bold green] into [cyan]{res.out_dir}[/cyan]:"
    )
    for rel in res.copied:
        console.print(f"  + {rel}")
    if res.skipped:
        console.print("[yellow]Skipped existing files (use --force to overwrite):[/yellow]")
        for rel in res.skipped:
            console.print(f"  = {rel}")


@templates_app.command("prompt")
def templates_prompt_cmd(
    template_name: Annotated[
        str,
        typer.Argument(
            help="Built-in template to adapt (e.g. `backend/route_fastapi.py.j2` or "
            "`api_client.ts.j2`).",
        ),
    ],
    reference: Annotated[
        list[Path] | None,
        typer.Option(
            "--reference",
            "-r",
            help="Validated production source file(s) to extract conventions from.",
        ),
    ] = None,
    notes: Annotated[
        str | None,
        typer.Option(
            "--notes",
            help="Extra team conventions or requirements to include in the prompt.",
        ),
    ] = None,
    templates_dir: Annotated[
        str,
        typer.Option(
            "--templates-dir",
            help="Target override directory path referenced in the generated prompt.",
        ),
    ] = "./templates",
    out: Annotated[
        Path | None,
        typer.Option(
            "--out",
            help="Optional file path to save the prompt instead of printing to stdout.",
        ),
    ] = None,
) -> None:
    """Generate a ready-to-use AI prompt to extract a `.j2` override from validated code."""
    try:
        prompt_text = build_template_extraction_prompt(
            template_name,
            reference_files=reference,
            notes=notes,
            templates_dir_hint=templates_dir,
        )
    except (FileNotFoundError, ValueError) as exc:
        console.print(f"[bold red]Template prompt error:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc

    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(prompt_text, encoding="utf-8")
        console.print(f"[bold green]Wrote AI template prompt[/bold green] -> [cyan]{out}[/cyan]")
    else:
        typer.echo(prompt_text, nl=False)


@templates_app.command("test")
def templates_test_cmd(
    templates_dir: Annotated[
        Path,
        typer.Argument(help="Directory containing custom `.j2` template overrides."),
    ],
    target: Annotated[
        TargetName,
        typer.Option(
            "--target",
            help="Reference target pack to validate overrides against.",
        ),
    ] = "python-sdk",
    json_output: Annotated[
        bool,
        typer.Option(
            "--json",
            help="Always print compact JSON output (for AI agents and CI).",
        ),
    ] = False,
) -> None:
    """Validate a custom `--templates-dir` via Jinja -> Ruff -> Pyright strict -> Hypothesis."""
    try:
        result = test_templates_dir(templates_dir, target=target)
    except FileNotFoundError as exc:
        console.print(f"[bold red]Template test error:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc

    if json_output:
        typer.echo(result.to_compact_json())
    elif result.ok:
        console.print(
            Panel.fit(
                f"[bold green]PASS[/bold green] — Templates in [cyan]{templates_dir}[/cyan] "
                "passed Jinja + Ruff + Pyright (strict) + Hypothesis "
                f"([magenta]{target}[/magenta])",
                border_style="green",
            )
        )
    else:
        console.print(
            f"[bold red]Template test FAILED[/bold red] at stage [yellow]{result.stage}[/yellow]:"
        )
        console.print(result.to_compact_json())

    if not result.ok:
        raise typer.Exit(code=1)
