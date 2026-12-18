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
2. **Event contract.** Define the audit event schema (`gen_pre`, `gen_post`, `validation`, `tool_pre`, `tool_post`, `error`) from what `guardian.py` and `audit.py` read. Port both plugins to it. Mellea hooks become one adapter, `skillrt` the other.
   - Gate: existing `tests/.../plugins` pass unchanged under the Mellea adapter.
3. **Build `skillrt`.** OpenAI-compatible client (Ollama and vLLM), repair loop with failure feedback, JSON-schema output with Pydantic parsing, hook bus. Add `--runtime mellea|skillrt`, default `mellea`.
   - Gate: unit tests for every Tier 1 symbol in the contract.
4. **Equivalence gate.** Retarget the four examples. Run fixtures under both runtimes. Compare outputs and `audit_trail.jsonl` event sequences. No control may drop from AUTOMATED to PARTIAL or MANUAL.
5. **Compiler side.** Per-runtime grounding reference (replaces `mellea_api_ref.json`). Split lints into shared and per-runtime packs. Parameterise `MELLEA_PIN` and `test_pin_consistency`. Fork the `mellea-fy` prompts for `skillrt` and extend `test_prompt_template_parity`. Converge with `--repair-mode`.
6. **Remove the hard dependency.** Make `mellea[hooks]` an optional extra. Keep `ai-atlas-nexus`.
7. **Later, optional.** Pydantic AI or DSPy adapters on the same hook bus. DSPy over a Mellea backend is the cheapest test of fixture-driven optimisation.

## Risks

- **Semantic drift.** How `instruct` renders `grounding_context` and phrases repair feedback changes model output. Step 4 is the control. I did not read Mellea's source, so this is the largest unknown.
- **Small-model JSON reliability** (for example `granite4.1:3b`) depends on server structured-output support.
- **Certification validity.** README says classification is a static mapping not yet validated against ground truth.
- **Prompt maintenance.** Each runtime fork of the spec is upkeep.
- **Unverified.** I did not run compile or certify. I did not read the tech report PDF. Whether `PluginViolationError` is the only blocking path `--enforce` needs is unconfirmed.

## Out of scope for the spike

Agent-loop SDKs, constrained-decoding libraries, TypeScript emission, BAML, Open Agent Spec. Revisit after option B is justified.
