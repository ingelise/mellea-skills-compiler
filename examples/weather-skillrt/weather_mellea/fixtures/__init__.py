"""
Fixture coverage:
  C2 Operating rules (scope, location rule): all fixtures
  C6 Tools (wttr.in curl templates): current_weather_london, rain_check_airport_code, week_forecast_new_york, json_output_tokyo
  C8 Runtime environment (curl binary, backend/model): current_weather_london, rain_check_airport_code, week_forecast_new_york, json_output_tokyo
  Out-of-scope / no-tool paths: out_of_scope_historical, out_of_scope_severe_alerts, missing_location, edge_empty_query
"""
from typing import Callable

from .current_weather_london import make_current_weather_london
from .rain_check_airport_code import make_rain_check_airport_code
from .week_forecast_new_york import make_week_forecast_new_york
from .json_output_tokyo import make_json_output_tokyo
from .missing_location import make_missing_location
from .out_of_scope_historical import make_out_of_scope_historical
from .out_of_scope_severe_alerts import make_out_of_scope_severe_alerts
from .edge_empty_query import make_edge_empty_query

ALL_FIXTURES: list[Callable] = [
    make_current_weather_london,
    make_rain_check_airport_code,
    make_week_forecast_new_york,
    make_json_output_tokyo,
    make_missing_location,
    make_out_of_scope_historical,
    make_out_of_scope_severe_alerts,
    make_edge_empty_query,
]
