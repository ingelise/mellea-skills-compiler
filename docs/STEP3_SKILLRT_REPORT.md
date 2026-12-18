# Step 3 report: `skillrt` runtime and `--runtime` flag

Commits `56e7364` and `9e757b7` on `feat/runtime-neutral-spike`. See [RUNTIME_NEUTRAL_PLAN.md](RUNTIME_NEUTRAL_PLAN.md) for the plan and [RUNTIME_API_CONTRACT.md](RUNTIME_API_CONTRACT.md) for the API surface.

## What changed

- **`src/skillrt/`.** A small runtime that implements every Tier 1 Mellea symbol compiled skills use: `start_session`, `m.instruct` (with `grounding_context`, `format`, `model_options`, `strategy`, `requirements`), `@generative`, `RepairTemplateStrategy`, `req`/`check`/`simple_validate` and `ModelOption`. It has its own hook bus and talks to Ollama (native `/api/chat`) or any OpenAI-compatible server.
- **Prompts.** The Jinja templates are copied from Mellea (Apache 2.0, with a NOTICE) so request bodies match.
- **`skillrt.compat.alias_as_mellea()`.** Maps `mellea.*` module names to skillrt, so packages already compiled for Mellea run unchanged with real `mellea` blocked.
- **`--runtime mellea|skillrt`.** Added to `run` and `certify`; default `mellea`. `plugins/runtimes.py` chooses the guardian, audit, session start and import wiring per runtime. `plugins/skillrt_adapter.py` registers Guardian (priority 40, blocking in enforce mode) and the audit trail (priority 100) on the skillrt bus.
- **`certification/pipeline.py`.** No longer imports `mellea` at module level. Blocked-call handling catches both runtimes' errors via `plugins/blocked.py`.

## Tests

- **Parity oracle.** A fake Ollama server records HTTP requests. The same scenarios run through real Mellea and skillrt; request bodies and return values must be identical (15 tests). A deliberate mutation was caught.
- **Behaviour.** Session and hook-bus tests, plus the weather example run end to end with `mellea` blocked (23 tests).
- **Pipeline.** Four tests for `run --runtime skillrt`: guardian off, audit mode, enforce mode (blocked before any model call), and default runtime stays `mellea`.
- **Full suite.** 822 passed. The same 2 `test_export_mcp.py` tests fail with or without these changes (pip install, wheel build).

## Behaviour notes

- Hook semantics: blocking handlers run first by priority; a `Block` raises `BlockedError`. Observers always run, even after a block. Observer errors are swallowed; blocking-handler errors propagate (fail closed).
- Python-validator requirements need no judge call, so the model is called once per attempt.

## Known gaps

- Tier 2 features (`m.query`, `m.transform`, `m.chat`, `m.react`, tools, `return_sampling_results`, images, audio) raise `NotImplementedError`. None are used by the four examples.
- No server health check or model pull at session start.
- `concurrency_budget` above 1 and streaming validation are unsupported.
- Export targets, `compile/grounding.py` and `compile/lints.py` are still Mellea-only (step 5 and 6).

## Next

Step 4: run the four examples under both runtimes and compare outputs and audit trails.
