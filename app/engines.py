"""Ask an AI to explain a page. One adapter for each engine.

Text inside a PDF is untrusted, so every command line engine runs without
permission to write or run anything, in a folder that holds only this page.

Only free use is allowed. Command line engines get no API keys, so they can only
use the account they are signed in to, and the API engines (OpenRouter directly,
and OpenCode) only ever get models that cost nothing: OpenRouter models ending
in :free and OpenCode ``*-free`` models.
"""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import lecture
from .lines import Line, as_prompt

TIMEOUT = 420
PROMPTS = Path(__file__).with_name("prompts")
MODES = ("quick", "full")
KEY_FILE = Path.home() / ".config/secrets/api-keys.env"


class EngineError(Exception):
    """The engine did not answer. `kind` is one of: missing, signed_out, limit, offline, failed."""

    def __init__(self, message: str, kind: str = "failed", output: str = ""):
        super().__init__(message)
        self.kind = kind
        self.output = output  # stdout kept for engines that report errors there (OpenCode)


@dataclass(frozen=True)
class Job:
    folder: Path  # holds page.png and schema.json
    prompt: str
    model: str
    effort: str = "medium"  # low | medium | high: how hard the teacher thinks per page


def _classify(text: str) -> str:
    low = text.lower()
    if any(s in low for s in ("rate limit", "usage limit", "quota", "resource_exhausted", "limit reached", "hit your limit", "429")):
        return "limit"
    if any(s in low for s in ("not logged in", "log in", "login", "sign in", "unauthorized", "401", "authenticat", "api key")):
        return "signed_out"
    if any(s in low for s in ("enotfound", "econnrefused", "network", "name resolution", "could not connect", "offline")):
        return "offline"
    return "failed"


PAID = re.compile(
    r"API_KEY|AUTH_TOKEN|OPENCODE_|OPENROUTER_|"
    r"^(ANTHROPIC|OPENAI|GEMINI|GOOGLE|CODEX|CLAUDE|AWS|AZURE|GCP)_|^CLAUDECODE$"
)


def _free_env() -> dict[str, str]:
    """The environment without keys or addresses that could switch an engine to paid use."""
    return {k: v for k, v in os.environ.items() if not PAID.search(k)}


def _command(name: str, cmd: list[str], job: Job, stdin: str | None = None) -> str:
    if not shutil.which(cmd[0]):
        raise EngineError(f"{name} is not installed.", "missing")
    # Its own process group, so that helpers it starts are stopped with it.
    proc = subprocess.Popen(
        cmd, cwd=job.folder, env=_free_env(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True, start_new_session=True,
    )
    _running.add(proc)
    try:
        out, err = proc.communicate(stdin or "", timeout=TIMEOUT)
    except subprocess.TimeoutExpired as exc:
        raise EngineError(f"{name} took longer than {TIMEOUT // 60} minutes.") from exc
    finally:
        _stop(proc)
        _running.discard(proc)
    if proc.returncode != 0:
        detail = (err.strip() or out.strip())[-600:]
        raise EngineError(f"{name} failed: {detail}", _classify(detail), output=out)
    return out


_running: set[subprocess.Popen] = set()


def _stop(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    proc.wait()


def stop_all() -> None:
    """Stop engines that are still working, when the app closes."""
    for proc in list(_running):
        _stop(proc)


def _json_reply(name: str, out: str) -> dict:
    start = out.find("{")
    try:
        return json.JSONDecoder().raw_decode(out[start:])[0] if start >= 0 else {}
    except ValueError as exc:
        raise EngineError(f"{name} returned something unreadable: {out[:200]}") from exc


IMAGE_NOTE = "\n\nThe page image is the file page.png in the current folder. Look at it first.\n"
# For engines that cannot be held to a schema.
JSON_NOTE = "\n\nReply with one JSON object and nothing else. It must match this JSON Schema:\n"


def claude(job: Job) -> str | dict:
    cmd = ["claude", "-p", "--safe-mode", "--restricted", "--tools", "Read", "--no-session-persistence",
           "--output-format", "json", "--json-schema", (job.folder / "schema.json").read_text()]
    if job.model:  # empty means the signed-in account's own default model
        cmd += ["--model", job.model]
    cmd += ["--effort", job.effort]
    out = _command("Claude", cmd, job, stdin=job.prompt + IMAGE_NOTE)
    reply = _json_reply("Claude", out)
    if reply.get("is_error"):
        message = str(reply.get("result"))[:400]
        raise EngineError(f"Claude failed: {message}", _classify(message))
    return reply.get("structured_output") or reply.get("result") or ""


def codex(job: Job) -> str:
    answer = job.folder / "answer.json"
    cmd = ["codex", "exec", "--sandbox", "read-only", "--ephemeral", "--skip-git-repo-check", "--ignore-user-config",
           "--color", "never", "-c", f"model_reasoning_effort={job.effort}",
           "--output-schema", "schema.json", "-o", str(answer)]
    if job.model:
        cmd += ["-m", job.model]
    _command("ChatGPT (codex)", [*cmd, "-i", "page.png", "--", "-"], job, stdin=job.prompt)
    return answer.read_text() if answer.exists() else ""


def antigravity(job: Job) -> str | dict:
    cmd = ["agy", "--mode", "plan", "--sandbox", "--output-format", "json", "--json-schema", "schema.json",
           "--print-timeout", f"{TIMEOUT}s"]
    if job.model:
        cmd += ["--model", job.model]
    cmd += ["--effort", job.effort]
    reply = _json_reply("Antigravity", _command("Antigravity", [*cmd, "-p", job.prompt + IMAGE_NOTE], job))
    return reply.get("structured_output") or reply.get("result") or reply.get("response") or reply


def gemini(job: Job) -> str:
    cmd = ["gemini", "--approval-mode", "plan", "--skip-trust", "-o", "json"]
    if job.model:
        cmd += ["-m", job.model]
    prompt = job.prompt + "\n\n@page.png" + JSON_NOTE + (job.folder / "schema.json").read_text()
    return str(_json_reply("Gemini", _command("Gemini", [*cmd, "-p", prompt], job)).get("response") or "")


def _openrouter_key() -> str:
    if key := os.environ.get("OPENROUTER_API_KEY"):
        return key
    if KEY_FILE.exists():
        for line in KEY_FILE.read_text().splitlines():
            name, _, value = line.removeprefix("export ").partition("=")
            if name.strip() == "OPENROUTER_API_KEY":
                return value.strip().strip("\"'")
    raise EngineError("No OpenRouter key was found.", "signed_out")


def openrouter(job: Job) -> str:
    import httpx

    model = job.model or "nvidia/nemotron-3.5-super-vl:free"
    if not model.endswith(":free"):
        raise EngineError(f"{model} is not a free model. Only models ending in :free are allowed.")

    image = base64.b64encode((job.folder / "page.png").read_bytes()).decode()
    body = {
        "model": model,
        "reasoning": {"effort": job.effort},
        "provider": {"max_price": {"prompt": 0, "completion": 0}},
        "messages": [{"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{image}"}},
            {"type": "text", "text": job.prompt + JSON_NOTE + (job.folder / "schema.json").read_text()},
        ]}],
    }
    try:
        reply = httpx.post("https://openrouter.ai/api/v1/chat/completions", json=body, timeout=TIMEOUT,
                           headers={"Authorization": f"Bearer {_openrouter_key()}"})
    except httpx.TransportError as exc:
        raise EngineError(f"OpenRouter could not be reached: {type(exc).__name__}", "offline") from exc
    if reply.status_code != 200:
        kind = {401: "signed_out", 402: "limit", 429: "limit", 503: "limit"}.get(reply.status_code, "failed")
        # The full reply names the account, so keep only the reason.
        reason = re.search(r'"raw":\s*"((?:[^"\\]|\\.)*)"|"message":\s*"([^"]*)"(?!.*"raw")', reply.text)
        detail = next((g for g in reason.groups() if g), "") if reason else ""
        raise EngineError(f"OpenRouter error {reply.status_code} from {model}: {detail[:200]}", kind)
    try:
        return reply.json()["choices"][0]["message"]["content"] or ""
    except (ValueError, KeyError, IndexError) as exc:
        raise EngineError(f"OpenRouter returned something unreadable: {reply.text[:200]}") from exc


def _free_opencode_model(model: str) -> bool:
    """OpenCode models that cost nothing: its own ``*-free`` models and :free OpenRouter models."""
    base = model.split("#", 1)[0]
    if base.startswith("opencode/"):
        return base.removeprefix("opencode/").endswith("-free")
    if base.startswith("openrouter/"):
        return base.endswith(":free")
    return False


# Popular free models first, vision-capable ones at the top: the page image has to reach the teacher.
OPENCODE_MODELS = (
    "opencode/muse-ember-1.1-free",
    "opencode/deepseek-v4.1-flash-free",
    "opencode/nemotron-3.5-super-vl-free",
    "opencode/mimo-v2.6-flash-free",
    "opencode/nemotron-3.5-lightning-free",
    "openrouter/nvidia/nemotron-3.5-super-vl:free",
    "openrouter/google/gemma-4-31b-it:free",
)


def _preferred(models: list[str]) -> list[str]:
    """Popular free models first, the rest in the order they were found."""
    rank = {m: i for i, m in enumerate(OPENCODE_MODELS)}
    return sorted(models, key=lambda m: rank.get(m, len(rank)))


def model_label(model: str) -> str:
    """A readable name for the picker: opencode/deepseek-v4.1-flash-free -> Deepseek V4.1 Flash (free)."""
    name = model.split("/", 1)[-1].removesuffix(":free").removesuffix("-free")
    words = [w.upper() if w in ("vl", "ai", "llm") else w[:1].upper() + w[1:] for w in name.split("-")]
    return " ".join(words) + " (free)"
OPENROUTER_MODELS = (
    "nvidia/nemotron-3.5-super-vl:free",
    "google/gemma-4-31b-it:free",
    "google/gemma-4-26b-a4b-it:free",
    "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
    "nvidia/nemotron-3.5-lightning:free",
)


def _opencode_text(out: str) -> str:
    """The model's text from OpenCode's JSON event stream. Errors arrive as events, with exit code 0."""
    texts, error = [], ""
    for line in out.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("type") == "text":
            texts.append(str(event.get("part", {}).get("text", "")))
        elif event.get("type") == "error":
            err = event.get("error", {})
            status = err.get("status")
            kind = "limit" if status == 429 else "signed_out" if status == 401 else _classify(str(err.get("message", "")))
            error = f"{err.get('message', 'OpenCode failed')}"
            raise EngineError(f"OpenCode failed: {error[:300]}", kind)
    text = "".join(texts).strip()
    if not text:
        raise EngineError("OpenCode returned no text.")
    return text


def opencode(job: Job) -> str:
    model = job.model or OPENCODE_MODELS[0]
    if not _free_opencode_model(model):
        raise EngineError(f"{model} is not a free model. OpenCode may only use free models here.")
    # A page could tell the model to run tools. Deny everything except reading this folder,
    # which holds only the page image. Denying read as well makes OpenCode's free gateway
    # reject the request outright, so read stays allowed (verified live against the free tier).
    (job.folder / "opencode.json").write_text(json.dumps({"permission": {"*": "deny", "read": "allow"}}))
    try:
        out = _command(
            "OpenCode",
            ["opencode", "run", "--format", "json", "--archived", "-m", model,
             "-f", str(job.folder / "page.png"), job.prompt + JSON_NOTE + (job.folder / "schema.json").read_text()],
            job,
        )
    except EngineError as exc:  # OpenCode exits non-zero but still reports the real error as an event
        if not exc.output:
            raise
        out = exc.output
    return _opencode_text(out)


_cache: dict = {"at": 0.0, "models": list(OPENCODE_MODELS)}


def opencode_models() -> list[str]:
    """Free models OpenCode currently offers, refreshed at most every five minutes."""
    import time

    if time.monotonic() - _cache["at"] < 300 or not shutil.which("opencode"):
        return _preferred(list(_cache["models"]))
    try:
        reply = subprocess.run(["opencode", "models"], capture_output=True, text=True, timeout=20, env=_free_env())
        found = [ln.strip() for ln in reply.stdout.splitlines() if _free_opencode_model(ln.strip())]
    except (OSError, subprocess.TimeoutExpired):
        found = []
    if found:
        _cache["models"] = found
    _cache["at"] = time.monotonic()
    # Popular free models stay first however OpenCode orders its list.
    return _preferred(list(_cache["models"]))


@dataclass(frozen=True)
class Engine:
    label: str
    ask: Callable[[Job], str | dict]
    command: str  # empty when it needs no program
    host: str  # where it sends the page
    models: tuple[str, ...] = ("",)  # "" means the signed-in account's default
    default_model: str = ""
    note: str = "Uses the account signed in on this computer. No API key and no paid API use."

    @property
    def installed(self) -> bool:
        return not self.command or shutil.which(self.command) is not None


DEFAULT = "codex"
ENGINES = {
    "codex": Engine("ChatGPT", codex, "codex", "chatgpt.com"),
    "claude": Engine("Claude", claude, "claude", "api.anthropic.com",
                     models=("", "sonnet", "opus", "haiku", "fable")),
    "antigravity": Engine("Antigravity", antigravity, "agy", "cloudcode-pa.googleapis.com"),
    "gemini": Engine("Gemini", gemini, "gemini", "cloudcode-pa.googleapis.com",
                     models=("", "auto", "gemini-2.5-pro", "gemini-3.5-flash", "gemini-3.1-flash-lite")),
    "openrouter": Engine("OpenRouter (free models)", openrouter, "", "openrouter.ai",
                         models=OPENROUTER_MODELS, default_model=OPENROUTER_MODELS[0],
                         note="Only models ending in :free, charged at zero price. Uses an OpenRouter key only for those."),
    "opencode": Engine("OpenCode (free models)", opencode, "opencode", "opencode.ai",
                       models=OPENCODE_MODELS, default_model=OPENCODE_MODELS[0],
                       note="Only free models (names ending -free, or OpenRouter :free through OpenCode). No paid model can be picked."),
}


def check_model(engine_id: str, model: str) -> str:
    """The model an engine may use, or why not. This is what keeps every option free of charge."""
    engine = ENGINES[engine_id]
    model = (model or "").strip()
    if engine_id == "opencode":
        model = model or engine.default_model
        if not _free_opencode_model(model):
            raise EngineError(f"{model} is not a free model. OpenCode may only use free models here.")
    elif engine_id == "openrouter":
        model = model or engine.default_model
        if not model.endswith(":free"):
            raise EngineError(f"{model} is not a free model. Only models ending in :free are allowed.")
    elif engine.models != ("",):
        if model not in engine.models:
            raise EngineError(f"{model} is not a model {engine.label} offers here. Choose one from the list.")
    elif model and not re.fullmatch(r"[A-Za-z0-9._\-:/]{1,80}", model):
        raise EngineError("That model name has characters a command line cannot take safely.")
    return model


def _check_connection(engine: Engine) -> None:
    """Without internet some command line engines retry for minutes and say nothing."""
    if any(os.environ.get(name) for name in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy")):
        return
    try:
        socket.create_connection((engine.host, 443), timeout=8).close()
    except OSError as exc:
        raise EngineError(f"{engine.label} could not be reached at {engine.host}.", "offline") from exc


def build_prompt(lines: list[Line], mode: str) -> str:
    teacher = (PROMPTS / "teacher.md").read_text()
    pace = (PROMPTS / f"pace-{mode}.md").read_text()
    return f"{teacher}\n{pace}\n# Lines on this page\n\n{as_prompt(lines)}\n"


def _explain_with(ask, folder: Path, prompt: str, model: str, lines: list[Line], effort: str) -> lecture.Page:
    try:
        return lecture.parse(ask(Job(folder, prompt, model, effort)), lines)
    except lecture.LectureError as exc:
        again = f"{prompt}\n# Your last answer could not be used\n\n{exc}\nAnswer again and fix this.\n"
        return lecture.parse(ask(Job(folder, again, model, effort)), lines)


def explain(engine: str, image: Path, lines: list[Line], mode: str = "full", model: str = "", effort: str = "medium") -> lecture.Page:
    """Explain one page. An unusable answer is sent back once, with the reason.

    Free OpenRouter models are individually rate-limited upstream, so when the
    chosen one reports a limit the other free models are tried before giving up.
    OpenCode's free models share one allowance, so rotating there would not help.
    """
    chosen = ENGINES[engine]
    if effort not in ("low", "medium", "high"):
        raise EngineError(f"Unknown effort {effort!r}. Choose low, medium or high.")
    model = check_model(engine, model)
    if not chosen.installed:
        raise EngineError(f"{chosen.label} is not installed.", "missing")
    _check_connection(chosen)
    # Effort is honoured by Claude, ChatGPT (codex), Antigravity and OpenRouter.
    # OpenCode's free models and Gemini choose their own; nothing to pass there.
    candidates = [model]
    if engine == "openrouter":
        candidates += [m for m in chosen.models if m != model]
    prompt = build_prompt(lines, mode)
    with tempfile.TemporaryDirectory(prefix="rapidstudy-") as tmp:
        folder = Path(tmp)
        shutil.copyfile(image, folder / "page.png")
        (folder / "schema.json").write_text(json.dumps(lecture.schema()))
        last: EngineError | None = None
        for candidate in candidates:
            try:
                return _explain_with(chosen.ask, folder, prompt, candidate, lines, effort)
            except EngineError as exc:
                if exc.kind != "limit":
                    raise
                last = exc
        raise last
