# Plan: running the skills compiler without the `mellea` library

Status: draft, spike (step 1) done. Written against fork `main` at `02a23aa`.
Companion: [RUNTIME_API_CONTRACT.md](RUNTIME_API_CONTRACT.md) (the spike output).

## Goal

Compiled skill packages and `certify` should run without importing `mellea`.
Mellea stays supported as one runtime among others.

## What depends on Mellea (verified in source)

| Area | Evidence | Coupling |
|---|---|---|
| Compiler source | Real `mellea` imports only in `plugins/guardian.py`, `plugins/audit.py`, `plugins/__init__.py`, `models.py` (`PluginViolationError`), `certification/pipeline.py` (`initialize_plugins`), `compile/grounding.py` (API reference scrape). | Narrow |
| Generated code | `weather_mellea`: `slots.py` 14 lines, `pipeline.py` 121 lines. Four examples use only `start_session`, `m.instruct`, `@generative`, `RepairTemplateStrategy`, `req`/`check`/`simple_validate`, `ModelOption.SYSTEM_PROMPT`. | Small surface |
| Compiler spec | About 2,840 lines in `.claude/commands/mellea-fy*.md`, mirrored to `.bob/skills` and `.pi/prompts`. Ten of 12 files mention Mellea. | Deep, prose |
| Lints | 19 lints in `compile/lints.py` (3,180 lines). About 9 are Mellea-specific by name (inferred). | Half |
| Certify | Guardian and audit are Mellea `Plugin` classes on generation, tool, validation and component hooks. `certify` runs the package in process. | Deepest |
| Neutral | Guardian model calls (AI Atlas Nexus), policy, risk mapping, fixtures, writers, `melleafy.json`, exporters (they only pin `mellea` via `MELLEA_PIN`). | None |

## Options

- **A. Shim runtime (chosen).** A small package, `skillrt`, mirrors only the Mellea API that compiled code uses, with its own hook bus. Generated-code imports, lints, Guardian, audit and export pins change. The `mellea-fy` spec barely changes.
- **B. Target-neutral IR plus one renderer per library.** Right design if several targets are wanted. Large rewrite of an LLM-written spec. Not needed to drop Mellea. Revisit after A ships.
- **C. Port directly to DSPy or Pydantic AI.** Not first. It still needs the hook bus for certification, and DSPy rewrites the prompts that were audited.

## Steps

1. **Spike.** Enumerate every Mellea symbol and keyword argument the compiled code and the spec use. Output is the contract. **Done.** See the contract doc.
2. **Event contract.** **Done on this branch.** `runtime/events.py` defines `LLMEvent`, `EventKind`, `ToolCall`, `BatchItem` and `Block`. `plugins/guardian.py` and `plugins/audit.py` are now runtime neutral (`GuardianPlugin.handle(event)`, `AuditTrail.handle(event)`). `plugins/mellea_adapter.py` is the only module that imports `mellea`. It converts payloads to events (`event_from_payload`), registers the hooks, and turns a `Block` into Mellea's `block(...)`.
   - Gate met: all 742 existing tests pass unchanged (same 2 unrelated `test_export_mcp.py` failures as before the change), plus 38 new tests. They include an import check with `mellea` blocked and a parity test that drives the same scenario through Mellea payloads and through hand-built events and compares the audit entries.
   - Not yet neutral: `certification/pipeline.py` still imports `PluginViolationError` and `initialize_plugins` from Mellea. That is runtime wiring and belongs with step 3 and step 5.
   - Known behaviour change: on a POST event with no model output, the paired validation id is now discarded before returning. It used to be left in the set. This only removes a leak.
3. **Build `skillrt`.** OpenAI-compatible client (Ollama and vLLM), repair loop with failure feedback, JSON-schema output with Pydantic parsing, hook bus. Add `--runtime mellea|skillrt`, default `mellea`.
   - Gate: unit tests for every Tier 1 symbol in the contract.
   - **Done on this branch.** `src/skillrt/` implements every Tier 1 symbol (session, `instruct`, `@generative`, sampling strategies, requirements, hook bus, Ollama and OpenAI transports). `mellea-skills run` and `certify` take `--runtime mellea|skillrt` (default `mellea`); `plugins/runtimes.py` picks the guardian, audit, start and package-import wiring per runtime, and `pipeline.py` no longer imports `mellea` at module level.
   - Gate met: parity tests against real Mellea through a fake Ollama server (identical request bodies and return values), a compiled example run with `mellea` blocked, and integration tests for `run --runtime skillrt` in disabled, audit and enforce modes. Full suite: 822 passed, plus the same 2 unrelated `test_export_mcp.py` failures.
   - Known gaps: Tier 2 features (`m.query`, `m.transform`, `m.chat`, `m.react`, tools, `return_sampling_results`) raise `NotImplementedError`; no server check or model pull at session start; `concurrency_budget` above 1 and streaming validation are unsupported; export targets still generate Mellea-only code (step 5/6).
4. **Equivalence gate.** Retarget the four examples. Run fixtures under both runtimes. Compare outputs and `audit_trail.jsonl` event sequences. No control may drop from AUTOMATED to PARTIAL or MANUAL.
   - **Done on this branch.** `tests/skillrt/test_equivalence_examples.py` runs every fixture of the four examples (26 fixtures) under both runtimes against a deterministic fake model server. Model requests, fixture results and (in audit mode) audit trails are identical. Control coverage is computed from the policy manifest and control mappings only, so it cannot depend on the runtime. See [STEP4_EQUIVALENCE_REPORT.md](STEP4_EQUIVALENCE_REPORT.md). Not covered: a real model, and enforce-mode blocking on the examples.
5. **Compiler side.** Per-runtime grounding reference (replaces `mellea_api_ref.json`). Split lints into shared and per-runtime packs. Parameterise `MELLEA_PIN` and `test_pin_consistency`. Fork the `mellea-fy` prompts for `skillrt` and extend `test_prompt_template_parity`. Converge with `--repair-mode`.
   - **Done on this branch, with one deviation.** `compile --runtime mellea|skillrt` (default `mellea`) writes `skillrt_api_ref.json` instead of the Mellea grounding files, lints with a per-runtime pack (`lints_for`), records the runtime in `intermediate/runtime_directive.json`, and parameterises the pins (`SKILLRT_PIN`, `pin_for`). `validate`, `run` and `certify` read the recorded runtime when `--runtime` is not given. `--repair-mode` carries the same runtime. **Deviation:** the `mellea-fy` prompts are not forked. A short overlay (`.claude/data/runtime_skillrt_directive.md`, filled from `skillrt.support`) is appended to the system prompt, because a 200 KB copy would drift from the Mellea originals. See [STEP5_COMPILER_REPORT.md](STEP5_COMPILER_REPORT.md). Not validated: a real compile with a code-writing model.
6. **Remove the hard dependency.** Make `mellea[hooks]` an optional extra. Keep `ai-atlas-nexus`.
   - **Done on this branch, with a caveat.** `mellea[hooks]` moved from `dependencies` to the `mellea` extra (the `tests` extra includes it). With `mellea` unimportable, every compiler module imports except `plugins/mellea_adapter.py`, and `run`/`certify`/`compile`/`validate`/`export` work with `--runtime skillrt`. Choosing the Mellea runtime without it installed fails with the install command. Export bundles for skillrt packages depend on `skillrt` and wire Guardian through it. **Caveat:** `ai-atlas-nexus` 2.0.0 declares an unpinned `mellea` requirement of its own, so a plain `pip install` still installs Mellea. See [STEP6_OPTIONAL_MELLEA_REPORT.md](STEP6_OPTIONAL_MELLEA_REPORT.md).
7. **Later, optional.** Pydantic AI or DSPy adapters on the same hook bus. DSPy over a Mellea backend is the cheapest test of fixture-driven optimisation.
   - **Done on this branch (both).** `skillrt.adapters.dspy_adapter.GovernedLM` and `skillrt.adapters.pydantic_ai_adapter.GovernedModel` emit the skillrt generation events, so Guardian (audit and enforce) and the audit trail govern DSPy and Pydantic AI programs unchanged. Optional extras `dspy` and `pydantic-ai`. A DSPy `BootstrapFewShot` run shows every optimiser call passes through the bus. Model calls only: no tool or module/agent events yet, and no real model or real optimisation gain tested. See [STEP7_FRAMEWORK_ADAPTERS_REPORT.md](STEP7_FRAMEWORK_ADAPTERS_REPORT.md).

## Risks

- **Semantic drift.** How `instruct` renders `grounding_context` and phrases repair feedback changes model output. Step 4 is the control. I did not read Mellea's source, so this is the largest unknown.
- **Small-model JSON reliability** (for example `granite4.1:3b`) depends on server structured-output support.
- **Certification validity.** README says classification is a static mapping not yet validated against ground truth.
- **Prompt maintenance.** Each runtime fork of the spec is upkeep.
- **Unverified.** I did not run compile or certify. I did not read the tech report PDF. Whether `PluginViolationError` is the only blocking path `--enforce` needs is unconfirmed.

## Out of scope for the spike

Agent-loop SDKs, constrained-decoding libraries, TypeScript emission, BAML, Open Agent Spec. Revisit after option B is justified.

## Follow-ups after step 7

Packaging skillrt as its own distribution, a real compile and real-model runs, and a real install without `mellea` are done on this branch; see [STEP8_FOLLOWUPS_REPORT.md](STEP8_FOLLOWUPS_REPORT.md). Still open: publishing `skillrt` to an index, `ai-atlas-nexus` making `mellea` optional upstream, and Guardian with a real Guardian model.
