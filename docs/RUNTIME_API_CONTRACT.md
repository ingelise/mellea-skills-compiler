# Mellea API surface used by compiled skills (spike output)

Method: AST scan of the 62 `.py` files under `examples/` (four compiled packages), plus a grep of `.claude/commands/*.md` for what the compiler spec permits. Counts are call sites in examples. Source commit `02a23aa`.

`skillrt` must implement Tier 1 to run the four examples. Tier 2 is allowed by the spec but unobserved in any example, so implement it when a skill needs it.

## Tier 1, observed in compiled examples

| Symbol | Observed use | Notes |
|---|---|---|
| `mellea.start_session(BACKEND, MODEL_ID)` | 22 calls, always `with ... as m` (also `m1`..`m6`) | Context manager. Two positional args. One session per output schema (KB5). |
| `m.instruct(description, ...)` | 11 calls (AST) | Keywords seen: `grounding_context` (11), `format` (11, a Pydantic class), `model_options` (11), `strategy` (10), `requirements` (6). |
| return of `m.instruct` | `thunk.value` | Pipelines call `Model.model_validate_json(thunk.value)`. So the return must expose a JSON `str` as `.value` when `format=` is set. |
| `@mellea.generative` | 7 slots | Docstring is the prompt. Called as `slot(m, **kwargs)`. Return annotations seen: `str`, `Literal[...]`. Docstring says "Set `result` to ...", so output is wrapped in a one-field schema. |
| `RepairTemplateStrategy(loop_budget=N)` | 14 | Only strategy observed. Failure reasons are fed back on retry. |
| `req(description, validation_fn=None)` | 5 | Without `validation_fn` it is LLM-judged. |
| `check(description)` | 2 | Spec says shorthand for `Requirement(description=..., check_only=True)`. |
| `simple_validate(fn)` | 1 | Wraps `fn(output: str) -> bool` as a `validation_fn`. |
| `ModelOption.SYSTEM_PROMPT` | 15 | Used as `model_options={ModelOption.SYSTEM_PROMPT: PREFIX_TEXT}` for persona (KB7). |

Imports seen: `mellea.{start_session, generative}`, `mellea.backends.model_options.ModelOption`, `mellea.stdlib.sampling.RepairTemplateStrategy`, `mellea.stdlib.requirements.{req, check, simple_validate}`.

### Constraint on `@generative` slots

Forbidden parameter names (spec KB6; live list read from `mellea.stdlib.components.genstub._disallowed_param_names` by `compile/grounding.py`): `m`, `context`, `backend`, `model_options`, `strategy`, `precondition_requirements`, `requirements`, `f_args`, `f_kwargs`. `skillrt` must expose an equivalent list so the lint and grounding step stop importing `mellea`.

## Tier 2, permitted by the spec, not observed in examples

`m.query`, `m.transform`, `m.chat`, `m.react` (with a toolbox), `ModelOption.TOOLS`, `Requirement(description=...)`, `user_variables=` with `{{ key }}` placeholders in the description (spec mandates it in some patterns, examples use `grounding_context`), `prefix=` (output prefix, not persona), `return_sampling_results=True` (debug only).

`m.react` and `ModelOption.TOOLS` matter for pattern P3 (LLM-directed tool calls). They are the biggest piece of Tier 2 and drive the `tool_pre`/`tool_post` events.

## Events certify consumes

The neutral schema is `src/mellea_skills_compiler/runtime/events.py`. The table below is the Mellea hook view. Guardian also depends on Mellea component types (`Requirement`, `Instruction`, `SyncGenerativeStub`, `format_for_llm()`), and the Mellea adapter resolves those into plain text and an `is_validation_call` flag, so a new runtime supplies text, not components.

Guardian and audit plugins (`plugins/guardian.py`, `plugins/audit.py`) register on these Mellea hook types.

| Hook | Used by | Payload fields read |
|---|---|---|
| `GENERATION_PRE_CALL` | Guardian (audit and sequential), audit | `prompt`, `generation_id` |
| `GENERATION_POST_CALL` | Guardian, audit | `model_output`, `generation_id` |
| `TOOL_PRE_INVOKE` | Guardian, audit | `model_tool_call` |
| `TOOL_POST_INVOKE` | Guardian, audit | `model_tool_call`, `tool_output`, `success`, `execution_time_ms` |
| `GENERATION_ERROR` | Guardian, audit | `error` |
| `GENERATION_BATCH_PRE_CALL`, `_POST_CALL`, `_ERROR` | Guardian, audit | batch variants of the above |
| `COMPONENT_PRE_EXECUTE`, `COMPONENT_POST_SUCCESS`, `COMPONENT_POST_ERROR` | audit | none read by audit. Guardian reads `payload.action` in one helper (unverified which hook feeds it) |
| `VALIDATION_POST_CHECK` | audit | validation result |

Modes in use: `AUDIT`/`FIRE_AND_FORGET` (observe) and `SEQUENTIAL` (enforce, returns `block()`, surfaced as `PluginViolationError`). The neutral bus needs an equivalent of "block this call and raise".

Not needed by the examples: the other hook types in Mellea's list of 17.

## Open questions to answer before step 3

1. Exact prompt Mellea builds from `description` + `grounding_context` + `requirements`. Mellea source is not installed here, so this is unread. It drives output drift (step 4).
2. Exact repair-feedback text of `RepairTemplateStrategy`.
3. How `@generative` builds and parses its one-field response schema, including `Literal` returns.
4. How `check_only` requirements differ from `req` in the loop (validated but never repaired against?).
5. Whether `generation_id` is needed outside Guardian's pre/post pairing.
