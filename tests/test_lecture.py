import json

import pytest

from app import lecture
from app.lines import Line

LINES = [Line(id=1, text="Outlay of 28,840 crore", box=(0, 0, 1, 0.1), source="ocr"),
         Line(id=2, text="(2023–24)", box=(0, 0.1, 1, 0.2), source="ocr")]


def answer(**changes):
    step = {"heading": "Outlay", "line_ids": [1, 2], "narration": "Money set aside.", "background": "",
            "exam_tag": "prelims", "key_facts": ["₹28,840 crore"], "card": {"q": "Outlay?", "a": "₹28,840 crore"}}
    return {"title": "UDAN", "skip": False, "steps": [{**step, **changes}]}


def test_good_answer_is_read_even_inside_a_code_fence():
    page = lecture.parse(f"```json\n{json.dumps(answer())}\n```", LINES)
    assert page.steps[0].line_ids == [1, 2]


@pytest.mark.parametrize("changes", [{"line_ids": [9]}, {"line_ids": []}, {"narration": " "}, {"exam_tag": "gs3"}])
def test_unusable_steps_are_refused(changes):
    with pytest.raises(lecture.LectureError):
        lecture.parse(answer(**changes), LINES)


@pytest.mark.parametrize("text", ["", "Sorry, I cannot.", "{broken"])
def test_text_that_is_not_json_is_refused(text):
    with pytest.raises(lecture.LectureError):
        lecture.parse(text, LINES)


def test_page_without_steps_must_be_skipped():
    with pytest.raises(lecture.LectureError):
        lecture.parse({"title": "x", "skip": False, "steps": []}, LINES)
    assert lecture.parse({"title": "Cover", "skip": True, "steps": []}, LINES).skip


def test_numbers_missing_from_the_cited_lines_are_reported():
    good = lecture.parse(answer(), LINES).steps[0]
    bad = lecture.parse(answer(key_facts=["₹28,480 crore"]), LINES).steps[0]
    assert lecture.unsupported_numbers(good, LINES) == []
    assert lecture.unsupported_numbers(bad, LINES) == ["28480"]


def test_schema_has_no_references():
    assert "$ref" not in json.dumps(lecture.schema())
