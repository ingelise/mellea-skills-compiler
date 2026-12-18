"""wttr.in tool templates (C6, real_impl).

Deterministic URL construction plus a single allowlisted ``curl`` fetch. No LLM
involvement: the pipeline classifies intent, then calls these functions.
"""

import re
import shutil
import subprocess
from urllib.parse import quote_plus, urlparse

from .config import (
    ALLOWED_DOMAINS,
    FORMAT_OPTION_SUFFIXES,
    HTTP_TIMEOUT_SECONDS,
    WTTR_BASE_URL,
    WTTR_QUERY_SUFFIXES,
)

CURRENT_KINDS = ("current_summary", "current_detailed")
QUICK_KINDS = ("current_conditions", "rain")
FORECAST_KINDS = ("forecast_3day", "forecast_week", "forecast_tomorrow", "forecast_day_after")


class WttrFetchError(RuntimeError):
    """Raised when the wttr.in request cannot be completed."""


def clean_location(location: str) -> str:
    """Trim whitespace and stray punctuation from a city, region or airport code."""
    collapsed = re.sub(r"\s+", " ", location or "").strip()
    return collapsed.strip(" .,;:!?\"'")


def normalize_location(location: str) -> str:
    """URL-encode a location for wttr.in ("New York" -> "New+York", "ORD" -> "ORD")."""
    cleaned = clean_location(location)
    if not cleaned:
        raise ValueError("location must not be empty")
    return quote_plus(cleaned)


def _url(location: str, suffix: str) -> str:
    return f"{WTTR_BASE_URL}/{normalize_location(location)}{suffix}"


def build_current_url(location: str, detailed: bool = False) -> str:
    """Current weather: one-line summary (format=3) or detailed conditions (?0)."""
    kind = "current_detailed" if detailed else "current_summary"
    return _url(location, WTTR_QUERY_SUFFIXES[kind])


def build_quick_url(location: str, kind: str) -> str:
    """Quick-response templates: 'current_conditions' and 'rain'."""
    if kind not in QUICK_KINDS:
        raise ValueError(f"unsupported quick-response kind: {kind!r}")
    return _url(location, WTTR_QUERY_SUFFIXES[kind])


def build_forecast_url(location: str, kind: str) -> str:
    """Forecast templates: 3-day default, week/weekend (format=v2), day offsets 1 and 2."""
    if kind not in FORECAST_KINDS:
        raise ValueError(f"unsupported forecast kind: {kind!r}")
    return _url(location, WTTR_QUERY_SUFFIXES[kind])


def build_format_url(location: str, option: str) -> str:
    """Format-option templates: 'oneliner' or 'json'. PNG is binary and unsupported."""
    if option not in FORMAT_OPTION_SUFFIXES:
        raise ValueError(f"unsupported output format: {option!r}")
    return _url(location, FORMAT_OPTION_SUFFIXES[option])


def build_url(query_type: str, location: str) -> str:
    """Dispatch a classified query type to the matching URL template."""
    if query_type in CURRENT_KINDS:
        return build_current_url(location, detailed=(query_type == "current_detailed"))
    if query_type in QUICK_KINDS:
        return build_quick_url(location, query_type)
    if query_type in FORECAST_KINDS:
        return build_forecast_url(location, query_type)
    raise ValueError(f"unsupported query type: {query_type!r}")


def fetch_wttr(url: str) -> str:
    """Fetch a wttr.in URL with curl (no shell), domain allowlist and timeout."""
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_DOMAINS:
        raise WttrFetchError(f"URL not permitted by allowlist: {url}")
    curl = shutil.which("curl")
    if curl is None:
        raise WttrFetchError("the 'curl' binary is not available on PATH")
    try:
        proc = subprocess.run(
            [curl, "-s", "-S", "-f", "-g", "--max-time", str(HTTP_TIMEOUT_SECONDS), url],
            capture_output=True,
            text=True,
            timeout=HTTP_TIMEOUT_SECONDS + 5,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise WttrFetchError(f"request timed out after {HTTP_TIMEOUT_SECONDS}s") from exc
    if proc.returncode != 0:
        detail = proc.stderr.strip() or f"curl exited with code {proc.returncode}"
        raise WttrFetchError(detail)
    return proc.stdout
