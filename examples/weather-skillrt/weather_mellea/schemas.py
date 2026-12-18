"""Pydantic schemas for the weather skill (IntentSchema in, WeatherResult out)."""

from typing import Literal, Optional

from pydantic import BaseModel, Field

ScopeLabel = Literal[
    "in_scope",
    "historical",
    "climate",
    "microclimate",
    "severe_alerts",
    "aviation_marine",
]

QueryKind = Literal[
    "current_conditions",
    "current_summary",
    "current_detailed",
    "rain",
    "forecast_3day",
    "forecast_week",
    "forecast_tomorrow",
    "forecast_day_after",
]


class IntentSchema(BaseModel):
    """Structured reading of a user's weather request."""

    scope: ScopeLabel = Field(
        description=(
            "'in_scope' if the user asks about current weather, rain, temperature or a "
            "forecast; otherwise the out-of-scope reason: historical, climate, "
            "microclimate, severe_alerts or aviation_marine."
        )
    )
    query_type: QueryKind = Field(
        default="current_conditions",
        description=(
            "Kind of weather answer wanted: current_conditions, current_summary, "
            "current_detailed, rain, forecast_3day, forecast_week, forecast_tomorrow "
            "or forecast_day_after."
        ),
    )
    location: Optional[str] = Field(
        default=None,
        description=(
            "Extract the city, region or airport code if the user stated it in their "
            "message; otherwise null. Do not ask for it."
        ),
    )


class WeatherResult(BaseModel):
    """Final result returned by run_pipeline."""

    status: Literal["ok", "out_of_scope", "missing_location", "invalid_format", "fetch_error"]
    message: str = Field(description="Human-readable summary or explanation of the status.")
    query_type: str = Field(default="", description="Classified kind of weather query.")
    location: str = Field(default="", description="Location used for the lookup, if any.")
    url: str = Field(default="", description="wttr.in URL that was requested, if any.")
    output: str = Field(default="", description="Raw wttr.in response text, if any.")
