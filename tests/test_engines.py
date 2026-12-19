from pathlib import Path

import pytest

from app import engines


def test_command_line_engines_get_no_paid_credentials(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "OPENAI_API_KEY", "GEMINI_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.setenv(name, "secret")
    env = engines._free_env()
    assert "secret" not in env.values()
    assert "PATH" in env and "HOME" in env


def test_openrouter_refuses_paid_models_before_sending_anything(monkeypatch):
    monkeypatch.setattr("httpx.post", lambda *a, **k: pytest.fail("a request was sent"))
    with pytest.raises(engines.EngineError, match="not a free model"):
        engines.openrouter(engines.Job(Path("."), "prompt", "google/gemini-3.7-flash"))


@pytest.mark.parametrize("text, kind", [
    ("You've hit your limit", "limit"), ("Please log in", "signed_out"),
    ("getaddrinfo ENOTFOUND", "offline"), ("Segmentation fault", "failed"),
])
def test_failures_are_told_apart(text, kind):
    assert engines._classify(text) == kind


def test_no_internet_is_noticed_before_the_engine_starts(monkeypatch, tmp_path):
    def unreachable(*a, **k):
        raise OSError("Network is unreachable")

    monkeypatch.setattr("socket.create_connection", unreachable)
    monkeypatch.setattr("subprocess.Popen", lambda *a, **k: pytest.fail("the engine was started"))
    monkeypatch.setattr("shutil.which", lambda name: "/bin/true")
    for name in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(engines.EngineError) as caught:
        engines.explain("codex", tmp_path / "page.png", [], "quick")
    assert caught.value.kind == "offline"
