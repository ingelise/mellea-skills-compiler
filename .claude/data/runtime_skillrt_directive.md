RUNTIME DIRECTIVE: compile for skillrt, not Mellea.

This package will run on `skillrt`, a small runtime with Mellea-compatible call shapes. The step files above are written for Mellea. Apply these substitutions everywhere they apply, and where this directive disagrees with a step file, this directive wins.

1. Imports. Import from `skillrt`, never from `mellea`. Sub-module paths are the same:
   - `from skillrt import start_session, generative`
   - `from skillrt.backends.model_options import ModelOption`
   - `from skillrt.stdlib.requirements import req, check, simple_validate`
   - `from skillrt.stdlib.sampling import RepairTemplateStrategy, RejectionSamplingStrategy`
   Any other `skillrt.*` path is not part of the contract.
2. Grounding. The only API reference is `intermediate/{api_ref}` (already written, read-only). There is no `mellea_api_ref.json` and no `mellea_doc_index.json`; skip the Mellea doc-index step and do not look for Mellea documentation. Use only symbols and signatures listed in `{api_ref}`; its `unsupported` section lists what skillrt rejects.
3. Dependency pin. In the generated `pyproject.toml`, depend on `{pin}` instead of the Mellea pin. Keep the `_mellea` package directory suffix and the `melleafy.json` manifest name; they are format names, not dependencies.
4. Supported call shapes:
   - `with start_session(BACKEND, MODEL_ID) as m:`
   - `m.instruct(description, requirements=..., grounding_context=..., format=..., model_options=..., strategy=..., prefix=..., user_variables=..., icl_examples=...)`, then `.value` on the result
   - `@generative` slots called as `slot(m, name=value)`
   - `RepairTemplateStrategy(loop_budget=N)` and `RejectionSamplingStrategy(loop_budget=N)`
   - `req`, `check`, `simple_validate`
5. Not available. Do not generate any of these; skillrt raises or has no such attribute:
   - session methods: {unsupported_session_methods}
   - `instruct(...)` keyword arguments: {unsupported_instruct_kwargs}
   - `@generative` call keyword arguments: {unsupported_generative_kwargs}
   - tool calling, `m.react`, context compaction, Mellea plugins, hooks and telemetry modules
   When the spec needs one of these, implement it as ordinary Python (a function in `tools.py` called from `pipeline.py`) or, if that is not possible, record it as unsupported in `mapping_report.md`. Do not invent an equivalent API.
6. Validation. Requirements validated with `simple_validate` run in Python and cost no model call. Requirements given as plain text are judged by one extra model call each; prefer `simple_validate` where a check is deterministic.
7. The post-compile lints for this runtime reject `mellea` imports, unknown `skillrt.*` module paths, and the unsupported calls above.
