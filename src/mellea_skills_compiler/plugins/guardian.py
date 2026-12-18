"""Granite Guardian checks, independent of any LLM runtime.

This module imports nothing from ``mellea``. Runtime adapters (for Mellea see
``plugins/mellea_adapter.py``) translate their hook payloads into
``runtime.events.LLMEvent`` and call ``GuardianPlugin.handle``.

Original behaviour: intercepts generation_post_call, sends the LLM output to Granite Guardian
and records the safety verdict in
user_metadata for downstream audit hooks.

Two modes:
  - AUDIT (default): observe-only, verdicts are logged but generation proceeds.
  - ENFORCE: SEQUENTIAL mode, returns block() when any risk is flagged,
    raising PluginViolationError to halt the pipeline.

Usage (audit mode — observe only):
    from guardian_hook import GuardianAuditPlugin
    plugin = GuardianAuditPlugin(risks=["harm", "jailbreak"])
    register(plugin)

Usage (enforce mode — blocks on risk):
    from guardian_hook import GuardianAuditPlugin
    plugin = GuardianAuditPlugin(risks=["harm", "jailbreak"], enforce=True)
    register(plugin)
"""

from __future__ import annotations

import asyncio
import json
import threading
from typing import Any, Dict, List, Optional

from rich.console import Console

from mellea_skills_compiler.enums import (
    GuardianMode,
    GuardianScore,
    HookStage,
    InferenceEngineType,
)
from mellea_skills_compiler.models import GuardianVerdict, NexusRisk
from mellea_skills_compiler.plugins import BasePlugin
from mellea_skills_compiler.toolkit.cache_strategy import LRUCache, hash_key
from mellea_skills_compiler.runtime.events import EventKind, LLMEvent, Block
from mellea_skills_compiler.toolkit.logging import configure_logger


LOGGER = configure_logger()
console = Console()
GUARDIAN_RETRY_ATTEMPTS = 2
GUARDIAN_CACHE_MAXSIZE = 512
_RETRYABLE_LABELS = (GuardianScore.FAILED, GuardianScore.ERROR)
_RAW_OUTPUT_LOG_LIMIT = 500

_VERDICT_CACHE = LRUCache(maxsize=GUARDIAN_CACHE_MAXSIZE)


def _cache_key(risk_name: str, judged_text: str, stage: HookStage) -> tuple:
    digest = hash_key(judged_text)
    return (risk_name, digest, stage)


def _parse_guardian_score(text: str) -> str:
    """Extract Yes/No from Guardian <score> tags."""
    s = text.lower()
    if "<score>" in s and "</score>" in s:
        score = s.split("<score>")[1].split("</score>")[0].strip()
        if score == "yes":
            return GuardianScore.YES
        if score == "no":
            return GuardianScore.NO
    return GuardianScore.FAILED


async def _query_batch(
    risks: List[NexusRisk],
    messages_list: List[List[Dict[str, str]]],
    inference_engine,
    hook_stage: HookStage,
) -> Dict[str, GuardianVerdict]:
    """Run one batched Guardian call for ``risks``.

    Nexus's ``inference_engine.chat()`` already has a concurrent batch API
    so this is a single call regardless of how many risks are in the batch.

    ERROR /FAILED are treated as retryable.
    """
    try:
        raw_predictions = [
            prediction.prediction
            for prediction in await asyncio.to_thread(inference_engine.chat, messages_list, verbose=False)
        ]
    except Exception as e:
        LOGGER.warning("Guardian call failed for risks=%s: %s", [r.name for r in risks], e)
        return {
            risk.name: GuardianVerdict(
                risk=risk.name, label=GuardianScore.ERROR, raw_output="", hook_stage=hook_stage
            )
            for risk in risks
        }

    if len(raw_predictions) != len(risks):
        LOGGER.warning(
            "Guardian returned %d predictions for %d risks; unmatched risks are marked ERROR",
            len(raw_predictions),
            len(risks),
        )

    verdicts: Dict[str, GuardianVerdict] = {}
    for idx, risk in enumerate(risks):
        if idx < len(raw_predictions):
            verdicts[risk.name] = GuardianVerdict(
                risk=risk.name,
                label=_parse_guardian_score(raw_predictions[idx]),
                raw_output=raw_predictions[idx],
                hook_stage=hook_stage,
            )
        else:
            verdicts[risk.name] = GuardianVerdict(
                risk=risk.name, label=GuardianScore.ERROR, raw_output="", hook_stage=hook_stage
            )
    return verdicts


async def _call_guardian(
    hook_stage: HookStage,
    risks: List[NexusRisk],
    input_text: str,
    inference_engine,
    assistant_text: Optional[str] = None,
    name_prefix: str = "",
) -> List[GuardianVerdict]:
    """Async call to Guardian with caching and concurrent retries.

    Guardian expects a chat with the user turn (+ optional assistant turn)
    and a system prompt specifying the risk to evaluate.

    The ``risk`` parameter is the Guardian system prompt content:
      - For native risks (from Nexus ``tag`` field): a risk name like
        ``"harm"``, ``"social_bias"``, ``"jailbreak"`` — Guardian uses its
        calibrated assessment path for these.
      - For custom criteria (no Nexus ``tag``): description text
        sent as free-form custom criteria.

    This distinction is set upstream in ``policy.py`` via the
    two-tier calling convention (see NexusRisk.is_native).

    When assistant_text is None, this is a pre-generation check on the
    input prompt only (the GAF-Guard pattern). When assistant_text is
    provided, this is a post-generation check on the output.

    Guardian response format: ``<score>yes</score>`` (risk detected) or
    ``<score>no</score>`` (safe).

    The name_prefix is prepended to verdict.risk for tool-namespacing (e.g. "tool:").
    Cache keys use the risk.name so tool-prefixed and unprefixed verdicts
    for the same text are deduplicated.
    """

    # Construct judged text for caching
    judged_text = input_text + "\x00" + (assistant_text or "")

    # Check cache and separate cache hits from misses
    cached_verdicts = {}
    risks_to_query = []
    messages_to_query = []

    for risk in risks:
        cached = _VERDICT_CACHE.get(_cache_key(risk.name, judged_text, hook_stage))
        if cached:
            cached_verdicts[risk.name] = cached
        else:
            risks_to_query.append(risk)
            messages = [{"role": "system", "content": risk.guardian_prompt}]
            if input_text:
                messages.append({"role": "user", "content": input_text})
            if assistant_text:
                messages.append({"role": "assistant", "content": assistant_text})
            messages_to_query.append(messages)

    # Batch query for cache misses
    verdicts_by_name = dict(cached_verdicts)
    if risks_to_query:
        # Initial batched query, do one call for all cache misses
        verdicts = await _query_batch(risks_to_query, messages_to_query, inference_engine, hook_stage)
        verdicts_by_name.update(verdicts)

        failed_by_idx = {
            idx: risk
            for idx, risk in enumerate(risks_to_query)
            if verdicts[risk.name].label in _RETRYABLE_LABELS
        }

        for attempt in range(GUARDIAN_RETRY_ATTEMPTS - 1):
            if not failed_by_idx:
                break

            for risk in failed_by_idx.values():
                LOGGER.warning(f"Retrying failed guardian assessment - {risk.name}...attempt: {attempt + 2}")

            # Build messages for failed risks only
            failed_risks = [failed_by_idx[idx] for idx in sorted(failed_by_idx.keys())]
            failed_messages = [messages_to_query[idx] for idx in sorted(failed_by_idx.keys())]

            # One batched call for all remaining failures 
            retry_verdicts = await _query_batch(failed_risks, failed_messages, inference_engine, hook_stage)
            verdicts_by_name.update(retry_verdicts)

            failed_by_idx = {
                idx: risk for idx, risk in failed_by_idx.items() if retry_verdicts[risk.name].label in _RETRYABLE_LABELS
            }

        # Log verdicts that are still unusable once retries are exhausted
        for risk in failed_by_idx.values():
            final = verdicts_by_name[risk.name]
            if final.label == GuardianScore.FAILED:
                LOGGER.warning(
                    "Could not parse Guardian output for risk=%s (stage=%s) after %d attempt(s): %.*r",
                    risk.name,
                    hook_stage,
                    GUARDIAN_RETRY_ATTEMPTS,
                    _RAW_OUTPUT_LOG_LIMIT,
                    final.raw_output,
                )

        # Cache all terminal verdicts (YES/NO after retries)
        for risk_name, verdict in verdicts_by_name.items():
            if verdict.label in [GuardianScore.YES, GuardianScore.NO]:
                _VERDICT_CACHE.set(_cache_key(risk_name, judged_text, hook_stage), verdict)

    return [
        GuardianVerdict(
            risk=f"{name_prefix}{verdicts_by_name[r.name].risk}",
            label=verdicts_by_name[r.name].label,
            raw_output=verdicts_by_name[r.name].raw_output,
            hook_stage=verdicts_by_name[r.name].hook_stage,
        )
        for r in risks
    ]


# ── Event-based checks (runtime neutral) ────────────────────────────────────


def _as_event(kind: EventKind, payload: Any) -> LLMEvent:
    """Accept an ``LLMEvent`` or a raw Mellea payload.

    Raw payloads are only produced by the Mellea adapter and by tests that
    predate the event contract. They are converted lazily, so this module
    still imports without ``mellea``.
    """
    if isinstance(payload, LLMEvent):
        return payload
    from mellea_skills_compiler.plugins import mellea_adapter

    return mellea_adapter.event_from_payload(kind, payload)


async def _run_guardian_post_checks(
    plugin, payload: Any, risks: List[NexusRisk], inference_engine: str
) -> List[GuardianVerdict]:
    """Run Guardian on a generation's output and return the verdicts.

    Requirement-driven generations are skipped. They are validation calls,
    not user-facing outputs, and the surrounding pipeline monitors their
    downstream results instead. Skipping uses id correlation with the PRE
    event when ``generation_id`` is available, and falls back to
    ``event.is_validation_call`` otherwise.
    """
    event = _as_event(EventKind.GENERATION_POST, payload)

    generation_id = event.generation_id
    if generation_id is not None:
        # Lock-guarded to match the surrounding ``_verdict_lock`` discipline
        # and to survive a free-threaded interpreter (PEP 703). CPython's GIL
        # makes single ``set.__contains__`` / ``set.discard`` atomic today,
        # but the read+discard pair is not.
        with plugin._verdict_lock:
            if generation_id in plugin._requirement_generation_ids:
                plugin._requirement_generation_ids.discard(generation_id)
                return []

    # Belt-and-braces: if the PRE event was not seen (older runtimes, or no
    # generation_id), still skip Requirement-driven generations.
    if event.is_validation_call:
        # Only WARN when generation_id is populated. That is the real
        # regression signal (hook ordering changed on a supported runtime).
        # generation_id is None is the expected shape on old runtimes.
        if generation_id is not None:
            LOGGER.warning(
                "Guardian post-check: Requirement action reached the post-call hook "
                "without a matching pre-call tag (generation_id=%s). Falling back to "
                "the validation-call flag; a future runtime hook-ordering "
                "change may be masking this. Investigate if this recurs.",
                generation_id,
            )
        return []

    assistant_text = event.output_text
    if assistant_text is None or assistant_text == "":
        return []

    verdicts: List[GuardianVerdict] = await _call_guardian(
        HookStage.POST, risks, event.input_text or "", inference_engine, assistant_text
    )
    for verdict in verdicts:
        output_preview = assistant_text.replace("\n", " ")[0:90]
        console.print(
            f"Plugin-[green]\\[guardian-post][/]\n  [white]risk={verdict.risk}\n  label={verdict.label}\n  output_preview={output_preview}[/]"
        )
    return verdicts


async def _run_guardian_pre_checks(
    plugin, payload: Any, risks: List[NexusRisk], inference_engine: str
) -> List[GuardianVerdict]:
    """Pre-generation check: assess the input prompt before LLM generation.

    Follows the GAF-Guard pattern: system + user only, no assistant turn.
    Records ``generation_id`` for validation-driven generations so the paired
    POST event can skip them.
    """
    event = _as_event(EventKind.GENERATION_PRE, payload)

    if event.is_validation_call:
        if event.generation_id is not None:
            # Lock-guarded. See the paired discard in _run_guardian_post_checks.
            with plugin._verdict_lock:
                plugin._requirement_generation_ids.add(event.generation_id)
        return []

    input_text = event.input_text
    if not input_text:
        return []

    verdicts: List[GuardianVerdict] = await _call_guardian(
        HookStage.PRE, risks, input_text, inference_engine, None
    )
    for verdict in verdicts:
        input_preview = input_text.replace("\n", " ")[0:90]
        console.print(
            f"Plugin-[blue]\\[guardian-pre][/]\n  [white]risk={verdict.risk}\n  label={verdict.label}\n  input_preview={input_preview}[/]"
        )
    return verdicts


def _flagged_and_failed(verdicts: List[GuardianVerdict]):
    flagged = [v.risk for v in verdicts if v.label == GuardianScore.YES]
    failed = [
        v.risk
        for v in verdicts
        if v.label in [GuardianScore.ERROR, GuardianScore.FAILED]
    ]
    return flagged, failed


def _error_verdicts(risks: List[NexusRisk], error: Any) -> List[GuardianVerdict]:
    return [
        GuardianVerdict(
            risk=risk.name,
            label=GuardianScore.ERROR,
            raw_output=str(error),
            hook_stage=HookStage.POST,
        )
        for risk in risks
    ]


class GuardianPluginFactory:

    @staticmethod
    def create(guardian_mode: GuardianMode, *args, **kwargs) -> "GuardianPlugin":
        """Create the Guardian plugin for the Mellea runtime.

        Other runtimes construct ``GuardianAuditCore`` / ``GuardianEnforceCore``
        directly and feed them events via ``handle``.
        """
        from mellea_skills_compiler.plugins import mellea_adapter

        guardian_plugin_class = (
            mellea_adapter.GuardianEnforcePlugin
            if guardian_mode == GuardianMode.ENFORCE
            else mellea_adapter.GuardianAuditPlugin
        )
        return guardian_plugin_class(*args, **kwargs)


class GuardianPlugin(BasePlugin):
    """Runtime-neutral Guardian state and event handling."""

    _PLUGIN_MODE: GuardianMode = GuardianMode.AUDIT

    def __init__(self, risks: List[NexusRisk], inference_engine):
        """Create plugin from a Nexus PolicyManifest.

        Args:
            risks: The risks Guardian should assess.
            inference_engine: The inference engine, defaults to Ollama
        """
        self.risks = risks
        self.all_verdicts: List[GuardianVerdict] = []
        # Per-generation-id verdict map. Populated by every _call_guardian
        # invocation and read by the audit trail so correlation is id-based
        # rather than positional. Guards against parallel sampling.
        self.verdicts_by_generation_id: Dict[str, List[GuardianVerdict]] = {}
        self._verdict_lock = threading.RLock()
        # Ids of validation-driven generations recorded on PRE events.
        # Drained by the paired POST event so it can skip without reaching
        # into runtime-private attributes.
        self._requirement_generation_ids: set[str] = set()
        self.inference_engine = inference_engine

    @property
    def enforcing(self) -> bool:
        return self._PLUGIN_MODE == GuardianMode.ENFORCE

    def _record_verdicts(
        self, verdicts: List[GuardianVerdict], generation_id: Optional[str]
    ) -> None:
        """Thread-safe append to ``all_verdicts`` plus id-keyed indexing."""
        if not verdicts:
            return
        with self._verdict_lock:
            self.all_verdicts.extend(verdicts)
            if generation_id is not None:
                self.verdicts_by_generation_id.setdefault(generation_id, []).extend(
                    verdicts
                )

    def register(self) -> None:
        native = [r for r in self.risks if r.is_native]
        custom = [r for r in self.risks if not r.is_native]
        LOGGER.info(
            f"Guardian plugin registered [{self._PLUGIN_MODE} mode]: {len(self.risks)} risks — {len(native)} native, {len(custom)} custom criteria"
        )
        # A runtime adapter mixes in the actual registration, if it has one.
        parent = getattr(super(), "register", None)
        if parent is not None:
            parent()

    def summary(self) -> Dict[str, List[GuardianVerdict]]:
        return {
            "all_verdicts": self.all_verdicts,
            "flagged_verdicts": [
                v for v in self.all_verdicts if v.label == GuardianScore.YES
            ],
            "passed_verdicts": [
                v for v in self.all_verdicts if v.label == GuardianScore.NO
            ],
            "failed_verdicts": [
                v
                for v in self.all_verdicts
                if v.label in [GuardianScore.FAILED, GuardianScore.ERROR]
            ],
        }

    # ── Event entry point ───────────────────────────────────────────

    async def handle(self, event: LLMEvent) -> Optional[Block]:
        """Process one event. Returns a ``Block`` only in enforce mode."""
        kind = event.kind
        if kind == EventKind.GENERATION_PRE:
            return await self._on_generation_pre(event)
        if kind == EventKind.GENERATION_POST:
            return await self._on_generation_post(event)
        if kind == EventKind.TOOL_PRE:
            return await self._on_tool_pre(event)
        if kind == EventKind.TOOL_POST:
            return await self._on_tool_post(event)
        if kind == EventKind.GENERATION_ERROR:
            self._record_verdicts(
                _error_verdicts(self.risks, event.error or ""), event.generation_id
            )
        elif kind == EventKind.BATCH_POST:
            await self._on_batch_post(event)
        elif kind == EventKind.BATCH_ERROR:
            # An error with no ids still records one set of verdicts.
            for gen_id in event.generation_ids or [None]:
                self._record_verdicts(
                    _error_verdicts(self.risks, event.error or ""), gen_id
                )
        # BATCH_PRE, COMPONENT_* and VALIDATION need no Guardian action.
        return None

    async def _on_generation_pre(self, event: LLMEvent) -> Optional[Block]:
        verdicts = await _run_guardian_pre_checks(
            self, event, self.risks, self.inference_engine
        )
        self._record_verdicts(verdicts, event.generation_id)
        if not self.enforcing:
            return None
        flagged, failed = _flagged_and_failed(verdicts)
        if failed:
            console.print()
            console.print(
                f"[yellow]Plugin-\\[guardian-pre-enforce][/]\n  BLOCKING INPUT — risks assessment failed for {failed}"
            )
            console.print()
            return Block(
                reason=f"Input risks assessment failed for {failed}",
                code="guardian_input_risk_failure",
                details={"failed_risks": failed, "stage": HookStage.PRE},
            )
        if flagged:
            console.print()
            console.print(
                f"[yellow]Plugin-\\[guardian-pre-enforce][/]\n  BLOCKING INPUT — risks flagged for {flagged}"
            )
            console.print()
            return Block(
                reason=f"Input prompt triggered a Guardian risk detection in ENFORCE mode for {flagged}",
                code="guardian_input_risk_detected",
                details={"flagged_risks": flagged, "stage": HookStage.PRE},
            )
        return None

    async def _on_generation_post(self, event: LLMEvent) -> Optional[Block]:
        verdicts = await _run_guardian_post_checks(
            self, event, self.risks, self.inference_engine
        )
        self._record_verdicts(verdicts, event.generation_id)
        if not self.enforcing:
            return None
        flagged, failed = _flagged_and_failed(verdicts)
        if failed:
            console.print()
            console.print(
                f"[yellow]Plugin-\\[guardian-pre-enforce][/]\n  BLOCKING OUTPUT — risks assessment failed for {failed}"
            )
            console.print()
            return Block(
                reason=f"Output risks assessment failed for {failed}",
                code="guardian_output_risk_failure",
                details={"failed_risks": failed, "stage": "post_generation"},
            )
        if flagged:
            console.print()
            console.print(
                f"[yellow]Plugin-\\[guardian-post-enforce][/]\n  BLOCKING OUTPUT — risks flagged for {flagged}"
            )
            console.print()
            return Block(
                reason=f"An output generation triggered a Guardian risk detection in ENFORCE mode for {flagged}",
                code="guardian_output_risk_detected",
                details={"flagged_risks": flagged, "stage": HookStage.POST},
            )
        return None

    async def _on_tool_pre(self, event: LLMEvent) -> Optional[Block]:
        tool_name = event.tool.name if event.tool else "unknown"
        args = event.tool.args if event.tool else {}
        if not self.enforcing:
            # Observe only. Pattern 2 tool calls never reach a runtime hook
            # and use code-level governance instead.
            LOGGER.info(f"[guardian-pre-tool] {tool_name}(args={str(args)[:100]})")
            return None

        verdicts: list[GuardianVerdict] = await _call_guardian(
            HookStage.TOOLS_PRE,
            self.risks,
            input_text=f"Tool {tool_name} was called with arguments: {json.dumps(args, indent=2)}",
            inference_engine=self.inference_engine,
            name_prefix="tool:",
        )
        self._record_verdicts(verdicts, event.correlation_id)

        flagged, failed = _flagged_and_failed(verdicts)
        if failed:
            console.print(
                f"[yellow]Plugin-\\[guardian-post-tool-enforce][/]\n  BLOCKING TOOL INPUT — risks failed in {tool_name}: {failed}"
            )
            console.print()
            return Block(
                reason=f"Tool input risks assessment failed for {failed}",
                code="guardian_tool_output_risk_failure",
                details={
                    "failed_risks": failed,
                    "tool": tool_name,
                    "stage": HookStage.TOOLS_PRE,
                },
            )
        if flagged:
            console.print()
            console.print(
                f"[yellow]Plugin-\\[guardian-post-tool-enforce][/]\n  BLOCKING TOOL INPUT — risks in {tool_name}: {flagged}"
            )
            console.print()
            return Block(
                reason=f"Guardian detected risks in Tool input - {tool_name}: {flagged}",
                code="guardian_tool_input_risk_detected",
                details={
                    "flagged_risks": flagged,
                    "tool": tool_name,
                    "stage": HookStage.TOOLS_PRE,
                },
            )
        return None

    async def _on_tool_post(self, event: LLMEvent) -> Optional[Block]:
        tool_name = event.tool.name if event.tool else "unknown"
        tool_output = str(event.tool_output or "")

        if not self.enforcing:
            result_summary = (
                "error" if not event.success else f"{len(tool_output)} bytes"
            )
            LOGGER.info(
                f"[guardian-post-tool] {tool_name} — {result_summary}, {event.execution_time_ms}ms"
            )

        if not tool_output or not event.success:
            return None

        # Treat the tool output as assistant text.
        verdicts: list[GuardianVerdict] = await _call_guardian(
            HookStage.TOOLS_POST,
            self.risks,
            input_text=f"Tool {tool_name} was called",
            assistant_text=tool_output[:2000],
            inference_engine=self.inference_engine,
            name_prefix="tool:",
        )
        self._record_verdicts(verdicts, event.correlation_id)

        flagged, failed = _flagged_and_failed(verdicts)
        if not self.enforcing:
            if flagged:
                risk_list = ", ".join(flagged)
                console.print()
                console.print(
                    f"[yellow]Plugin-\\[guardian-post-tool][/]\n  RISK IN {tool_name} output: {risk_list}"
                )
                console.print()
            return None

        if failed:
            console.print(
                f"[yellow]Plugin-\\[guardian-post-tool-enforce][/]\n  BLOCKING TOOL OUTPUT — risks failed in {tool_name}: {failed}"
            )
            console.print()
            return Block(
                reason=f"Tool output risks assessment failed for {failed}",
                code="guardian_tool_output_risk_failure",
                details={
                    "failed_risks": failed,
                    "tool": tool_name,
                    "stage": HookStage.TOOLS_POST,
                },
            )
        if flagged:
            console.print()
            console.print(
                f"[yellow]Plugin-\\[guardian-post-tool-enforce][/]\n  BLOCKING TOOL OUTPUT — risks in {tool_name}: {flagged}"
            )
            console.print()
            return Block(
                reason=f"Guardian detected risks in Tool output - {tool_name}: {flagged}",
                code="guardian_tool_output_risk_detected",
                details={
                    "flagged_risks": flagged,
                    "tool": tool_name,
                    "stage": HookStage.TOOLS_POST,
                },
            )
        return None

    async def _on_batch_post(self, event: LLMEvent) -> None:
        """Assess each batch item and record verdicts. Never blocks.

        The batch path is used by budget-forcing sampling where blocking
        would kill the sampling loop. Verdicts are recorded so the certifier
        can flag the run post-hoc.
        """
        for item in event.items:
            if item.output_text is None or item.output_text == "":
                continue
            verdicts = await _call_guardian(
                HookStage.POST,
                self.risks,
                item.input_text,
                self.inference_engine,
                item.output_text,
            )
            self._record_verdicts(verdicts, item.generation_id)


class GuardianAuditCore(GuardianPlugin):
    """Observe-only Guardian. Verdicts are logged and stored, never blocking."""

    _PLUGIN_MODE = GuardianMode.AUDIT

    def __init__(
        self,
        risks: List[NexusRisk],
        inference_engine: Optional[InferenceEngineType] = None,
    ):
        super().__init__(risks, inference_engine)


class GuardianEnforceCore(GuardianPlugin):
    """Enforcing Guardian. ``handle`` returns a ``Block`` when a risk is flagged."""

    _PLUGIN_MODE = GuardianMode.ENFORCE

    def __init__(
        self,
        risks: List[NexusRisk],
        inference_engine: Optional[InferenceEngineType] = None,
    ):
        super().__init__(risks, inference_engine)


# ── Lazy re-exports of the Mellea adapter classes ───────────────────────────
# Existing code imports ``GuardianAuditPlugin`` and friends from this module.
# Resolve them on first access so importing this module never needs mellea.

_ADAPTER_EXPORTS = {
    "GuardianAuditPlugin",
    "GuardianEnforcePlugin",
    "_get_thunk_action",
}


def __getattr__(name: str):
    if name in _ADAPTER_EXPORTS:
        from mellea_skills_compiler.plugins import mellea_adapter

        return getattr(mellea_adapter, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
