"""Reading, recall, the cheat sheet, search, new cards a day, and trying again after a limit."""
import time

import pytest
from test_app import add, client, until, voiced, world  # noqa: F401  (fixtures)

from app import engines, lecture, prepare


def write(client, doc, page, mode="quick", title="Jute", facts=("120 jute mills",), narration="West Bengal is the hub.", skip=False):
    step = {"heading": "Reach of jute", "line_ids": [1], "narration": narration, "background": "", "exam_tag": "prelims",
            "key_facts": list(facts), "card": {"q": f"Hub on page {page}?", "a": "West Bengal"}}
    client.app.state.store.save_lecture(doc, page, mode, "codex", lecture.Page(title=title, skip=skip, steps=[] if skip else [lecture.Step(**step)]))


def test_sheet_lists_each_fact_once_and_leaves_out_bare_labels(client):
    doc = add(client)["id"]
    write(client, doc, 1, facts=["120 jute mills", "120 Jute Mills.", "Slope Protection", "Jute", "It is cheap and strong"])
    write(client, doc, 2, skip=True)
    pages = client.get(f"/api/docs/{doc}/sheet").json()["pages"]
    assert [(p["page"], [f["text"] for f in p["facts"]]) for p in pages] == [(1, ["120 jute mills", "It is cheap and strong"])]


def test_the_other_pace_fills_pages_that_are_missing(client):
    doc = add(client)["id"]
    write(client, doc, 1, "quick", title="quick one")
    write(client, doc, 1, "full", title="full one")
    write(client, doc, 2, "full", title="full two")
    assert [(p["title"], p["mode"]) for p in client.get(f"/api/docs/{doc}/sheet").json()["pages"]] == [("quick one", "quick"), ("full two", "full")]


def test_recall_asks_what_the_lectures_ask_and_keeps_only_the_missed(client):
    doc = add(client)["id"]
    for page in (1, 2, 3):
        write(client, doc, page)
    items = client.get(f"/api/docs/{doc}/recall?first=2&last=3").json()["items"]
    assert [(i["page"], i["q"], i["kept"]) for i in items] == [(2, "Hub on page 2?", False), (3, "Hub on page 3?", False)]
    kept = client.post(f"/api/docs/{doc}/pages/2/cards/from-lecture", json={"mode": "quick", "steps": [0]}).json()
    assert kept["added"] == 1
    assert client.post(f"/api/docs/{doc}/pages/3/cards/from-lecture", json={"mode": "quick", "steps": []}).json()["added"] == 0
    assert [i["kept"] for i in client.get(f"/api/docs/{doc}/recall?first=2&last=3").json()["items"]] == [True, False]
    assert client.post(f"/api/docs/{doc}/recall", json={"total": 2}).status_code == 204
    assert client.get("/api/stats").json()["today"]["cards"] == 2


def test_search_finds_steps_first_then_pages(client):
    doc = add(client)["id"]
    until(client, doc, voiced)  # page 1 is read from the PDF: "7 things"
    write(client, doc, 1, narration="West Bengal is the hub.")
    found = client.get("/api/search", params={"q": "bengal HUB"}).json()
    assert [(f["kind"], f["page"], f["title"]) for f in found] == [("lecture", 1, "Reach of jute")]
    assert client.get("/api/search", params={"q": "7 things"}).json()[0]["kind"] == "page"
    assert client.get("/api/search", params={"q": "bengal nowhere"}).json() == []
    assert client.get("/api/search", params={"q": "  "}).json() == []


def test_studied_pages_count_once_a_day(client):
    doc = add(client)["id"]
    until(client, doc, voiced)
    assert client.get("/api/stats").json()["today"]["pages"] == 0, "opening a page is not studying it"
    for _ in range(2):
        client.post(f"/api/docs/{doc}/pages/1/studied")
    assert client.get("/api/stats").json()["today"]["pages"] == 1
    assert client.get(f"/api/docs/{doc}").json()["studied"] == 1
    assert [p["studied"] for p in client.get(f"/api/docs/{doc}/progress").json()["pages"]] == [True, False, False, False, False]


def test_new_cards_come_a_few_a_day(client):
    doc = add(client)["id"]
    for page in range(1, 6):
        write(client, doc, page)
        client.post(f"/api/docs/{doc}/pages/{page}/cards/from-lecture", json={"mode": "quick"})
    assert client.patch("/api/preferences", json={"new_per_day": 2}).json() == {"new_per_day": 2}
    due = client.get("/api/revision").json()["due"]
    assert len(due) == 2 == client.get(f"/api/docs/{doc}").json()["due"]
    client.post(f"/api/cards/{due[0]['id']}/grade", json={"grade": 2})
    assert len(client.get("/api/revision").json()["due"]) == 1, "a card begun today uses up one of today's places"
    assert client.patch("/api/preferences", json={"new_per_day": -1}).status_code == 422


def test_a_limit_is_tried_again_by_itself(client, world, monkeypatch):
    monkeypatch.setitem(prepare.RETRY, "limit", 0.5)
    world.problem = ("codex", engines.EngineError("usage limit", "limit"))
    doc = add(client)["id"]
    state = until(client, doc, lambda s: s["status"] == "trouble")
    assert state["retry_in"] is not None and "again" not in state
    world.problem = None
    until(client, doc, voiced)


def test_a_sign_in_problem_waits_for_the_student(client, world):
    world.problem = ("codex", engines.EngineError("please log in", "signed_out"))
    doc = add(client)["id"]
    assert until(client, doc, lambda s: s["status"] == "trouble")["retry_in"] is None


@pytest.mark.parametrize("path", ["sheet", "recall", "progress"])
def test_unknown_documents(client, path):
    assert client.get(f"/api/docs/0000000000000000/{path}").status_code == 404
