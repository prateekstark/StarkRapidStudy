import json
from pathlib import Path

import pytest

from app import engines


def test_command_line_engines_get_no_paid_credentials(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "OPENAI_API_KEY", "GEMINI_API_KEY", "OPENROUTER_API_KEY",
                 "OPENCODE_API_KEY", "AWS_SECRET_ACCESS_KEY"):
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


@pytest.mark.parametrize("model", [
    "opencode/muse-ember-1.1-free", "opencode/nemotron-3.5-super-vl-free",
    "openrouter/nvidia/nemotron-3.5-super-vl:free", "openrouter/google/gemma-4-31b-it:free",
])
def test_opencode_free_models_are_allowed(model):
    assert engines.check_model("opencode", model) == model
    assert engines._free_opencode_model(model)


@pytest.mark.parametrize("model", [
    "opencode/big-pickle", "claude-agent/sonnet", "openai/gpt-5.6-luna",
    "openrouter/anthropic/claude-sonnet-5", "openrouter/meta/muse-ember-1.1", "nvidia/nemotron-3.5-super-vl",
])
def test_paid_models_are_refused_for_the_free_engines(model):
    with pytest.raises(engines.EngineError, match="free model"):
        engines.check_model("opencode", model)
    with pytest.raises(engines.EngineError, match="free model"):
        engines.check_model("openrouter", model)


def test_free_engines_fall_back_to_a_free_default():
    assert engines.check_model("opencode", "").endswith("-free")
    assert engines.check_model("openrouter", "").endswith(":free")


def test_subscription_engines_only_offer_their_listed_models():
    assert engines.check_model("claude", "sonnet") == "sonnet"
    assert engines.check_model("claude", "") == ""
    assert engines.check_model("gemini", "gemini-2.5-pro") == "gemini-2.5-pro"
    with pytest.raises(engines.EngineError):
        engines.check_model("claude", "some-paid-api-model")
    with pytest.raises(engines.EngineError):
        engines.check_model("codex", "bad; rm -rf /")


def test_opencode_event_stream_gives_the_text():
    events = [
        {"type": "step_start"},
        {"type": "text", "part": {"text": '{"title": "Monsoon"' }},
        {"type": "text", "part": {"text": ', "steps": []}'}},
        {"type": "step_finish"},
    ]
    assert engines._opencode_text("\n".join(json.dumps(e) for e in events)) == '{"title": "Monsoon", "steps": []}'


def test_opencode_error_events_are_failures_not_silent_success():
    limit = {"type": "error", "error": {"message": "Free usage limit reached.", "status": 429}}
    with pytest.raises(engines.EngineError) as caught:
        engines._opencode_text(json.dumps(limit))
    assert caught.value.kind == "limit"
    with pytest.raises(engines.EngineError):
        engines._opencode_text('{"type":"step_start"}\nnot json')


def test_opencode_runs_tool_free_with_the_image_attached(tmp_path, monkeypatch):
    seen = {}

    def fake_command(name, cmd, job, stdin=None):
        seen["cmd"] = cmd
        seen["config"] = json.loads((job.folder / "opencode.json").read_text())
        return json.dumps({"type": "text", "part": {"text": '{"title": "T", "skip": true, "steps": []}'}})

    monkeypatch.setattr(engines, "_command", fake_command)
    (tmp_path / "page.png").write_bytes(b"png")
    (tmp_path / "schema.json").write_text("{}")
    job = engines.Job(tmp_path, "explain this", "opencode/muse-ember-1.1-free")
    assert engines.opencode(job) == '{"title": "T", "skip": true, "steps": []}'
    assert seen["cmd"][:4] == ["opencode", "run", "--format", "json"]
    assert "--archived" in seen["cmd"] and "--auto" not in seen["cmd"]
    assert seen["cmd"][seen["cmd"].index("-m") + 1] == "opencode/muse-ember-1.1-free"
    assert seen["cmd"][seen["cmd"].index("-f") + 1].endswith("page.png")
    assert seen["config"] == {"permission": {"*": "deny", "read": "allow"}}


def test_opencode_refuses_a_paid_model_before_running_anything(tmp_path, monkeypatch):
    monkeypatch.setattr(engines, "_command", lambda *a, **k: pytest.fail("a command was run"))
    (tmp_path / "page.png").write_bytes(b"png")
    with pytest.raises(engines.EngineError, match="free model"):
        engines.opencode(engines.Job(tmp_path, "p", "openai/gpt-5.6-luna"))


def test_claude_without_a_model_uses_the_account_default(tmp_path, monkeypatch):
    seen = {}

    def fake_command(name, cmd, job, stdin=None):
        seen["cmd"] = cmd
        return json.dumps({"is_error": False, "structured_output": {"title": "T", "skip": True, "steps": []}})

    monkeypatch.setattr(engines, "_command", fake_command)
    (tmp_path / "schema.json").write_text("{}")
    engines.claude(engines.Job(tmp_path, "p", ""))
    assert "--model" not in seen["cmd"]
    engines.claude(engines.Job(tmp_path, "p", "sonnet"))
    assert seen["cmd"][seen["cmd"].index("--model") + 1] == "sonnet"


def test_opencode_nonzero_exit_still_reads_the_error_event(tmp_path, monkeypatch):
    event = {"type": "error", "error": {"message": "Free usage limit reached.", "status": 429}}

    def failing_command(name, cmd, job, stdin=None):
        raise engines.EngineError("OpenCode failed: tail", "failed", output=json.dumps(event))

    monkeypatch.setattr(engines, "_command", failing_command)
    (tmp_path / "page.png").write_bytes(b"png")
    (tmp_path / "schema.json").write_text("{}")
    with pytest.raises(engines.EngineError) as caught:
        engines.opencode(engines.Job(tmp_path, "p", "opencode/muse-ember-1.1-free"))
    assert caught.value.kind == "limit"
    assert "Free usage limit reached" in str(caught.value)


def test_a_busy_free_model_falls_through_to_the_next_free_one(tmp_path, monkeypatch):
    import dataclasses

    tried = []

    def fake_ask(job):
        tried.append(job.model)
        if job.model == engines.OPENROUTER_MODELS[0]:
            raise engines.EngineError("upstream busy", "limit")
        return {"title": "T", "skip": True, "steps": []}

    monkeypatch.setattr(engines, "_check_connection", lambda engine: None)
    monkeypatch.setitem(engines.ENGINES, "openrouter",
                        dataclasses.replace(engines.ENGINES["openrouter"], ask=fake_ask))
    image = tmp_path / "page.png"
    image.write_bytes(b"png")
    page = engines.explain("openrouter", image, [], "quick", engines.OPENROUTER_MODELS[0])
    assert page.title == "T"
    assert tried == list(engines.OPENROUTER_MODELS[:2])


def test_non_limit_errors_do_not_rotate_models(tmp_path, monkeypatch):
    import dataclasses

    tried = []

    def fake_ask(job):
        tried.append(job.model)
        raise engines.EngineError("no key", "signed_out")

    monkeypatch.setattr(engines, "_check_connection", lambda engine: None)
    monkeypatch.setitem(engines.ENGINES, "openrouter",
                        dataclasses.replace(engines.ENGINES["openrouter"], ask=fake_ask))
    image = tmp_path / "page.png"
    image.write_bytes(b"png")
    with pytest.raises(engines.EngineError) as caught:
        engines.explain("openrouter", image, [], "quick", engines.OPENROUTER_MODELS[0])
    assert caught.value.kind == "signed_out"
    assert len(tried) == 1


def test_muse_ember_is_the_opencode_default():
    assert engines.OPENCODE_MODELS[0] == "opencode/muse-ember-1.1-free"
    assert engines.check_model("opencode", "") == "opencode/muse-ember-1.1-free"
    assert engines.ENGINES["opencode"].default_model == "opencode/muse-ember-1.1-free"


def test_popular_free_models_lead_the_opencode_list(tmp_path, monkeypatch):
    monkeypatch.setattr(engines, "_cache", {"at": 0.0, "models": []})
    monkeypatch.setattr(engines.shutil, "which", lambda name: "/usr/bin/opencode")
    found = ["opencode/flint-v1.1-free", "opencode/deepseek-v4.1-flash-free", "opencode/muse-ember-1.1-free",
             "opencode/nemotron-3.5-super-vl-free", "openai/gpt-paid", "claude-agent/sonnet"]
    monkeypatch.setattr(engines.subprocess, "run",
                        lambda *a, **k: type("R", (), {"stdout": "\n".join(found)})())
    models = engines.opencode_models()
    assert models[:3] == ["opencode/muse-ember-1.1-free", "opencode/deepseek-v4.1-flash-free",
                          "opencode/nemotron-3.5-super-vl-free"]
    assert "openai/gpt-paid" not in models and "claude-agent/sonnet" not in models


@pytest.mark.parametrize("model, label", [
    ("opencode/muse-ember-1.1-free", "Muse Ember 1.1 (free)"),
    ("opencode/deepseek-v4.1-flash-free", "Deepseek V4.1 Flash (free)"),
    ("opencode/nemotron-3.5-super-vl-free", "Nemotron 3.5 Super VL (free)"),
    ("nvidia/nemotron-3.5-super-vl:free", "Nemotron 3.5 Super VL (free)"),
])
def test_model_labels_are_readable(model, label):
    assert engines.model_label(model) == label


def test_claude_and_codex_receive_the_effort(tmp_path, monkeypatch):
    seen = {}

    def fake_command(name, cmd, job, stdin=None):
        seen[name] = cmd
        return json.dumps({"is_error": False, "structured_output": {"title": "T", "skip": True, "steps": []}})

    monkeypatch.setattr(engines, "_command", fake_command)
    (tmp_path / "schema.json").write_text("{}")
    engines.claude(engines.Job(tmp_path, "p", "sonnet", "low"))
    assert seen["Claude"][seen["Claude"].index("--effort") + 1] == "low"
    engines.codex(engines.Job(tmp_path, "p", "", "high"))
    assert "model_reasoning_effort=high" in seen["ChatGPT (codex)"]


def test_openrouter_sends_the_effort_and_explain_rejects_unknown_ones(tmp_path, monkeypatch):
    bodies = []

    def fake_post(url, json=None, timeout=None, headers=None):
        bodies.append(json)

        class Reply:
            status_code = 200
            text = ""

            def json(self):
                return {"choices": [{"message": {"content": '{"title":"T","skip":true,"steps":[]}'}}]}

        return Reply()

    monkeypatch.setattr("httpx.post", fake_post)
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    (tmp_path / "page.png").write_bytes(b"png")
    (tmp_path / "schema.json").write_text("{}")
    engines.openrouter(engines.Job(tmp_path, "p", "nvidia/nemotron-3.5-super-vl:free", "low"))
    assert bodies[0]["reasoning"] == {"effort": "low"}
    with pytest.raises(engines.EngineError, match="effort"):
        engines.explain("openrouter", tmp_path / "page.png", [], "quick", "", "turbo")
