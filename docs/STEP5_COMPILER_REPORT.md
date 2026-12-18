# Step 5 report: compiler side of the runtime switch

Branch `feat/runtime-neutral-spike`. See [RUNTIME_NEUTRAL_PLAN.md](RUNTIME_NEUTRAL_PLAN.md).

## What changed

- **`compile --runtime mellea|skillrt`** (default `mellea`). The choice reaches the backend through `CompilationContext.runtime`, the system prompt, grounding, lints and the post-compile `validate`.
- **Grounding.** For skillrt the compiler writes `intermediate/skillrt_api_ref.json` (`write_skillrt_api_ref`): the three Tier 1 modules, the top-level exports, the forbidden `@generative` parameter names, and an `unsupported` section. It skips the Mellea doc index. `_introspect_package` is now generic; `_introspect_mellea` is a thin wrapper, and Mellea compiles are unchanged. skillrt's reference is not cached, because it ships in this repo and a version-keyed cache would go stale on every edit.
- **`skillrt.support`.** One list of what skillrt rejects (session methods, `instruct` keywords, `@generative` keywords). The grounding file, the prompt directive and the lint all read it. `tests/skillrt/test_support_contract.py` checks each entry against the runtime.
- **Lints.** `lints_for(runtime)` returns the shared lints plus the runtime's pack at the position `import-soundness` always had, so `ALL_LINTS` is unchanged. The skillrt pack adds:
  - `import-soundness` for skillrt: any `mellea` import fails; `skillrt.*` paths must be in the grounding.
  - `skillrt-unsupported-api`: flags Tier 2 calls on session objects, unsupported `instruct` keywords and `precondition_requirements`.
- **Pins.** `SKILLRT_PIN = "skillrt>=0.1.0,<0.2"` and `pin_for(runtime)` in `constants.py`. `test_pin_consistency` checks that every runtime has a pin and that the skillrt pin admits `skillrt.__version__`.
- **Prompt directive.** `.claude/data/runtime_skillrt_directive.md` is appended to both the Claude and pi system prompts for skillrt. It covers imports, the grounding file, the pin, the supported call shapes and the unsupported list. The pin, file name and lists are filled from code, so they cannot drift.
- **Recorded runtime.** `runtime_directive.json` gains a `runtime` field. `validate`, `run` and `certify` use it when `--runtime` is not given: explicit flag, then the recorded runtime, then Mellea.
- **`--repair-mode`.** It already existed. It now carries the runtime, so a repair of a skillrt package gets the same overlay, grounding and lint pack. The repair template itself is unchanged.

## Deviation from the plan

The plan said to fork the `mellea-fy` prompts and extend `test_prompt_template_parity`. I did not fork. The templates are about 200 KB and describe Mellea behaviour that skillrt shares in shape; a copy would drift. A 3 KB overlay carries the differences. `test_prompt_template_parity` now checks that every `Runtime` has a pin, a lint pack and a directive, and that the overlay stays small relative to the templates. If real compiles show the model ignoring the overlay in places the templates are explicit, fork those steps only.

## Tests

- New: `test_runtime_compile.py` (pins, grounding, lint packs, directive, runtime detection, `compile()` wiring including repair mode), `test_support_contract.py`, `test_native_skillrt_packages.py`.
- `test_native_skillrt_packages.py` rewrites the four examples to import `skillrt`. Lint verdicts match the Mellea pack's for every lint, and the rewritten weather package runs natively with output identical to the alias path. The Mellea pack already reports `raw-llm-json-parse` failures on `sentry-find-bugs` and `clawdefender`; the skillrt pack reports the same ones.
- Full suite: 880 passed. The same 2 `test_export_mcp.py` tests fail with or without these changes.

## Not done

- **No real compile.** Nothing here ran a code-writing model with the overlay, so I don't know how well a model follows it. That is the main open risk for this step.
- **Package suffix.** Compiled packages are still named `*_mellea` and keep `melleafy.json`; these are format names used by loaders and export.
- **Smoke check.** It runs unchanged; it only filters Mellea deprecation warnings, which don't apply to skillrt.
- **Export targets.** They still generate Mellea-only code and use `MELLEA_PIN`. Retargeting them needs `skillrt` published as its own distribution first.
- **`SKILLRT_PIN`.** It names a distribution that does not exist on any index yet.

## Next

Step 6: make `mellea[hooks]` an optional extra and keep `ai-atlas-nexus`. That also needs the export targets to pick a pin by runtime.
