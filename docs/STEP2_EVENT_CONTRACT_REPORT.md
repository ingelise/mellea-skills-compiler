# Step 2 report: runtime-neutral event contract

Commit `fc3e3b2` on `feat/runtime-neutral-spike`. See [RUNTIME_NEUTRAL_PLAN.md](RUNTIME_NEUTRAL_PLAN.md) for the plan and [RUNTIME_API_CONTRACT.md](RUNTIME_API_CONTRACT.md) for the API surface.

## What changed

- **`runtime/events.py`.** The neutral event contract: `LLMEvent`, `EventKind`, `ToolCall`, `BatchItem`, `Block`. Events carry plain text, so a new runtime does not need Mellea's component types.
- **`plugins/guardian.py` and `plugins/audit.py`.** No longer import `mellea`. Each has a `handle(event)` entry point, and enforce mode returns a `Block`. Block codes and messages are unchanged.
- **`plugins/mellea_adapter.py`.** The only module under `plugins/` that imports `mellea`. It holds the hook classes, converts payloads to events, and turns a `Block` into Mellea's `block(...)`.
- **Old imports.** `from ...plugins.guardian import GuardianAuditPlugin` and the existing test patches still work, because the old names resolve lazily to the adapter.
- **`models.py`.** Dropped an annotation-only `PluginViolationError` import.

## Tests

- Existing tests: 742 pass unchanged.
- Failures: the same 2 `test_export_mcp.py` tests fail as before the change. They do a pip install and a wheel build.
- New tests: 38 added. One imports the neutral modules with `mellea` blocked. Another drives the same scenario through Mellea payloads and through hand-built events and compares the audit entries, which match.
- Full suite: 780 pass.

## Behaviour change

On a post-call event with no model output, the paired validation id is now discarded before returning. Previously it stayed in the set. This only removes a leak.

## Not yet neutral

`certification/pipeline.py` still imports `PluginViolationError` and `initialize_plugins` from Mellea. That is runtime wiring, so it belongs to step 3 or step 5.

## Next

Step 3: build `skillrt`, the shim runtime, behind `--runtime mellea|skillrt`.
