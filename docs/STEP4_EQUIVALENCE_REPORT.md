# Step 4 report: equivalence gate on the four examples

Branch `feat/runtime-neutral-spike`. See [RUNTIME_NEUTRAL_PLAN.md](RUNTIME_NEUTRAL_PLAN.md).

## What the gate does

`tests/skillrt/test_equivalence_examples.py` copies each example (`weather`, `sentry-find-bugs`, `superpowers-systematic-debugging`, `clawdefender`) to a temp directory and runs every fixture once under Mellea and once under skillrt, through `run_pipeline`. The model is a fake Ollama server whose reply is a pure function of the request (`tests/skillrt/schema_fake.py`): a minimal valid instance for a JSON schema, "yes" for judge prompts, a fixed sentence otherwise. `curl` is stubbed for `weather`.

It checks, per fixture:

- **Model requests.** The HTTP request bodies are identical (compared as a sorted list).
- **Results.** `fixture_results.json` is identical, with the temp path scrubbed.
- **Audit trails** (guardian in audit mode, guardian call stubbed). Entries are identical after dropping ids, timestamps and latencies. Mellea's observers are fire-and-forget, so order across hook types is not stable; entries are compared as a multiset, and order is compared within each hook type.

## Result

All 8 gate tests pass (4 examples, 2 checks each). Full suite: 830 passed; the same 2 `test_export_mcp.py` tests fail with or without these changes.

## Differences found and fixed

- **Validation events.** Mellea emits one `validation_post_check` per validation round, including an empty round before every `@generative` call that has arguments. skillrt emitted one per requirement. skillrt now emits one per round and one empty round before a slot call with arguments.
- **Audit fields.** The Mellea adapter read `passed` and `reason` from the payload, which real Mellea payloads do not have, so audit entries always held `null` and an empty string. It now falls back to `all_validations_passed` and the failed results' reasons. This is a behaviour change for the Mellea path (audit entries gain real values); the old attribute names still win when present.

## Control coverage

AUTOMATED, PARTIAL and MANUAL levels come from `classify_governance_requirements`, which reads only the policy manifest and the control mappings. It takes no runtime input, so no control can change level between runtimes. What does depend on the runtime is the evidence the audit trail records, and that is now identical.

## Not covered

- **A real model.** Replies come from a fake, so this proves the two runtimes send the same requests and handle replies the same way, not that a model behaves the same.
- **Enforce mode on the examples.** Enforce blocking is tested on a small package (`test_run_pipeline_skillrt.py`), not on the four examples.
- **Repair paths.** The fake always passes validation, so repair loops on the examples are covered only by the earlier parity tests.
- **`fixtures` module cache.** `load_fixtures` imports a top-level module named `fixtures`, which clashes when two skills run in one process. The test purges it. This is an existing quirk, not changed here.

## Next

Step 5: compiler side (per-runtime grounding reference, split lints, `MELLEA_PIN`, `mellea-fy` prompts, `--repair-mode`).
