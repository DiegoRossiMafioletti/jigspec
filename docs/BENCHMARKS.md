# Benchmarks & Empirical Validation

All metrics below are measured directly from the four reference targets in this repository using the reproducible benchmark script [`benchmarks/run_benchmarks.py`](../benchmarks/run_benchmarks.py).

## Reproduce Locally

```bash
source .venv/bin/activate
python benchmarks/run_benchmarks.py
python benchmarks/run_benchmarks.py --json
```

---

## 1. Spec Leverage, LLM Surface Reduction & Context Savings

**Question:** *How much boilerplate is removed from the LLM's editable surface and prompt context across all four target stacks?*

| Target Pack | Module | Spec LOC | Generated Files | Generated LOC | Handler LOC (LLM Sandbox) | LLM Surface Reduction | Prompt Context (Surgical / Full Module) | Prompt Token Reduction | Codegen Time | Runtime `jigspec` Imports |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| `fullstack-react` | `orders` | 91 | 8 | 255 | **31** | **89.2%** | 1,143 / 4,077 tok | **72.0%** | 64.9 ms | **0** |
| `python-ssr` | `tasks` | 85 | 10 | 306 | **21** | **93.6%** | 958 / 4,382 tok | **78.1%** | 78.7 ms | **0** |
| `python-domain` | `shipping` | 79 | 6 | 137 | **31** | **81.5%** | 747 / 1,661 tok | **55.0%** | 50.6 ms | **0** |
| `python-sdk` | `shipments` | 94 | 9 | 280 | **34** | **89.2%** | 1,204 / 4,462 tok | **73.0%** | 65.9 ms | **0** |

### Key Takeaways
- **81.5%–93.6% smaller LLM write surface:** Instead of generating and maintaining 168–327 non-empty lines across 6–10 files, the LLM only touches a single 21–34 LOC handler file.
- **55.0%–78.1% smaller prompt context:** Passing only `schema.py`, `contract.py`, and declared `invariants` removes runtime wiring, ORM definitions, FastAPI routers, HTML templates, and SDK/frontend clients from the model's context window.
- **< 80 ms deterministic build:** All 6–10 artifacts per target are generated locally in 51–79 ms with zero LLM tokens and zero network calls.
- **Zero runtime overhead:** Generated code imports **zero** modules from `jigspec`.

---

## 2. Fault-Injection Benchmark (9 Realistic LLM Bugs)

**Question:** *When an LLM introduces subtle type, capability, persistence, event, rounding, math, or idempotency bugs inside `handlers/`, does the closed verification loop catch them—and how compact is the error feedback returned for self-repair?*

Each mutation is injected into an isolated temporary copy of the target project and executed through `verifier.verify_module()`.

| Case ID | Injected LLM Bug | Gate | Caught | Latency | Raw Output -> Compact JSON | Feedback Compression |
| :--- | :--- | :--- | :---: | ---: | ---: | ---: |
| `M1_undeclared_effect` | Hallucinates undeclared `effects.send_email()` method | `pyright` (fail-fast) | **YES** | 3.18 s | 6,972 -> 288 B | **95.9%** |
| `M2_readonly_mutation` | Read-only `list_orders` handler calls `effects.save_order()` | `pyright` (fail-fast) | **YES** | 3.17 s | 6,971 -> 287 B | **95.9%** |
| `M3_wrong_return_type` | Handler returns raw `dict` instead of typed `OrderSchema` | `pyright` (fail-fast) | **YES** | 3.34 s | 6,437 -> 246 B | **96.2%** |
| `M4_wrong_status` | Sets initial `status="cancelled"` instead of `"pending"` | `pytest` (Hypothesis) | **YES** | 4.50 s | 2,984 -> 292 B | **90.2%** |
| `M5_missing_event` | Emits wrong event topic (`order.other` instead of `order.created`) | `pytest` (Hypothesis) | **YES** | 4.31 s | 3,762 -> 293 B | **92.2%** |
| `M6_missing_persistence` | Returns `OrderSchema` without calling `effects.save_order()` | `pytest` (Hypothesis) | **YES** | 4.04 s | 3,524 -> 279 B | **92.1%** |
| `M7_unrounded_decimal` | Omits 2-decimal `quantize()` in `shipping` | `pytest` (Hypothesis) | **YES** | 3.21 s | 4,902 -> 359 B | **92.7%** |
| `M8_below_base_fee` | Subtracts weight surcharge instead of adding it | `pytest` (Hypothesis) | **YES** | 3.02 s | 4,194 -> 356 B | **91.5%** |
| `M9_non_idempotent` | Uses random `uuid4()` in deterministic shipping quote | `pytest` (Hypothesis) | **YES** | 3.53 s | 4,412 -> 354 B | **92.0%** |

**Summary:**
- **Catch rate:** **9 / 9 (100.0%)**
- **Fail-fast enforcement:** All 3 static/capability errors (`M1`–`M3`) halt at Gate 1 (`pyright`) without invoking `pytest`.
- **Average feedback compression:** **93.2%** fewer bytes sent back to the LLM compared to raw tool output (`246–359 bytes` of structured JSON vs. `2,984–6,972 bytes` of raw diagnostics).

### Real Compact Diagnostics Produced by `verifier.py`

**Gate 1 (`M2_readonly_mutation` — capability violation caught statically):**
```json
{"ok":false,"stage":"pyright","errors":[{"tool":"pyright","file":".../handlers/orders.py","line":38,"rule":"reportAttributeAccessIssue","message":"Cannot access attribute \"save_order\" for class \"ListOrdersEffects\"\n  Attribute \"save_order\" is unknown"}]}
```

**Gate 2 (`M7_unrounded_decimal` — Hypothesis shrunk counterexample):**
```json
{"ok":false,"stage":"pytest","errors":[{"tool":"pytest","file":"backend/generated/shipping/test_prop.py::test_calculate_shipping_invariants","message":"AssertionError: Invariant 'shipping_two_decimal_places' violated","counterexample":"test_calculate_shipping_invariants( base_fee=Decimal('0.01'), weight_kg=Decimal('0.00'), distance_km=Decimal('0.01'), )"}]}
```

**Gate 2 (`M8_below_base_fee` — sign bug shrunk counterexample):**
```json
{"ok":false,"stage":"pytest","errors":[{"tool":"pytest","file":"backend/generated/shipping/test_prop.py::test_calculate_shipping_invariants","message":"AssertionError: Invariant 'shipping_covers_base_fee' violated","counterexample":"test_calculate_shipping_invariants( base_fee=Decimal('0.02'), weight_kg=Decimal('0.05'), distance_km=Decimal('0.00'), )"}]}
```

---

## 3. Live Coding-Agent A/B Benchmark (Same Model, Same Requirements)

**Question:** *When an AI coding agent builds a realistic production service + typed SDK from scratch, how much faster and cheaper is it with `jigspec` compared to an unconstrained freeform agent on the exact same model and requirements?*

### Experimental Setup
- **Task:** Build a complete Coupons Service (FastAPI + SQLAlchemy 2.0 + Pydantic v2 + SQLite persistence + typed synchronous Python HTTPX SDK):
  - `Coupon` table with unique indexed `code`, composite index `(code, duration)`, `Numeric(5, 2)` `discount_pct`, nested JSON `CouponMeta`, and `redemptions_count` defaulting to `0`.
  - `GET /health`, `GET /coupons` (filtered by `duration`, paginated `skip`/`limit` with envelope), `POST /coupons` (`201`, cross-field `starts_at < ends_at` and `required_if` for `duration == "repeating"`, `ROUND_HALF_UP` 2-decimal quantization, structured `409` duplicate conflict + rollback, `"coupons.created"` domain event), and `DELETE /coupons/{id}` (`204 No Content` / `404`).
  - Typed Python `CouponsClient` with client-side Pydantic validation and URL-encoded path parameters.
- **Controlled A/B Conditions:** Two isolated workspaces received the exact same `README_TASK.md` and strict `pyrightconfig.json` and ran in parallel on the exact same frontier coding model:
  - **Baseline Agent (Freeform):** No `jigspec`. Authored all backend, ORM, router, event bus, SDK, and test files by hand.
  - **`jigspec` Agent:** Cold-start agent that authored `specs/coupons.spec.yaml` from scratch, ran `jigspec build --no-llm` and `jigspec scaffold-runtime`, and implemented only `backend/handlers/coupons.py`.
- **Independent Judge:** Both completed apps were audited identically for server-reported token usage, wall-clock time, `pyright --strict`, `ruff`, business-layer I/O isolation, and 12 black-box HTTP + real SQLite conformance assertions.

### Measured A/B Results

| Metric | Freeform Baseline Agent | `jigspec` Agent | Delta / Improvement |
| :--- | ---: | ---: | :--- |
| **Wall-Clock Completion Time** | 370 s (6m 10s) | **146 s (2m 26s)** | **2.53x faster (-60.5%)** |
| **LLM Output Tokens (server-reported)** | 42,941 | **13,192** | **-69.3% (3.26x fewer)** |
| **Fresh Input Tokens (server-reported)** | 97,239 | **69,749** | **-28.3%** |
| **Cache Read Tokens (server-reported)** | 967,300 | **617,286** | **-36.2%** |
| **Total Tokens Processed** | 1,107,480 | **700,227** | **-36.8%** |
| **Agent Turns** | 22 | **18** | **-18.2%** |
| **Files Authored by Agent** | 13 | **2** (`spec.yaml` + `handler.py`) | **-84.6%** |
| **Lines Authored by Agent (all / prod-only)** | 1,413 / 757 | **285** (1,220 total delivered) | **-79.8% / -62.4%** |
| **Verification Passes After Implementation** | 4 fix cycles (Pyright, 24 Ruff, 2 SDK test failures) | **1st-try PASS** (`verify` + `check` + `pyright` + `ruff`) | Zero repair cycles |
| **Business Logic I/O Leaks (`sqlalchemy`/`fastapi`)** | **1 (`sqlalchemy` imported in `service.py`)** | **0 (pure `Effects` Protocol)** | Strict isolation enforced |
| **Black-Box HTTP + Real SQLite Conformance** | 11 / 12 *(flat 409 JSON vs. nested `detail`)* | **12 / 12** | **100% conformance** |

### Honest Nuances Observed
- **Where Baseline went deeper:** The freeform agent wrote a custom SQLAlchemy `UTCDateTime` `TypeDecorator` for SQLite timezone preservation and 53 hand-written unit/SDK integration tests (whereas `jigspec` auto-generated 7 Hypothesis property tests and standard `DateTime(timezone=True)`).
- **Why `jigspec` won on speed, cost, and architectural hygiene:** Even counting cold-start exploration turns where the `jigspec` agent read `spec_schema.py` and ran an extra manual smoke test, eliminating boilerplate authoring cut **output tokens by 69.3%** (the highest-priced token tier on every LLM API), cut wall-clock latency by **60.5%**, eliminated every lint/type fix cycle on the handler, and prevented `sqlalchemy` from leaking into business logic.
- You can also run automated live-API comparisons against your own OpenAI-compatible or local Ollama models with [`benchmarks/run_llm_benchmark.py`](../benchmarks/run_llm_benchmark.py).

---

## 4. Local 9B Open-Weights LLM Benchmark (Ollama Closed-Loop Self-Repair)

**Question:** *Can a small 9B quantized local open-weights model (`Q4_K_M`) reliably deliver a complex async backend module (3 routes, RBAC scopes, 5 Hypothesis invariants, SQLAlchemy 2.0 + FastAPI + HTTPX SDK) when constrained by `jigspec`'s sandbox and closed verification loop?*

Measured live via [`benchmarks/run_llm_benchmark.py`](../benchmarks/run_llm_benchmark.py) and `jigspec build` against a local Ollama server running a 9B `Q4_K_M` Qwen3.5-family coding model (`ornith-1.5:9b-128k`, `JIGSPEC_LLM_REASONING_EFFORT=none`, `JIGSPEC_LLM_TEMPERATURE=0.2`, default `num_predict=4096`):

### 4a. Closed-Loop `jigspec build` on `shipping` (`python-domain`)
- **Result:** **PASS** (`Pyright --strict` + `Hypothesis`) in **56.5 s** across **3 attempts (2 automated self-repairs)**.
- **Observed repair trajectory:**
  1. *Attempt 1:* Hallucinated `payload.quote_id` (not on `CalculateShippingInput`) and multiplied `Decimal * float` -> caught fail-fast by `Pyright --strict`.
  2. *Attempt 2:* Fixed `Decimal` arithmetic, still missed an error import -> caught by `Pyright --strict`.
  3. *Attempt 3:* Produced a clean **37-line** handler with zero framework imports that passed `Pyright --strict` and all `Hypothesis` invariants.

### 4b. A/B Comparison on Async `coupons` (`python-sdk`, 3 routes, RBAC, 5 invariants)

| Mode | Model | Result | Attempts | Prompt Tokens | Completion Tokens | LLM-Generated LOC | Wall-Clock Time | Pyright Repairs | Hypothesis Repairs |
| :--- | :--- | :---: | :---: | ---: | ---: | ---: | ---: | :---: | :---: |
| **Freeform Baseline** | 9B `Q4_K_M` (Ollama) | **FAIL (truncated at 4,096 tok)** | 1 | 362 | 4,096 *(hit cap)* | 543 *(incomplete)* | 93.6 s | N/A | N/A |
| **`jigspec` Sandbox** | 9B `Q4_K_M` (Ollama) | **PASS (`Pyright` + `Hypothesis`)** | 5 | 17,522 | **3,234** *(647 / attempt)* | **81** (`handlers/coupons.py`) | 124.6 s | **2** | **2** |

### Key Takeaways for Local / Small Models
- **Avoids the output truncation cliff:** Generating ORM models, Pydantic schemas, async FastAPI routers, RBAC dependencies, and a typed HTTPX SDK in one shot exceeded the model's `4,096`-token output cap at 543 lines. With `jigspec`, the same 9B model only had to author **81 lines** of business logic—using **21.0% fewer total completion tokens across all 5 attempts combined** than the single truncated baseline call.
- **Small models self-repair real behavioral bugs when given shrunk counterexamples:** Across the 5 closed-loop iterations, `Pyright --strict` caught **2 static type/contract errors** and `Hypothesis` caught **2 runtime invariant violations**—and the 9B model repaired all four automatically to pass 100% green.

---

## 5. Methodology & Honest Caveats

- **Environment:** Linux (Python 3.13.9, Pyright 1.1.414, Pytest 9.2.0, Hypothesis 6.179.0 with `max_examples=50, derandomize=True`).
- **Static benchmark token counts (Section 1):** Computed using a model-agnostic deterministic `len(text) / 4` approximation so `benchmarks/run_benchmarks.py` runs completely offline without external tokenizer downloads.
- **Live A/B token counts (Sections 3 & 4):** Exact server-reported token counts summed across every turn/attempt.
