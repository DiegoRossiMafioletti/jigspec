# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: 181ae35e49bee76bab129bdb34ecfe6aafe61fa5263f760c39462c3e6fad6e21
"""FastAPI SSR + HTMX HTML router for module `tasks` (100% Python, zero Node)."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated
from urllib.parse import parse_qs

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError

from generated.tasks.contract import TasksEffects
from generated.tasks.schema import CreateTaskInput
from handlers.tasks import (
    handle_create_task,
    handle_list_tasks,
)
from runtime.effects import get_tasks_effects

_TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
# Starlette Jinja2Templates enables HTML autoescaping by default for .html templates.
templates = Jinja2Templates(directory=str(_TEMPLATES_DIR))

web_router = APIRouter(tags=["tasks-ssr"])


@web_router.get("/", response_class=HTMLResponse)
def tasks_page(
    request: Request,
    effects: Annotated[TasksEffects, Depends(get_tasks_effects)],
) -> HTMLResponse:
    """Render the full SSR HTML page for `tasks`."""
    items = handle_list_tasks(effects)
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={"items": items, "error": None},
    )


@web_router.get("/web/tasks/list", response_class=HTMLResponse)
def tasks_list_partial(
    request: Request,
    effects: Annotated[TasksEffects, Depends(get_tasks_effects)],
) -> HTMLResponse:
    """Render only the items list partial (HTMX fragment)."""
    items = handle_list_tasks(effects)
    return templates.TemplateResponse(
        request=request,
        name="_list.html",
        context={"items": items, "error": None},
    )


@web_router.post("/web/tasks", response_model=None)
async def tasks_create_form(
    request: Request,
    effects: Annotated[TasksEffects, Depends(get_tasks_effects)],
) -> Response:
    """Handle HTML form / HTMX submission with Pydantic validation and tx lifecycle."""
    # TODO(security): Enforce CSRF synchronizer/double-submit token validation when cookie auth
    # is enabled on this SSR endpoint.
    raw_body = (await request.body()).decode("utf-8", errors="strict")
    parsed = {key: vals[0] for key, vals in parse_qs(raw_body, keep_blank_values=True).items()}
    is_htmx = request.headers.get("HX-Request") == "true"

    try:
        payload = CreateTaskInput.model_validate(parsed)
        handle_create_task(payload, effects)
        effects.commit()
    except ValidationError:
        effects.rollback()
        items = handle_list_tasks(effects)
        template_name = "_list.html" if is_htmx else "index.html"
        return templates.TemplateResponse(
            request=request,
            name=template_name,
            context={"items": items, "error": "Invalid input values."},
            status_code=422,
        )
    except Exception:
        effects.rollback()
        raise

    if is_htmx:
        items = handle_list_tasks(effects)
        return templates.TemplateResponse(
            request=request,
            name="_list.html",
            context={"items": items, "error": None},
            status_code=201,
        )

    return RedirectResponse(url="/", status_code=303)
