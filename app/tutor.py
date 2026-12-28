"""Interactive tutor Q&A and MCQ quiz generation, using the same free engines."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import engines
from .lines import Line, as_prompt

PROMPTS = Path(__file__).with_name("prompts")


class QuizError(Exception):
    """The AI's quiz answer could not be used."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class QuizQuestion(_Strict):
    q: str = Field(description="A clear UPSC-style multiple-choice question")
    options: list[str] = Field(min_length=4, max_length=4, description="Exactly 4 distinct options")
    correct: int = Field(ge=0, le=3, description="0-based index of the correct option")
    explanation: str = Field(description="1 to 2 concise sentences explaining the answer from the page")
    exam_tag: Literal["prelims", "mains", "both", "none"]


class Quiz(_Strict):
    title: str = Field(description="Short title for this page quiz")
    questions: list[QuizQuestion] = Field(min_length=1, max_length=8)


def quiz_schema() -> dict:
    """Plain inlined JSON Schema without $ref, for engines that do not resolve references."""
    raw = Quiz.model_json_schema()
    defs = raw.pop("$defs", {})

    def inline(node):
        if isinstance(node, dict):
            if "$ref" in node:
                return inline(defs[node["$ref"].rsplit("/", 1)[1]])
            return {
                k: ({name: inline(p) for name, p in v.items()} if k == "properties" else inline(v))
                for k, v in node.items()
                if k != "title" or isinstance(v, dict)
            }
        return [inline(n) for n in node] if isinstance(node, list) else node

    return inline(raw)


def parse_quiz(answer: str | dict) -> Quiz:
    if isinstance(answer, str):
        start, end = answer.find("{"), answer.rfind("}")
        if start < 0 or end < start:
            raise QuizError("The answer contained no JSON object.")
        try:
            answer = json.loads(answer[start : end + 1])
        except ValueError as exc:
            raise QuizError(f"The answer was not valid JSON: {exc}") from exc
    try:
        quiz = Quiz.model_validate(answer)
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:5])
        raise QuizError(f"The quiz did not match the schema: {problems}") from exc
    for i, item in enumerate(quiz.questions, start=1):
        if not item.q.strip():
            raise QuizError(f"Question {i} is empty.")
        if any(not o.strip() for o in item.options):
            raise QuizError(f"Question {i} has an empty option.")
    return quiz


def _text_reply(raw: str | dict) -> str:
    if isinstance(raw, dict):
        for key in ("answer", "response", "result", "text"):
            if raw.get(key):
                return str(raw[key]).strip()
        return json.dumps(raw, ensure_ascii=False)
    text = str(raw).strip()
    if text.startswith("{") and text.endswith("}"):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict) and parsed.get("answer"):
                return str(parsed["answer"]).strip()
        except ValueError:
            pass
    return text


def build_tutor_prompt(
    lines: list[Line],
    question: str,
    history: list[dict] | None = None,
    step_context: str = "",
) -> str:
    system = (PROMPTS / "tutor.md").read_text()
    parts = [system, "# Lines on this page", "", as_prompt(lines) or "(No text lines detected; rely on the image.)"]
    if step_context:
        parts += ["", "# Current step the student is viewing", "", step_context]
    if history:
        recent = history[-6:]
        parts += ["", "# Earlier Q&A on this page", ""]
        for msg in recent:
            who = "Student" if msg["role"] == "user" else "Tutor"
            parts.append(f"{who}: {msg['content']}")
    parts += ["", "# Student's question", "", question.strip()]
    return "\n".join(parts) + "\n"


def build_quiz_prompt(lines: list[Line], mode: str = "quick") -> str:
    system = (PROMPTS / "quiz.md").read_text()
    count = "3 questions" if mode == "quick" else "4 to 5 questions"
    return (
        f"{system}\n# Target length\n\nGenerate {count}.\n\n"
        f"# Lines on this page\n\n{as_prompt(lines) or '(No text lines detected; rely on the image.)'}\n"
    )


def ask_tutor(
    engine: str,
    image: Path,
    lines: list[Line],
    question: str,
    history: list[dict] | None = None,
    step_context: str = "",
    model: str = "",
    effort: str = "medium",
) -> str:
    """Ask a follow-up question about one page using the document's free engine."""
    prompt = build_tutor_prompt(lines, question, history=history, step_context=step_context)
    answer_schema = {
        "type": "object",
        "additionalProperties": False,
        "required": ["answer"],
        "properties": {"answer": {"type": "string", "description": "Your direct tutor response to the student"}},
    }
    raw = engines.run_free(engine, image, prompt, model=model, effort=effort, schema_dict=answer_schema)
    text = _text_reply(raw)
    if not text:
        raise engines.EngineError("The tutor returned an empty answer.")
    return text


def generate_quiz(
    engine: str,
    image: Path,
    lines: list[Line],
    mode: str = "quick",
    model: str = "",
    effort: str = "medium",
) -> Quiz:
    """Generate a grounded UPSC-style MCQ quiz for one page using the free engine."""
    prompt = build_quiz_prompt(lines, mode=mode)
    schema = quiz_schema()
    raw = engines.run_free(engine, image, prompt, model=model, effort=effort, schema_dict=schema)
    try:
        return parse_quiz(raw)
    except QuizError as exc:
        again = f"{prompt}\n# Your last answer could not be used\n\n{exc}\nAnswer again and fix this.\n"
        raw2 = engines.run_free(engine, image, again, model=model, effort=effort, schema_dict=schema)
        return parse_quiz(raw2)
