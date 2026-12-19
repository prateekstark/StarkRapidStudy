from app.lines import as_prompt, merge


def test_stored_text_wins_over_ocr_of_the_same_line():
    lines = merge([("₹28,840 crore", (0.1, 0.1, 0.3, 0.12))], [("28,840 crore", (0.1, 0.1, 0.3, 0.121))])
    assert [(l.text, l.source) for l in lines] == [("₹28,840 crore", "pdf")]


def test_ocr_fills_in_text_that_is_only_in_a_picture():
    lines = merge([("Footer", (0.1, 0.95, 0.3, 0.97))], [("Mind map", (0.1, 0.1, 0.3, 0.12))])
    assert {(l.text, l.source) for l in lines} == {("Mind map", "ocr"), ("Footer", "pdf")}


def test_columns_are_not_mixed():
    left = [(f"left {n}", (0.05, 0.1 + n * 0.02, 0.3, 0.115 + n * 0.02)) for n in range(3)]
    right = [(f"right {n}", (0.6, 0.1 + n * 0.02, 0.9, 0.115 + n * 0.02)) for n in range(3)]
    mixed = [line for pair in zip(left, right) for line in pair]
    assert [l.text for l in merge([], mixed)] == ["left 0", "left 1", "left 2", "right 0", "right 1", "right 2"]


def test_bullets_are_dropped_and_numbers_start_at_one():
    lines = merge([("•", (0.1, 0.1, 0.11, 0.12)), ("Aim", (0.12, 0.1, 0.2, 0.12))], [])
    assert as_prompt(lines) == "L1 [x12 y10] Aim"
