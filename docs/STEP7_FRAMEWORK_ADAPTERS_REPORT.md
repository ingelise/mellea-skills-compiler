# Step 7 report: DSPy and Pydantic AI on the hook bus

Branch `feat/runtime-neutral-spike`. See [RUNTIME_NEUTRAL_PLAN.md](RUNTIME_NEUTRAL_PLAN.md).

## What was built

- **`skillrt.adapters.dspy_adapter.GovernedLM`**: a `dspy.LM` subclass. It overrides `__call__` and `acall`, emits `generation_pre_call` before the request, then `generation_post_call` or `generation_error`.
- **`skillrt.adapters.pydantic_ai_adapter.GovernedModel`**: a Pydantic AI `WrapperModel`. It wraps `request` and `request_stream` (the post event fires when the stream closes).
- **`skillrt/adapters/_generation.py`**: the shared emitter. A blocking handler's `Block` raises `BlockedError` out of `pre()`, before the model is called.
- **Extras.** `dspy` (`dspy>=3.5,<4`) and `pydantic-ai` (`pydantic-ai-slim>=2,<3`), both in the `tests` extra. skillrt never imports either framework; importing an adapter without its framework says which extra to install.

Both adapters feed the same bus that `Session` uses. Guardian and the audit trail are registered exactly as for a skillrt skill (`get_runtime(Runtime.SKILLRT).create_guardian(...)` and `.create_audit(...)`), so a DSPy or Pydantic AI program gets Guardian checks, enforce-mode blocking and an `audit_trail.jsonl` with no changes to either.

## Design choices

- **A model wrapper, not DSPy's callbacks.** DSPy catches `Exception` raised in its callbacks and only logs it, so a callback cannot block a call. Wrapping the LM can.
- **Public surfaces only.** `dspy.LM.__call__`/`acall` and `WrapperModel.request`/`request_stream`. DSPy 3.5 rebuilt its LM internals (the `lm15` engine), so the adapter avoids anything below `__call__`.
- **Guardian sees the whole prompt.** `input_text` is the full text sent to the model (system prompt, instructions, demos, user input), not only the user's input. Guardian risk checks may therefore behave differently than in a compiled skill.

## Tests (`tests/skillrt/`)

- `test_framework_adapters.py` (11): events for a Pydantic AI request and a DSPy program; blocking stops the call (the fake model or server sees no request, observers still see the attempt); errors emit `generation_error`; streaming and async calls; Guardian audit and enforce plus the audit trail on both frameworks; a DSPy `BootstrapFewShot` run where the number of pre events, post events and HTTP requests are equal.
- `test_adapters_optional.py` (2): skillrt imports with both frameworks blocked, and each adapter names its extra when the framework is missing.
- The fake server now also speaks the OpenAI-compatible endpoint that DSPy uses.
- Full suite: 917 passed. The same 2 `test_export_mcp.py` tests fail with or without these changes.

## Not done

- **Model calls only.** Tool calls and DSPy module or Pydantic AI agent boundaries emit no events, so tool-stage Guardian checks do not apply to these frameworks.
- **No real model.** All replies come from fakes. The optimiser test shows every call is governed, not that optimisation improves a metric, so the "cheapest test of fixture-driven optimisation" question is still open.
- **One call per event.** Each model call gets a new session id, so the audit trail cannot group the calls of one program run.
- **Version drift.** DSPy changed its LM internals between releases and Pydantic AI is on 2.x; the adapters are tested on dspy 3.5.0 and pydantic-ai-slim 2.82.0 only.
- **DSPy fallback calls.** DSPy's default adapter retries with a JSON adapter when parsing fails; each retry is a governed call of its own.

## Next

The plan's seven steps are all done on this branch. Open items, in order of impact: publish `skillrt` as its own distribution (blocks skillrt export bundles), a real compile and real-model run for skillrt, and `ai-atlas-nexus` making `mellea` optional upstream.
