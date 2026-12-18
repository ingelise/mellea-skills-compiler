# Step 6 report: `mellea` becomes an optional extra

Branch `feat/runtime-neutral-spike`. See [RUNTIME_NEUTRAL_PLAN.md](RUNTIME_NEUTRAL_PLAN.md).

## What changed

- **`pyproject.toml`.** `mellea[hooks]>=0.9.0,<0.10` moved from `dependencies` to the `mellea` extra. The `tests` extra includes `mellea-skills-compiler[mellea]`, so Mellea-runtime tests still run in dev. `test_pin_consistency` still checks the string against `MELLEA_PIN`.
- **Clear failure when Mellea is missing.** `get_runtime(Runtime.MELLEA)` raises `RuntimeNotInstalledError`: install `mellea-skills-compiler[mellea]`, or use `--runtime skillrt`.
- **Export bundles for skillrt.** `export` reads the package's recorded runtime (or `--runtime`). For skillrt it rewrites the generated Guardian wiring to go through `get_runtime(Runtime.SKILLRT)` (`create_guardian`, `start`, `create_audit`) and swaps the dependency pin for `SKILLRT_PIN`. The rewrite lives in `export/runtime_codegen.py`, applied once after the target renders, so the four target templates stay single copies. Each rewrite must match: a template change that breaks one raises `RetargetError` instead of shipping Mellea code in a skillrt bundle. Mellea bundles are unchanged. The export lint and notes accept both runtimes (`BlockedError` vs `PluginViolationError`).
- **`ai-atlas-nexus` is kept.** It is only imported lazily and works with Mellea blocked.

## Tests

- `test_mellea_optional.py` runs subprocesses with `mellea` made unimportable: every module in the package imports except `plugins/mellea_adapter.py`, nothing leaks `mellea` into `sys.modules`, the CLI and the skillrt runtime load, and the Mellea runtime error names the fix.
- `test_export_skillrt.py` (20 tests): for all four targets, a skillrt bundle has no Mellea plugin wiring, parses, and pins `SKILLRT_PIN`; Mellea bundles are unchanged; `--runtime` overrides the recorded runtime; no rewrite without a policy manifest; the shell targets keep their `audit_plugin` variable.
- Full suite: 904 passed. The same 2 `test_export_mcp.py` tests fail with or without these changes.

## Caveat: a plain install still pulls in Mellea

`ai-atlas-nexus` 2.0.0 lists `mellea` (unpinned) in its own requirements, though it only imports it lazily. I checked with `pip install --dry-run --report` on this repo: Mellea is in the install set even without the extra. So the extra makes the dependency optional in our metadata and in our code, but the installer does not enforce it. Ways to get a real Mellea-free install:

1. Ask `ai-atlas-nexus` to make `mellea` an extra (best; not in our control).
2. Install with `--no-deps` and list the dependencies explicitly.
3. In uv projects, `override-dependencies` can neutralise the transitive requirement.

I did not build a Mellea-free environment from scratch, so "runs without Mellea installed" is shown by blocking the import, not by an install that lacks the package.

## Not done

- **`skillrt` is not its own distribution.** It ships inside this wheel, but `SKILLRT_PIN` (`skillrt>=0.1.0,<0.2`) names a distribution that is not on any index. A skillrt export bundle cannot `pip install` until skillrt is published separately (or the pin is changed to depend on this package).
- **Generated bundles were not run.** The tests check structure and syntax of the rewritten adapters; none starts a server or runs a model.
- **`export` flags.** Only a runtime flag was added; the experimental status is unchanged.

## Next

Step 7 (optional): Pydantic AI or DSPy adapters on the same hook bus. Before that, decide how skillrt is published, since it blocks installing skillrt export bundles.
