import pytest

from tests.skillrt.fake_ollama import FakeOllama


@pytest.fixture(scope="session")
def fake_ollama():
    server = FakeOllama()
    yield server
    server.close()


@pytest.fixture(autouse=True)
def ollama_env(monkeypatch, request):
    if "fake_ollama" in request.fixturenames:
        server = request.getfixturevalue("fake_ollama")
        monkeypatch.setenv("OLLAMA_HOST", server.url)
