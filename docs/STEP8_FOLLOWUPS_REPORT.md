# Follow-ups report: packaging, real compile, real model, install without mellea

Branch `feat/runtime-neutral-spike`. These were the three open items after step 7.

## 1. skillrt as its own distribution

- `src/skillrt` moved to `packages/skillrt/` with its own `pyproject.toml` (dependencies: `pydantic`, `httpx`, `jinja2`; no `mellea`). The compiler depends on `skillrt>=0.1.0,<0.2` (`SKILLRT_PIN`) and no longer ships it.
- Verified: a wheel built from `packages/skillrt` installs into an empty virtual environment with only those three dependencies, runs a session, a `@generative` slot and a repair strategy against a fake server, and `alias_as_mellea()` works. `mellea` is not installed there.
- The `Dockerfile` installs `packages/skillrt` before the compiler.
- **Still not published.** I did not upload anything to an index; that is yours to do. Until then, install `packages/skillrt` first (the install script and Dockerfile do), otherwise `pip install` of the compiler cannot resolve `skillrt`.

## 2. A real compile and a real model

- **Real compile.** `mellea-skills compile examples/weather/spec.md --runtime skillrt --backend claude --model aws/claude-sonnet-5-5` ran in an environment without `mellea`, finished in about 5 minutes, and passed every lint in the skillrt pack. The model followed the prompt overlay: the generated package imports only `skillrt`, its `pyproject.toml` pins `skillrt>=0.1.0,<0.2`, and `compile_metadata.json` lists only `skillrt` as an installed runtime. The output is saved as `examples/weather-skillrt/`. The smoke check was skipped because no Ollama server was reachable.
- **Real model at run time.** All 8 fixtures of that package ran under `--runtime skillrt` against `aws/claude-haiku-5-5` (OpenAI-compatible endpoint, `BACKEND` and `MODEL_ID` edited in a copy of `config.py`). All 8 succeeded with sensible results (valid forecasts, out-of-scope and missing-location handling).
- **Real model, both runtimes.** The same Mellea-compiled weather example ran under both runtimes on 4 fixtures. Three matched; `rain_check_city` did not, in 3 of 3 repeats. Cause: Mellea's OpenAI backend sends `"strict": true` in `response_format`, skillrt did not, and the model classified the same input differently. Fixed in `_transport.py`; after the fix, 3 of 3 repeats match. The remaining request difference is Mellea's `"tools": null`, which carries no meaning.
- **Why the earlier gate missed it.** The parity and equivalence tests used the Ollama path. New tests compare requests on the OpenAI-compatible path for all four examples (`test_openai_compatible_requests_match`, `test_openai_transport.py`). The weather one fails if `strict` is removed.

## 3. Installing without mellea

- `ai-atlas-nexus` still requires `mellea`, so a plain install pulls it in. `scripts/install_without_mellea.py` resolves the normal dependency set, drops `mellea`, and installs the rest with `--no-deps`.
- Verified in a fresh virtual environment (172 packages, CPU build of `torch`, no `mellea`): the CLI starts, the compile above ran in it, and the test suite gives 822 passed, 10 skipped (tests that need `mellea`) and the same 2 old failures.
- Bugs this found and fixed: compile metadata crashed when `mellea` was missing (`CompileMetadata` now records whichever runtimes are installed); tests that needed `mellea` now skip without it; the Bob backend now refuses any runtime other than Mellea instead of silently producing Mellea code.
- The upstream fix (making `mellea` optional in `ai-atlas-nexus`) is not in this repository's control.

## Test status

With `mellea` installed: 914 passed, 1 skipped, and the same 2 `test_export_mcp.py` failures as before this work (stale test manifest with `def` in `entry_signature`, pip install and wheel build).

## Not done

- **Guardian with a real model.** No Granite Guardian model was reachable, so Guardian audit and enforce were only tested with a stubbed judge.
- **Real-model equivalence beyond weather.** The other three examples were compared with a fake model only; the real-model comparison covered 4 weather fixtures.
- **Smoke check for the skillrt compile.** Skipped (no Ollama). The 8-fixture run above stands in for it.
- **`strict` mode and small models.** `strict: true` requires a schema the host accepts in strict mode; the gateway used here accepted it, other hosts may not.
- **Resources.** An earlier attempt to build two full environments with CUDA `torch` was interrupted; the final environment used the CPU build and a low-priority install.
