"""Put other LLM frameworks on the skillrt hook bus.

An adapter wraps a framework's model object and emits the same ``LLMEvent`` stream that
``skillrt.Session`` emits, so Guardian and the audit trail (registered with
``mellea_skills_compiler.plugins.runtimes.get_runtime(Runtime.SKILLRT)``) govern programs
written in that framework without changes.

Adapters are optional; each imports its framework lazily and raises a clear error when it
is missing:

* ``skillrt.adapters.dspy_adapter.GovernedLM``: a ``dspy.LM`` subclass
* ``skillrt.adapters.pydantic_ai_adapter.GovernedModel``: a Pydantic AI ``WrapperModel``

Scope: model calls only (``generation_pre_call``, ``generation_post_call``,
``generation_error``). Framework-level tool calls and module/agent boundaries do not
emit events yet.
"""
