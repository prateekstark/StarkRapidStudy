"""The shape of a lecture page, and the checks made on what an AI returns."""
from __future__ import annotations

import json
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .lines import Line


class LectureError(Exception):
    """The AI's answer cannot be used. The message says why, so it can be asked again."""


class _Strict(BaseModel):
    # Every field is required and nothing extra is allowed: some engines insist on it.
    model_config = ConfigDict(extra="forbid")


class Card(_Strict):
    q: str = Field(description="A recall question that makes sense without seeing the page")
    a: str = Field(description="Short answer, using only facts printed on the page")


class Step(_Strict):
    heading: str = Field(description="2 to 6 words")
    line_ids: list[int] = Field(description="Numbers of every line this step explains, without the L")
    narration: str = Field(description="What the teacher says aloud about these lines")
    background: str = Field(description="Helpful context that is NOT printed on the page, or an empty string")
    exam_tag: Literal["prelims", "mains", "both", "none"]
    key_facts: list[str] = Field(description="0 to 4 short facts copied from the cited lines")
    card: Card


class Page(_Strict):
    title: str
    skip: bool = Field(description="True for covers, contents, adverts and blank pages")
    steps: list[Step]


def schema() -> dict:
    """Plain JSON Schema without references, which not every engine follows."""
    raw = Page.model_json_schema()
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


def parse(answer: str | dict, lines: list[Line]) -> Page:
    if isinstance(answer, str):
        start, end = answer.find("{"), answer.rfind("}")
        if start < 0 or end < start:
            raise LectureError("The answer contained no JSON object.")
        try:
            answer = json.loads(answer[start : end + 1])
        except ValueError as exc:
            raise LectureError(f"The answer was not valid JSON: {exc}") from exc
    try:
        page = Page.model_validate(answer)
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:5])
        raise LectureError(f"The answer did not match the schema: {problems}") from exc

    known = {l.id for l in lines}
    for n, step in enumerate(page.steps, start=1):
        unknown = [i for i in step.line_ids if i not in known]
        if unknown:
            raise LectureError(f"Step {n} cites lines that do not exist: {unknown}")
        if not step.line_ids and lines:
            raise LectureError(f"Step {n} cites no lines.")
        if not step.narration.strip():
            raise LectureError(f"Step {n} has no narration.")
    if not page.skip and not page.steps:
        raise LectureError("The page is not skipped but has no steps.")
    return page


_NUMBER = re.compile(r"\d+(?:,\d+)*(?:\.\d+)?")


def _numbers(text: str) -> set[str]:
    return {n.replace(",", "") for n in _NUMBER.findall(text)}


def unsupported_numbers(step: Step, lines: list[Line]) -> list[str]:
    """Numbers given as page facts that the cited lines do not contain."""
    cited = " ".join(l.text for l in lines if l.id in set(step.line_ids))
    claimed = " ".join([*step.key_facts, step.card.a])
    return sorted(_numbers(claimed) - _numbers(cited))
