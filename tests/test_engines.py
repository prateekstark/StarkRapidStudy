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
    ("nvidia/nemotron-3.5-super-vl-120b-a12b", "Nemotron 3.5 Super VL 120B A12B (free)"),
    ("qwen/qwen4-35b-a3b", "Qwen4 35B A3B (free)"),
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


def _fake_nvidia_client(lines=(), status=200, body=b"", seen=None):
    """Stands in for httpx.Client: records the request and replays a fake event stream."""

    class Reply:
        status_code = status

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return body

        def iter_lines(self):
            return iter(lines)

    class Client:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def stream(self, method, url, json=None, headers=None):
            if seen is not None:
                seen.append((url, json, headers))
            return Reply()

    return Client


def _lecture_stream():
    answer = '{"title":"T","skip":true,"steps":[]}'
    return [f"data: {json.dumps({'choices': [{'delta': {'content': piece}}]})}"
            for piece in (answer[:12], answer[12:])] + ["data: [DONE]"]


def test_nvidia_refuses_models_outside_the_free_vision_list_before_sending(monkeypatch):
    monkeypatch.setattr("httpx.Client", lambda **k: pytest.fail("a request was sent"))
    # A real model on the account, but text only: no eyes for the page.
    with pytest.raises(engines.EngineError, match="not one of the free NVIDIA vision models"):
        engines.nvidia(engines.Job(Path("."), "prompt", "nvidia/nemotron-3-ultra-550b-a55b"))
    with pytest.raises(engines.EngineError, match="not one of the free NVIDIA vision models"):
        engines.check_model("nvidia", "meta/llama-3.3-70b-instruct")


def test_nvidia_sends_the_image_the_prompt_and_collects_the_stream(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr("httpx.Client", _fake_nvidia_client(lines=_lecture_stream(), seen=seen))
    monkeypatch.setenv("NVIDIA_API_KEY", "test-key")
    (tmp_path / "page.png").write_bytes(b"png")
    (tmp_path / "schema.json").write_text("{}")
    job = engines.Job(tmp_path, "explain this", engines.NVIDIA_MODELS[0], "low")
    assert engines.nvidia(job) == '{"title":"T","skip":true,"steps":[]}'
    url, body, headers = seen[0]
    assert url == engines.NVIDIA_URL
    assert headers["Authorization"] == "Bearer test-key"
    assert body["model"] == engines.NVIDIA_MODELS[0]
    assert body["stream"] is True  # long answers are dropped by the gateway unless they stream
    assert body["reasoning_effort"] == "none"  # low effort means no reasoning tokens
    parts = body["messages"][0]["content"]
    assert [p["type"] for p in parts] == ["image_url", "text"]
    assert parts[0]["image_url"]["url"].startswith("data:image/png;base64,")
    assert "explain this" in parts[1]["text"]


def test_nvidia_only_gives_super_vl_a_reasoning_mode(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr("httpx.Client", _fake_nvidia_client(lines=_lecture_stream(), seen=seen))
    monkeypatch.setenv("NVIDIA_API_KEY", "test-key")
    (tmp_path / "page.png").write_bytes(b"png")
    (tmp_path / "schema.json").write_text("{}")
    engines.nvidia(engines.Job(tmp_path, "p", "qwen/qwen4-35b-a3b", "high"))
    assert "reasoning_effort" not in seen[0][1]  # its schema has no such field; it chooses its own


def test_nvidia_gives_up_on_a_stream_that_stalls():
    import time

    class Reply:  # the only thing _nvidia_stream uses
        def iter_lines(self):
            return iter(_lecture_stream())

    with pytest.raises(engines.EngineError) as caught:
        engines._nvidia_stream(Reply(), time.monotonic() - 1)  # a deadline already past
    assert caught.value.kind == "limit"
    assert "took longer" in str(caught.value)


def test_nvidia_reports_a_busy_model_as_a_limit(tmp_path, monkeypatch):
    monkeypatch.setattr("httpx.Client", _fake_nvidia_client(status=429, body=b"Rate limit reached"))
    monkeypatch.setenv("NVIDIA_API_KEY", "test-key")
    (tmp_path / "page.png").write_bytes(b"png")
    (tmp_path / "schema.json").write_text("{}")
    with pytest.raises(engines.EngineError) as caught:
        engines.nvidia(engines.Job(tmp_path, "p", engines.NVIDIA_MODELS[0]))
    assert caught.value.kind == "limit"
    assert "Rate limit reached" in str(caught.value)


def test_nvidia_without_a_key_says_so_before_sending(tmp_path, monkeypatch):
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    monkeypatch.setattr(engines, "KEY_FILE", tmp_path / "absent.env")
    monkeypatch.setattr("httpx.Client", lambda **k: pytest.fail("a request was sent"))
    (tmp_path / "page.png").write_bytes(b"png")
    (tmp_path / "schema.json").write_text("{}")
    with pytest.raises(engines.EngineError) as caught:
        engines.nvidia(engines.Job(tmp_path, "p", engines.NVIDIA_MODELS[0]))
    assert caught.value.kind == "signed_out"
    assert "build.nvidia.com" in str(caught.value)


def test_nvidia_default_is_super_vl_and_every_listed_model_is_allowed():
    assert engines.ENGINES["nvidia"].default_model == "nvidia/nemotron-3.5-super-vl-120b-a12b"
    assert engines.check_model("nvidia", "") == "nvidia/nemotron-3.5-super-vl-120b-a12b"
    for model in engines.NVIDIA_MODELS:
        assert engines.check_model("nvidia", model) == model


def test_a_broken_fallback_never_hides_the_chosen_teacher_s_error(tmp_path, monkeypatch):
    import dataclasses

    tried = []

    def fake_ask(job):
        tried.append(job.model)
        if job.model == engines.NVIDIA_MODELS[0]:
            raise engines.EngineError("screening unavailable", "limit")
        raise engines.EngineError("Function not found for account", "failed")

    monkeypatch.setattr(engines, "_check_connection", lambda engine: None)
    monkeypatch.setitem(engines.ENGINES, "nvidia",
                        dataclasses.replace(engines.ENGINES["nvidia"], ask=fake_ask))
    image = tmp_path / "page.png"
    image.write_bytes(b"png")
    with pytest.raises(engines.EngineError) as caught:
        engines.explain("nvidia", image, [], "quick", engines.NVIDIA_MODELS[0])
    assert caught.value.kind == "limit"
    assert "screening unavailable" in str(caught.value)
    assert len(tried) == len(engines.NVIDIA_MODELS)  # every spare was passed over


def test_the_chosen_model_with_a_real_problem_is_reported_directly(tmp_path, monkeypatch):
    import dataclasses

    tried = []

    def fake_ask(job):
        tried.append(job.model)
        raise engines.EngineError("signed out", "signed_out")

    monkeypatch.setattr(engines, "_check_connection", lambda engine: None)
    monkeypatch.setitem(engines.ENGINES, "nvidia",
                        dataclasses.replace(engines.ENGINES["nvidia"], ask=fake_ask))
    image = tmp_path / "page.png"
    image.write_bytes(b"png")
    with pytest.raises(engines.EngineError) as caught:
        engines.explain("nvidia", image, [], "quick", engines.NVIDIA_MODELS[0])
    assert caught.value.kind == "signed_out"
    assert tried == [engines.NVIDIA_MODELS[0]]  # no spare is tried for the chosen teacher's own problem


def test_a_capped_opencode_model_falls_through_to_the_next_free_one(tmp_path, monkeypatch):
    import dataclasses

    tried = []

    def fake_ask(job):
        tried.append(job.model)
        if job.model == engines.OPENCODE_MODELS[0]:
            raise engines.EngineError("Free usage limit reached.", "limit")
        return {"title": "T", "skip": True, "steps": []}

    monkeypatch.setattr(engines, "_check_connection", lambda engine: None)
    monkeypatch.setitem(engines.ENGINES, "opencode",
                        dataclasses.replace(engines.ENGINES["opencode"], ask=fake_ask))
    image = tmp_path / "page.png"
    image.write_bytes(b"png")
    page = engines.explain("opencode", image, [], "quick", engines.OPENCODE_MODELS[0])
    assert page.title == "T"
    assert tried == list(engines.OPENCODE_MODELS[:2])


def test_a_busy_nvidia_model_falls_through_to_the_next_free_one(tmp_path, monkeypatch):
    import dataclasses

    tried = []

    def fake_ask(job):
        tried.append(job.model)
        if job.model == engines.NVIDIA_MODELS[0]:
            raise engines.EngineError("upstream busy", "limit")
        return {"title": "T", "skip": True, "steps": []}

    monkeypatch.setattr(engines, "_check_connection", lambda engine: None)
    monkeypatch.setitem(engines.ENGINES, "nvidia",
                        dataclasses.replace(engines.ENGINES["nvidia"], ask=fake_ask))
    image = tmp_path / "page.png"
    image.write_bytes(b"png")
    page = engines.explain("nvidia", image, [], "quick", engines.NVIDIA_MODELS[0])
    assert page.title == "T"
    assert tried == list(engines.NVIDIA_MODELS[:2])
