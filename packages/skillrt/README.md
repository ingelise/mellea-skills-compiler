# skillrt

A small runtime for skills compiled by `mellea-skills-compiler`.

It mirrors the part of Mellea that compiled skills use (`start_session`, `m.instruct`,
`@generative`, sampling strategies, requirements) and adds a hook bus that Guardian and the
audit trail attach to. It talks to Ollama or any OpenAI-compatible server and does not need
the `mellea` package.

```python
from skillrt import start_session

with start_session("ollama", "granite4.1:3B") as m:
    print(m.instruct("Say hello.").value)
```

Not supported (raises or has no such attribute): `m.query`, `m.transform`, `m.chat`,
`m.react`, tool calling, `return_sampling_results`, images and audio. See
`skillrt.support` for the exact lists.

Optional adapters (`skillrt.adapters`) put DSPy and Pydantic AI programs on the same hook bus.

The Jinja templates under `skillrt/templates` are copied from Mellea (Apache 2.0); see
`skillrt/templates/NOTICE`.
