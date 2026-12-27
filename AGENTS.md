# AGENTS.md — Rules for Using `jigspec`

1. **Never edit `generated/`** (`backend/generated/`, `frontend/src/generated/`, or `sdk/generated/`): edit the `.spec.yaml` file and run `jigspec build <spec>`.
2. **Keep `.spec.yaml` declarative**: define only `target`, entities, field constraints, routes/operations, effects, and invariants (no imperative branching).
3. **Write logic only in `handlers/<module>.py`**: strictly obey the injected route `Effects` Protocol (`Create*Effects`, `List*Effects`, etc.).
4. **No direct I/O in handlers**: never import SQLAlchemy, FastAPI, `httpx`, `requests`, or touch disk inside `handlers/`.
5. **Always verify via CLI**: run `jigspec verify <spec>` (Pyright strict + Hypothesis) before completing any change.
6. **Fix failures in order**: resolve static type errors (`stage: "pyright"`) first, then Hypothesis counterexamples (`stage: "pytest"`).
7. **Need an escape hatch?** Run `jigspec eject <module> --project-dir <dir>` to detach generated code into plain source files.
