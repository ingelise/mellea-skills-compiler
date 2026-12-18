"""``skillrt.support`` lists exactly what the runtime rejects (the compiler relies on it)."""

import pytest

from skillrt import Session, generative, support
from skillrt.generative import DISALLOWED_PARAM_NAMES


@pytest.mark.parametrize("name", support.UNSUPPORTED_SESSION_METHODS)
def test_unsupported_session_methods_do_not_exist(name):
    assert not hasattr(Session, name)


def test_supported_session_methods_exist():
    for name in ("instruct", "act"):
        assert hasattr(Session, name)


class _NoTransport:
    def chat(self, *a, **k):  # pragma: no cover - must not be reached
        raise AssertionError("model called")


def _session(monkeypatch):
    monkeypatch.setattr("skillrt.session.make_transport", lambda *a, **k: _NoTransport())
    from skillrt import start_session

    return start_session("ollama", "granite4.1:3B")


@pytest.mark.parametrize("name", support.UNSUPPORTED_INSTRUCT_KWARGS)
def test_unsupported_instruct_kwargs_raise(name, monkeypatch):
    m = _session(monkeypatch)
    with pytest.raises(NotImplementedError):
        m.instruct("hi", **{name: True})


@pytest.mark.parametrize("name", support.UNSUPPORTED_GENERATIVE_KWARGS)
def test_unsupported_generative_kwargs_raise(name, monkeypatch):
    m = _session(monkeypatch)

    @generative
    def slot(text: str) -> str:
        """Echo."""

    with pytest.raises(NotImplementedError):
        slot(m, text="x", **{name: ["must be true"]})


def test_forbidden_param_names_include_the_unsupported_generative_kwargs():
    assert set(support.UNSUPPORTED_GENERATIVE_KWARGS) <= set(DISALLOWED_PARAM_NAMES)
