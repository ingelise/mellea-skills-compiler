# weather_mellea

Answers weather questions (current conditions, rain checks, forecasts) for a city, region or airport code using wttr.in. A single model call classifies the request (scope, kind of answer, location); Python then builds the matching wttr.in URL and fetches it with `curl`. Out-of-scope requests (historical data, climate analysis, microclimate, severe alerts, aviation/marine) are declined with a redirect, and a request with no location is asked to supply one.

Compiled for the `skillrt` runtime from `spec.md` (agent_skills_std, archetype D1, synchronous one-shot).

## Usage

```bash
pip install -e .
weather-mellea --query "Will it rain in London tomorrow?"
weather-mellea --query "Temperature in Tokyo" --format json
weather-mellea --list-fixtures
weather-mellea --fixture out_of_scope_historical
```

```python
from weather_mellea.pipeline import run_pipeline
result = run_pipeline("Weather forecast for the week in New York")
print(result.status, result.output)
```

`run_pipeline(user_query: str, output_format: str = 'default') -> WeatherResult`. `status` is one of `ok`, `out_of_scope`, `missing_location`, `invalid_format`, `fetch_error`.

See `SETUP.md` for prerequisites and `mapping_report.md` for how the spec was decomposed.
