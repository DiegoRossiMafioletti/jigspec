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

## 3. Methodology & Honest Caveats

- **Environment:** Linux (Python 3.13.9, Pyright 1.1.414, Pytest 9.2.0, Hypothesis 6.179.0 with `max_examples=50, derandomize=True`).
- **Token counts:** Computed using a model-agnostic deterministic `len(text) / 4` approximation so the benchmark runs completely offline without external tokenizer downloads. Relative reduction percentages are insensitive to tokenizer choice.
- **What this benchmark proves vs. what comes next:**
  - *Proven here:* deterministic codegen leverage, context/surface reduction, zero runtime overhead, 100% catch rate across 9 realistic static/contract fault classes, and ~93% error-payload compression.
  - *Next benchmark planned:* live end-to-end LLM `pass@1` and `pass@3` repair comparisons (e.g., local 7B/14B Ollama models vs. frontier cloud models, with `jigspec` vs. unconstrained raw FastAPI prompting) once validated against real production modules.
