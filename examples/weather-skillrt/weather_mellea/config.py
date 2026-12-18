from typing import Final

# === C2: Operating Rules ===
INTENT_INSTRUCTIONS: Final[str] = """Read the user's weather request and fill in the JSON fields.
- scope: 'in_scope' for current weather, rain checks, temperature in a city, weather forecasts, and travel-planning weather checks. Otherwise use exactly one of: 'historical' (historical weather data), 'climate' (climate analysis or trends), 'microclimate' (hyper-local microclimate data), 'severe_alerts' (severe weather alerts), 'aviation_marine' (aviation or marine weather such as METAR).
- query_type: 'current_conditions' for a general 'What's the weather?' question; 'current_summary' for a one-line summary; 'current_detailed' for detailed current conditions; 'rain' for 'Will it rain?' questions; 'forecast_3day' for a default or 3-day forecast; 'forecast_week' for a week or weekend forecast; 'forecast_tomorrow' for tomorrow's forecast; 'forecast_day_after' for the day after tomorrow.
- location: extract the city, region or airport code if the user stated it; otherwise null."""
# PROVENANCE: spec.md:14-30

OUT_OF_SCOPE_REDIRECTS: Final[dict] = {'historical': 'Historical weather data is out of scope for this skill. Use weather archives/APIs instead.', 'climate': 'Climate analysis or trends are out of scope for this skill. Use specialized data sources instead.', 'microclimate': 'Hyper-local microclimate data is out of scope for this skill. Use local sensors instead.', 'severe_alerts': 'Severe weather alerts are out of scope for this skill. Check official NWS sources instead.', 'aviation_marine': 'Aviation and marine weather are out of scope for this skill. Use specialized services (METAR, etc.) instead.'}
# PROVENANCE: spec.md:24-30

MISSING_LOCATION_MESSAGE: Final[str] = "Please include a city, region, or airport code in your weather query (for example: 'weather in London' or 'forecast for ORD')."
# PROVENANCE: spec.md:34

# === C6: Tools ===
WTTR_BASE_URL: Final[str] = 'https://wttr.in'
# PROVENANCE: spec.md:38-49

ALLOWED_DOMAINS: Final[list] = ['wttr.in']
HTTP_TIMEOUT_SECONDS: Final[int] = 10
WTTR_QUERY_SUFFIXES: Final[dict] = {'current_summary': '?format=3', 'current_detailed': '?0', 'current_conditions': '?format=%l:+%c+%t+(feels+like+%f),+%w+wind,+%h+humidity', 'rain': '?format=%l:+%c+%p', 'forecast_3day': '', 'forecast_week': '?format=v2', 'forecast_tomorrow': '?1', 'forecast_day_after': '?2'}
# PROVENANCE: spec.md:38-105

FORMAT_OPTION_SUFFIXES: Final[dict] = {'oneliner': '?format=%l:+%c+%t+%w', 'json': '?format=j1'}
# PROVENANCE: spec.md:66-75

# === C8: Runtime Environment ===
BACKEND: Final[str] = 'ollama'
MODEL_ID: Final[str] = 'granite4.1:3b'
REQUIRED_BINARIES: Final[list] = ['curl']
# PROVENANCE: spec.md:4-5

LOOP_BUDGET: Final[int] = 3
INTENT_SYSTEM_PROMPT: Final[str] = "You are a careful weather-request router. You read a user's request about the weather and report its scope, kind and location as JSON."
FORMAT_CODES: Final[dict] = {'%c': 'Weather condition emoji', '%t': 'Temperature', '%f': 'Feels like', '%w': 'Wind', '%h': 'Humidity', '%p': 'Precipitation', '%l': 'Location'}
# PROVENANCE: spec.md:79-85

MAX_REQUESTS_PER_RUN: Final[int] = 1
# PROVENANCE: spec.md:110
