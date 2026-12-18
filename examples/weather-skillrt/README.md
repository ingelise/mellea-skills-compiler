# weather, compiled for skillrt

A real output of `mellea-skills compile examples/weather/spec.md --runtime skillrt --backend claude`,
run in an environment where `mellea` was not installed. It imports `skillrt` only, depends on
`skillrt>=0.1.0,<0.2`, and passes the skillrt lint pack. It is a different compile than
`examples/weather/` (the model wrote its own pipeline), not a conversion of it.

Run it against any OpenAI-compatible server by editing `BACKEND` and `MODEL_ID` in `config.py`
and exporting `OPENAI_BASE_URL` and `OPENAI_API_KEY`, then:

    mellea-skills run weather_mellea --fixture current_weather_london --no-guardian --runtime skillrt
