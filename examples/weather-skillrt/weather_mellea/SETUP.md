# Setup

## §1 Install

```bash
pip install -e .          # from the skill root (where pyproject.toml lives)
python -c "import weather_mellea.pipeline"
```

## §3 Model backend (C8)

- Backend: `ollama`, model `granite4.1:3b` (set in `config.py`).
- Start Ollama and pull the model: `ollama pull granite4.1:3b`.
- Runtime: `skillrt>=0.1.0,<0.2`.
- Binary prerequisite: `curl` must be on `PATH` (used to call wttr.in). No API key is needed.
- Network access to `https://wttr.in` is required for `ok` results; without it the pipeline returns `status="fetch_error"`.
- wttr.in is rate limited; the pipeline makes at most one request per run (`MAX_REQUESTS_PER_RUN`).

## §9 Fixtures and smoke test

```bash
weather-mellea --list-fixtures
weather-mellea --fixture out_of_scope_historical   # needs only the model backend
weather-mellea --fixture current_weather_london    # also needs network access to wttr.in
```

Fixtures `missing_location`, `edge_empty_query`, and the two `out_of_scope_*` ones make no wttr.in request.
