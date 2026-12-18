"""Weather pipeline (P2): LLM classifies intent, Python builds and runs the wttr.in call."""

import logging

from pydantic import BaseModel
from skillrt import start_session
from skillrt.backends.model_options import ModelOption
from skillrt.stdlib.sampling import RepairTemplateStrategy

from .config import (
    BACKEND,
    FORMAT_OPTION_SUFFIXES,
    INTENT_INSTRUCTIONS,
    INTENT_SYSTEM_PROMPT,
    LOOP_BUDGET,
    MAX_REQUESTS_PER_RUN,
    MISSING_LOCATION_MESSAGE,
    MODEL_ID,
    OUT_OF_SCOPE_REDIRECTS,
)
from .schemas import IntentSchema, WeatherResult
from .tools import WttrFetchError, build_format_url, build_url, clean_location, fetch_wttr

logger = logging.getLogger(__name__)

INTENT_PROMPT = INTENT_INSTRUCTIONS + "\n\nUser request:\n{{ user_query }}"
DEFAULT_FORMAT = "default"


def _parse_instruct_result(thunk, model_class: type[BaseModel]):
    """Parse m.instruct(format=Model) result."""
    return model_class.model_validate_json(thunk.value)


def _safe_parse_with_fallback(thunk, model_class: type[BaseModel], **fallback_kwargs):
    """Parse with fallback — returns a default model on parse failure."""
    try:
        return model_class.model_validate_json(thunk.value)
    except Exception:
        logger.warning("Could not parse model output as %s; using fallback", model_class.__name__)
        return model_class(**fallback_kwargs)


def _classify_intent(user_query: str) -> IntentSchema:
    """Single structured intent call (scope, query kind, location)."""
    with start_session(BACKEND, MODEL_ID) as m:
        intent_thunk = m.instruct(
            INTENT_PROMPT,
            user_variables={"user_query": str(user_query)},
            model_options={ModelOption.SYSTEM_PROMPT: INTENT_SYSTEM_PROMPT},
            format=IntentSchema,
            strategy=RepairTemplateStrategy(loop_budget=LOOP_BUDGET),
        )
    return _safe_parse_with_fallback(
        intent_thunk,
        IntentSchema,
        scope="in_scope",
        query_type="current_conditions",
        location=None,
    )


def run_pipeline(user_query: str, output_format: str = DEFAULT_FORMAT) -> WeatherResult:
    """Answer a weather question via wttr.in.

    Args:
        user_query: Natural-language weather request (must name a city, region or airport code).
        output_format: 'default' (intent-driven template), 'oneliner' or 'json'.
    """
    if output_format != DEFAULT_FORMAT and output_format not in FORMAT_OPTION_SUFFIXES:
        allowed = ", ".join([DEFAULT_FORMAT, *FORMAT_OPTION_SUFFIXES])
        return WeatherResult(
            status="invalid_format",
            message=f"Unsupported output_format {output_format!r}; choose one of: {allowed}.",
        )

    if not user_query.strip():
        return WeatherResult(status="missing_location", message=MISSING_LOCATION_MESSAGE)

    intent = _classify_intent(user_query)

    if intent.scope != "in_scope":
        return WeatherResult(
            status="out_of_scope",
            message=OUT_OF_SCOPE_REDIRECTS.get(
                intent.scope, "This request is out of scope for the weather skill."
            ),
            query_type=intent.query_type,
        )

    location = clean_location(intent.location or "")
    if not location:
        return WeatherResult(
            status="missing_location",
            message=MISSING_LOCATION_MESSAGE,
            query_type=intent.query_type,
        )

    if output_format == DEFAULT_FORMAT:
        url = build_url(intent.query_type, location)
    else:
        url = build_format_url(location, output_format)

    outputs = []
    try:
        for target in [url][:MAX_REQUESTS_PER_RUN]:
            outputs.append(fetch_wttr(target))
    except WttrFetchError as exc:
        return WeatherResult(
            status="fetch_error",
            message=f"Could not fetch weather: {exc}",
            query_type=intent.query_type,
            location=location,
            url=url,
        )

    text = "\n".join(outputs)
    return WeatherResult(
        status="ok",
        message=f"Weather for {location} ({intent.query_type}).",
        query_type=intent.query_type,
        location=location,
        url=url,
        output=text,
    )
