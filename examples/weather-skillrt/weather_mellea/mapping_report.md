# Mapping Report — weather_mellea

## 1. Classification

The weather skill is a thin wrapper around wttr.in: the model only interprets the request, and all URL construction and fetching is deterministic Python.

- **Axis 1 — Reasoning Archetype**: D1 (Integration) — single-service wrapper, decomposition limited to intent classification.
- **Axis 2 — Pipeline Shape**: One-shot (one structured `m.instruct` call).
- **Axis 3 — Tool Involvement**: P2 (pipeline calls tools, deterministic) — LLM classifies intent; Python builds the curl URL from templates.
- **Axis 4 — Source Runtime**: agent_skills_std (score 3.5; next: openclaw 0.5). Signals: YAML frontmatter with `name`/`description` (strong), `.md` file (medium), single file (weak).
- **Axis 5 — Interaction Modality**: synchronous_oneshot (inferred, confidence 0.8).

Runtime target: `skillrt` (imports from `skillrt`, not `mellea`). No stubs or runtime-delegated dependencies, so no auto-mode recap applies.

## 2. Decomposition Summary

- Source: `spec.md`, 19 elements, coverage 1.0 (67/67 non-blank, non-heading lines).
- By tag: CLASSIFY 3, EXTRACT 1, TOOL_TEMPLATE 7, CONFIG 3, NO_DECOMPOSE 5.
- By category: C2 ×4, C6 ×7, C8 ×1, — ×7.

## 3. Element Mapping

### config.py
| Element | Lines | Tag | Cat | Symbol |
| --- | --- | --- | --- | --- |
| elem_003 | 4-5 | CONFIG | C8 | `REQUIRED_BINARIES` |
| elem_012 | 79-85 | CONFIG | — | `FORMAT_CODES` |
| elem_017 | 110 | CONFIG | — | `MAX_REQUESTS_PER_RUN` |

### pipeline.py
| Element | Lines | Tag | Cat | Symbol |
| --- | --- | --- | --- | --- |
| elem_002 | 3 | CLASSIFY | C2 | `run_pipeline` (IntentSchema.scope) |
| elem_006 | 14-20 | CLASSIFY | C2 | `run_pipeline` (IntentSchema.query_type) |
| elem_007 | 24-30 | CLASSIFY | C2 | `run_pipeline` (IntentSchema.scope; redirects in `config.py:OUT_OF_SCOPE_REDIRECTS`) |
| elem_008 | 34 | EXTRACT | C2 | `run_pipeline` (IntentSchema.location; `config.py:MISSING_LOCATION_MESSAGE`) |
| elem_001, 004, 005, 016, 018 | — | NO_DECOMPOSE | — | none |

### tools.py
| Element | Lines | Tag | Cat | Symbol |
| --- | --- | --- | --- | --- |
| elem_009 | 38-49 | TOOL_TEMPLATE | C6 | `build_current_url` |
| elem_010 | 53-62 | TOOL_TEMPLATE | C6 | `build_forecast_url` |
| elem_011 | 66-75 | TOOL_TEMPLATE | C6 | `build_format_url` |
| elem_013 | 89-93 | TOOL_TEMPLATE | C6 | `build_quick_url` |
| elem_014 | 95-99 | TOOL_TEMPLATE | C6 | `build_quick_url` |
| elem_015 | 101-105 | TOOL_TEMPLATE | C6 | `build_forecast_url` |
| elem_019 | 112 | TOOL_TEMPLATE | C6 | `normalize_location` |

## 4. Judgment Calls

No Step 2 LLM judgment calls were required. Design choices made while compiling: (a) elem_002, elem_006, elem_007 and elem_008 were folded into one `IntentSchema` call rather than separate `@generative` slots — one structured call is more reliable for a 3B model and avoids KB5 schema-priming across several slot response models; (b) elem_015 (weekend forecast) reuses the week forecast template since both are `format=v2`.

## 5. Removed During Audit

No elements removed during audit.

## 6. Provenance Appendix

### 7. Source file contributions
- `spec.md`: lines 1-6 (frontmatter), 10, 14-20, 24-30, 34, 38-49, 53-62, 66-75, 79-85, 89-105, 109-112.

### 8. Runtime-specific constructs not reproduced
- The `metadata.openclaw` block (emoji ☔) is cosmetic; only its `requires.bins: ["curl"]` is kept (as `REQUIRED_BINARIES`, and `curl` is used for fetching).
- The spec mentions Open-Meteo in its description, but gives no commands for it; only wttr.in is implemented.

### 9. Detected but not handled (deferred)
- `curl "wttr.in/<city>.png"` (PNG output): binary image data cannot flow through the text-only pipeline; `build_format_url` supports only `oneliner` and `json`.
- Arbitrary custom `format=` strings built from the format codes: only the spec's fixed templates are exposed.
