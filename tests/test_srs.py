import pytest

from app.srs import DAY, RELEARN, grade

NOW = 1_800_000_000_000


@pytest.mark.parametrize("g, days", [(1, 1), (2, 1), (3, 3)])
def test_new_card(g, days):
    assert grade(None, g, NOW)["due"] == NOW + days * DAY


def test_again_comes_back_in_ten_minutes_and_counts_a_lapse():
    card = grade(grade(None, 2, NOW), 0, NOW)
    assert (card["due"], card["ivl"], card["lapses"], card["reps"]) == (NOW + RELEARN, 0, 1, 2)
    assert card["ease"] == pytest.approx(2.3)


def test_good_grows_by_ease_and_halves_round_up_as_in_javascript():
    card = {"ease": 2.5, "ivl": 1, "due": 0, "reps": 1, "lapses": 0, "first": 0}
    assert grade(card, 2, NOW)["ivl"] == 3  # 2.5 days: Python's round() would say 2


def test_limits():
    worn = {"ease": 1.3, "ivl": 300, "due": 0, "reps": 9, "lapses": 4, "first": 0}
    assert grade(worn, 0, NOW)["ease"] == 1.3
    assert grade(worn, 2, NOW)["ivl"] == 365
    assert grade({**worn, "ease": 3.2}, 3, NOW)["ease"] == 3.2
