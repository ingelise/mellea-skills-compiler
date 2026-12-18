"""skillrt must send the same requests and return the same values as Mellea.

Each scenario runs once against real Mellea and once against skillrt, with the
same scripted model replies, through a fake Ollama server. The recorded HTTP
request bodies must be equal. This is the oracle for prompt drift.
"""

from __future__ import annotations

import warnings
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Literal

import pytest
from pydantic import BaseModel

pytest.importorskip("mellea")
warnings.filterwarnings("ignore")

import mellea  # noqa: E402
import skillrt  # noqa: E402
from mellea.backends.model_options import ModelOption as MModelOption  # noqa: E402
from mellea.stdlib import requirements as m_req  # noqa: E402
from mellea.stdlib import sampling as m_sampling  # noqa: E402
from skillrt.backends.model_options import ModelOption as SModelOption  # noqa: E402
from skillrt.stdlib import requirements as s_req  # noqa: E402
from skillrt.stdlib import sampling as s_sampling  # noqa: E402

LIBS = {
    "mellea": SimpleNamespace(
        start_session=mellea.start_session,
        generative=mellea.generative,
        ModelOption=MModelOption,
        RepairTemplateStrategy=m_sampling.RepairTemplateStrategy,
        RejectionSamplingStrategy=m_sampling.RejectionSamplingStrategy,
        req=m_req.req,
        check=m_req.check,
        simple_validate=m_req.simple_validate,
    ),
    "skillrt": SimpleNamespace(
        start_session=skillrt.start_session,
        generative=skillrt.generative,
        ModelOption=SModelOption,
        RepairTemplateStrategy=s_sampling.RepairTemplateStrategy,
        RejectionSamplingStrategy=s_sampling.RejectionSamplingStrategy,
        req=s_req.req,
        check=s_req.check,
        simple_validate=s_req.simple_validate,
    ),
}


class Intent(BaseModel):
    kind: str


GRANITE = "granite4.1:3B"
OTHER = "llama3:8b"


def run(fake, lib_name: str, replies: List[str], scenario: Callable[..., Any]):
    fake.reset(list(replies))
    value = scenario(LIBS[lib_name])
    return value, [dict(r) for r in fake.requests]


def assert_parity(fake, replies: List[str], scenario: Callable[..., Any]):
    m_value, m_requests = run(fake, "mellea", replies, scenario)
    s_value, s_requests = run(fake, "skillrt", replies, scenario)
    assert m_requests, "scenario sent no requests"
    assert s_requests == m_requests
    assert s_value == m_value


def test_instruct_format_system_prompt_and_grounding(fake_ollama):
    def scenario(lib):
        with lib.start_session("ollama", GRANITE) as m:
            t = m.instruct(
                "Classify this query.",
                model_options={lib.ModelOption.SYSTEM_PROMPT: "You are X."},
                grounding_context={"query": "weather in Dublin", "empty": ""},
                format=Intent,
                strategy=lib.RepairTemplateStrategy(loop_budget=3),
            )
            return t.value

    assert_parity(fake_ollama, ['{"kind":"a"}'], scenario)


def test_non_granite_model_uses_the_default_template(fake_ollama):
    def scenario(lib):
        with lib.start_session("ollama", OTHER) as m:
            r = lib.req("Be brief")
            t = m.instruct(
                "Say hi.",
                requirements=[r],
                icl_examples=["hi!"],
                grounding_context={"k": "v"},
                prefix="PREFIX",
                output_prefix="OUT:",
                strategy=lib.RejectionSamplingStrategy(loop_budget=1),
            )
            return t.value

    assert_parity(fake_ollama, ["hello", "yes"], scenario)


def test_requirements_judging_and_repair(fake_ollama):
    def scenario(lib):
        with lib.start_session("ollama", GRANITE) as m:
            r1 = lib.req(
                "Must be short",
                validation_fn=lib.simple_validate(lambda s: len(s) < 5, reason="too long"),
            )
            r2 = lib.req("Must be polite")
            r3 = lib.check("No swearing")
            t = m.instruct(
                "Say hi.",
                requirements=[r1, r2, r3],
                strategy=lib.RepairTemplateStrategy(loop_budget=3),
            )
            return t.value

    replies = ["this is far too long", "yes", "yes", "ok", "yes", "no"]
    assert_parity(fake_ollama, replies, scenario)


def test_budget_exhausted_returns_first_attempt(fake_ollama):
    def scenario(lib):
        with lib.start_session("ollama", GRANITE) as m:
            r = lib.req("never", validation_fn=lib.simple_validate(lambda s: False))
            t = m.instruct(
                "Go.", requirements=[r], strategy=lib.RepairTemplateStrategy(loop_budget=3)
            )
            return t.value

    assert_parity(fake_ollama, ["first", "second", "third"], scenario)


def test_default_strategy_is_two_attempts(fake_ollama):
    def scenario(lib):
        with lib.start_session("ollama", GRANITE) as m:
            r = lib.req("never", validation_fn=lib.simple_validate(lambda s: False))
            return m.instruct("Go.", requirements=[r]).value

    assert_parity(fake_ollama, ["a", "b", "c"], scenario)


def test_no_strategy_renders_requirements_but_does_not_validate(fake_ollama):
    def scenario(lib):
        with lib.start_session("ollama", GRANITE) as m:
            return m.instruct("Go.", requirements=["be nice"], strategy=None).value

    assert_parity(fake_ollama, ["done"], scenario)


def test_user_variables(fake_ollama):
    def scenario(lib):
        with lib.start_session("ollama", GRANITE) as m:
            return m.instruct(
                "Classify: {{ q }}",
                user_variables={"q": "hello"},
                requirements=["about {{ q }}"],
                strategy=None,
            ).value

    assert_parity(fake_ollama, ["x"], scenario)


def test_system_prompt_and_model_options_reach_the_judge_too(fake_ollama):
    def scenario(lib):
        with lib.start_session("ollama", GRANITE) as m:
            return m.instruct(
                "Go.",
                requirements=["be nice"],
                strategy=lib.RejectionSamplingStrategy(loop_budget=1),
                model_options={
                    lib.ModelOption.SYSTEM_PROMPT: "Persona.",
                    lib.ModelOption.TEMPERATURE: 0.2,
                    lib.ModelOption.SEED: 7,
                    lib.ModelOption.MAX_NEW_TOKENS: 50,
                },
            ).value

    assert_parity(fake_ollama, ["ok", "yes"], scenario)


def test_session_level_model_options(fake_ollama):
    def scenario(lib):
        with lib.start_session(
            "ollama", GRANITE, model_options={lib.ModelOption.TEMPERATURE: 0.5}
        ) as m:
            return m.instruct("Go.", strategy=None).value

    assert_parity(fake_ollama, ["ok"], scenario)


def test_generative_str(fake_ollama):
    def scenario(lib):
        @lib.generative
        def extract_location(query: str) -> str:
            """Set `result` to the city name mentioned in the query."""
            ...

        with lib.start_session("ollama", GRANITE) as m:
            return extract_location(m, query="weather in Dublin")

    assert_parity(fake_ollama, ['{"result":"Dublin"}'], scenario)


def test_generative_literal_return_and_two_args(fake_ollama):
    def scenario(lib):
        @lib.generative
        def classify(summary: str, fix_count: int) -> Literal["a", "b"]:
            """Pick one."""
            ...

        with lib.start_session("ollama", GRANITE) as m:
            return classify(m, summary="s", fix_count=3)

    assert_parity(fake_ollama, ['{"result":"a"}'], scenario)


def test_generative_with_requirements_and_strategy(fake_ollama):
    def scenario(lib):
        @lib.generative
        def shout(text: str) -> str:
            """Uppercase it."""
            ...

        with lib.start_session("ollama", GRANITE) as m:
            return shout(
                m,
                text="hi",
                requirements=["must be loud", lib.check("silent check")],
                strategy=lib.RepairTemplateStrategy(loop_budget=2),
            )

    assert_parity(fake_ollama, ['{"result":"hi"}', "no", "no", '{"result":"HI"}', "yes", "yes"], scenario)


def test_generative_with_future_annotations(fake_ollama, tmp_path):
    """Compiled slots.py files use ``from __future__ import annotations``."""
    src = (
        "from __future__ import annotations\n"
        "from typing import Literal\n"
        "def build(generative):\n"
        "    @generative\n"
        "    def pick(note: str) -> Literal['x', 'y']:\n"
        "        '''Choose.'''\n"
        "        ...\n"
        "    return pick\n"
    )
    ns: Dict[str, Any] = {}
    exec(compile(src, "slots.py", "exec"), ns)

    def scenario(lib):
        pick = ns["build"](lib.generative)
        with lib.start_session("ollama", GRANITE) as m:
            return pick(m, note="n")

    assert_parity(fake_ollama, ['{"result":"y"}'], scenario)


def test_disallowed_param_names_match():
    from mellea.stdlib.components.genstub import _disallowed_param_names

    from skillrt.generative import DISALLOWED_PARAM_NAMES

    assert set(DISALLOWED_PARAM_NAMES) >= set(_disallowed_param_names)


def test_model_option_keys_match():
    for name in vars(MModelOption):
        if name.isupper() and isinstance(getattr(MModelOption, name), str):
            assert getattr(SModelOption, name) == getattr(MModelOption, name), name
