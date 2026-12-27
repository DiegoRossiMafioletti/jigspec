# AUTO-GENERATED — DO NOT EDIT
# jigspec-spec-sha256: d2c8bcfadbbf4ff7b1042ade8aff2688ab6b1fa6d9db538b940699130210ef73
"""Hypothesis property-based tests generated from `.spec.yaml` invariants."""

from __future__ import annotations

from typing import Literal

from hypothesis import given, settings
from hypothesis import strategies as st

from generated.tasks.contract import FakeTasksEffects
from generated.tasks.schema import (
    CreateTaskInput,
)
from handlers.tasks import (
    handle_create_task,
)


@settings(max_examples=50, derandomize=True, database=None)
@given(
    title=st.text(
        alphabet=st.characters(min_codepoint=97, max_codepoint=122),
        min_size=1,
        max_size=32,
    ),
    priority=st.sampled_from(['low', 'medium', 'high']),
)
def test_create_task_invariants(
    title: str,
    priority: Literal['low', 'medium', 'high'],
) -> None:
    """Verify all declared invariants for `POST /tasks`."""
    payload = CreateTaskInput(
        title=title,
        priority=priority,
    )
    effects = FakeTasksEffects()
    result = handle_create_task(payload, effects)
    # Invariant: task_initial_status_open
    assert result.status == "open", (
        "Invariant 'task_initial_status_open' violated"
    )
    # Invariant: task_title_preserved
    assert result.title == payload.title, (
        "Invariant 'task_title_preserved' violated"
    )
    # Invariant: task_priority_preserved
    assert result.priority == payload.priority, (
        "Invariant 'task_priority_preserved' violated"
    )
    # Invariant: task_id_non_empty
    assert bool(result.id), (
        "Invariant 'task_id_non_empty' violated"
    )
    # Invariant: task_persisted
    assert any(
        saved.id == result.id
        for saved in effects.saved_tasks
    ), "Invariant 'task_persisted' violated"
