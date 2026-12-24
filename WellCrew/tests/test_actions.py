"""Koçun yaptığı her iş: eylem kaydına yazılır, ana sayfadaki "Koçun yaptıkları" kartında görünür ve geri alınabilir.
Sohbette istenen menü değişikliği de burada denenir."""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from test_assistant import Scripted
from wellcrew import catalog, clock, db, memory
from wellcrew.agents import head_coach, nutrition, router
from wellcrew.rule_parser import fold
from wellcrew.services import actions, demo_data
from wellcrew.web import cards, takvim

H = {"X-WellCrew": "1"}


@pytest.fixture
def today(tb, llm):
    return demo_data.load("normal", toolbox=tb, llm=llm)


@pytest.fixture
def client():
    from wellcrew.web.server import app
    with TestClient(app) as c:
        yield c


def did() -> list[dict]:
    return cards.coach_did(clock.today())


def menu(day) -> dict[str, str]:
    """O günün menüsü: {öğün: yemek}"""
    return {m["slot"]: m["dish"] for m in takvim.day_menu(db.get_plan(clock.monday_of(day).isoformat()), day.isoformat())["meals"]}


def shopping() -> set[str]:
    return {t["title"] for t in db.task_items()}


def coming_workout(today) -> dict:
    first, last = (today + timedelta(days=1)).isoformat(), (today + timedelta(days=6)).isoformat()
    return next(e for e in db.events_between(first, last) if e["kind"] == "training")


# --- sohbette menü değişikliği -------------------------------------------------------------------------------

@pytest.mark.parametrize("text", ["bugünün menüsünü sevmedim tamamen değişir misin", "akşam yemeğini beğenmedim",
                                  "yemekler değişsin", "akşam yemeği lahmacun olsun", "yarının menüsünü değiştir"])
def test_menu_wishes_go_to_the_agent_with_tools(text):
    assert router.MENU_CHANGE.search(fold(text))


@pytest.mark.parametrize("text", ["Bugün ne yesem?", "menüde ne var", "dün menü değişti mi", "akşama ne yemek yapsam",
                                  "bugün yemekleri değiştirdim", "öğlen köfte yedim"])
def test_other_food_sentences_do_not_change_the_menu(text):
    assert not router.MENU_CHANGE.search(fold(text))


def test_whole_menu_of_today_changes_in_the_chat(tb, today, client, monkeypatch):
    """Ahmet, 24 Aralık: "bugünün menüsünü sevmedim tamamen değişir misin" dedi, sağ üstteki menü değişmedi."""
    old, list_before = menu(today), shopping()
    model = Scripted(("change_menu", {"day": today.isoformat(), "meal": "all", "dish": ""}), "Menünü değiştirdim.")
    monkeypatch.setattr("wellcrew.web.server.llm", lambda: model)
    r = client.post("/api/chat", json={"text": "bugünün menüsünü sevmedim tamamen değişir misin"}, headers=H).json()
    shown = {m["slot"]: m["dish"] for m in r["page"]["cards"]["menu"]["meals"]}
    assert shown == menu(today) and not set(shown.values()) & set(old.values())      # dört öğün de değişti, ekranda
    assert all(dish in r["reply"] for dish in shown.values())                        # cevap yeni yemekleri söyler
    assert r["page"]["cards"]["done"][0]["text"].startswith("Bugün için menüyü değiştirdim: kahvaltı ")
    assert shopping() != list_before
    # geri alınca menü ve alışveriş listesi eski hâline döner
    page = client.post(f"/api/actions/{r['action']['actionId']}/undo", json={"reason": "diger"}, headers=H).json()["page"]
    assert {m["slot"]: m["dish"] for m in page["cards"]["menu"]["meals"]} == old
    assert shopping() == list_before and page["cards"]["done"][0]["note"] == "geri aldın"


def test_one_meal_with_the_dish_the_user_wants(tb, today):
    old, tomorrow = menu(today), today + timedelta(days=1)
    model = Scripted(("change_menu", {"day": today.isoformat(), "meal": "dinner", "dish": "köfte"}), "Tamam.")
    s = head_coach.chat("akşam yemeği köfte olsun", tb, model)
    assert "öfte" in menu(today)["Akşam"] and menu(today)["Akşam"] in s["reply"]
    assert {k: v for k, v in menu(today).items() if k != "Akşam"} == {k: v for k, v in old.items() if k != "Akşam"}
    # tabloda olmayan yemek yazılmaz; araç koça önerebileceği yemekleri söyler
    before = menu(tomorrow)
    model = Scripted(("change_menu", {"day": tomorrow.isoformat(), "meal": "dinner", "dish": "sushi"}),
                     "Sushi menümde yok; yerine fırında levrek ister misin?")
    s = head_coach.chat("yarın akşam yemeği sushi olsun", tb, model)
    assert menu(tomorrow) == before and s["action_ids"] == [] and "levrek" in s["reply"]


def test_asking_again_never_brings_back_a_rejected_dish(tb, today):
    from wellcrew.services import plan_edits
    seen = [menu(today)["Akşam"]]
    for _ in range(4):
        plan_edits.change_menu(today.isoformat(), ["dinner"], "", tb)
        assert menu(today)["Akşam"] not in seen
        seen.append(menu(today)["Akşam"])


def test_disliked_food_leaves_the_rest_of_the_menu(tb, today):
    food = next(f for f in ("yumurta", "tavuk", "yoğurt") if any(
        not nutrition.dish_allowed(d, {f}) for d in menu(today).values()))
    model = Scripted(("remember", {"fact": f"{food} sevmiyorsun"}), "Tamam.")
    s = head_coach.chat(f"{food} sevmiyorum, bir daha menüye koyma", tb, model)
    assert all(nutrition.dish_allowed(d, {food}) for d in menu(today).values())
    assert len(s["action_ids"]) == 2 and any("yerine bunları koydum" in r["text"] for r in did()[:2])
    assert s["reply"].startswith(f"Tamam. Aklıma yazdım: {food.capitalize()} sevmiyorsun. Sevmediğin yemeklerin yerine")


def test_every_dish_can_be_shopped_and_eaten():
    for name, d in catalog.DISHES.items():
        kcal, protein = catalog.dish_nutrition(name)
        assert kcal > 50 and protein > 0 and d["slot"] in catalog.MEAL_SLOTS
        assert all(i in catalog.INGREDIENTS for i, _ in d["items"]), name


# --- kart her iş türünde doğru -------------------------------------------------------------------------------

def test_records_written_in_the_chat_can_be_taken_back(tb, llm, today):
    day = today.isoformat()
    for text, start, table in (("bench press 60 kg 3x8 yaptım", "Antrenmanını kaydettim", "workouts"),
                               ("kahvaltıda 2 yumurta yedim", "Yediklerini kaydettim", "meals")):
        rows = lambda: getattr(db, f"{table}_between")(day, day)            # noqa: E731
        before = [r["id"] for r in rows()]
        s = head_coach.chat(text, tb, llm)
        row = did()[0]
        assert row["text"].startswith(start) and row["canUndo"] and [row["id"]] == s["action_ids"]
        assert len(rows()) > len(before)
        assert actions.undo(row["id"], "diger", toolbox=tb)["ok"]
        assert [r["id"] for r in rows()] == before and did()[0]["undone"]


def test_feeling_and_injury_from_the_chat(tb, llm, today):
    old = db.get_checkin(today.isoformat())
    head_coach.chat("bugün çok yorgunum", tb, llm)
    row = did()[0]
    assert row["text"].startswith("Nasıl hissettiğini not ettim") and db.get_checkin(today.isoformat()) != old
    actions.undo(row["id"], "diger", toolbox=tb)
    assert db.get_checkin(today.isoformat()) == old
    s = head_coach.chat("dizim ağrıyor", tb, llm)
    assert db.get_profile()["limitations"] == ["diz"] and s["action_ids"]
    actions.undo(s["action_ids"][0], "diger", toolbox=tb, also=s["action_ids"][1:])
    assert db.get_profile()["limitations"] == [] and all(r["undone"] for r in did() if r["id"] in s["action_ids"])


def test_what_the_coach_remembers_and_forgets(tb, today):
    head_coach.chat("salı akşamları kursum var, aklında tut", tb, Scripted(
        ("remember", {"fact": "Salı akşamları kursu var"}), "Tamam."))
    row, fact = did()[0], memory.recall("bilgi")[0]
    assert "Salı akşamları kursu var" in row["text"] and row["canUndo"]
    head_coach.chat("kursu unut", tb, Scripted(("forget", {"memory_id": fact["id"]}), "Tamam."))
    assert memory.recall("bilgi") == []
    actions.undo(did()[0]["id"], "diger", toolbox=tb)                        # unuttuğunu geri al: yine aklında
    assert [m["text"] for m in memory.recall("bilgi")] == [fact["text"]]


def test_undoing_an_older_change_also_undoes_the_later_ones(tb, today):
    ev = coming_workout(today)
    day, old = ev["start"][:10], ev["start"]
    for hour in ("20:00", "20:30"):
        head_coach.chat("antrenmanımı akşama al", tb, Scripted(
            ("move_workout", {"event_id": ev["id"], "new_start": f"{day}T{hour}"}), "Tamam."))
    second, first = did()[:2]
    assert db.get_event(ev["id"])["start"] == f"{day}T20:30" and first["note"] == ""
    actions.undo(first["id"], "diger", toolbox=tb)
    assert db.get_event(ev["id"])["start"] == old                            # ilk saatine döndü
    second, first = did()[:2]
    assert (first["note"], second["note"]) == ("geri aldın", "birlikte geri alındı")
    assert not first["canUndo"] and not second["canUndo"]


def test_card_tells_what_happened_to_the_event_later(tb, today):
    ev = coming_workout(today)
    day = ev["start"][:10]
    head_coach.chat("antrenmanımı akşama al", tb, Scripted(
        ("move_workout", {"event_id": ev["id"], "new_start": f"{day}T20:00"}), "Tamam."))
    db.update_event(ev["id"], start=f"{day}T21:00", end=f"{day}T22:00")
    assert did()[0]["note"] == "saatini sonra sen değiştirdin" and did()[0]["canUndo"]
    db.delete_event(ev["id"])
    assert did()[0]["note"] == "sonra takvimden silindi" and not did()[0]["canUndo"]
    assert not any(r["undone"] for r in did()[:1])


def test_sunday_plan_is_one_row_and_old_actions_stay_readable(tb, today):
    rows = did()
    assert sum(r["text"].startswith("Haftanı planladım") for r in rows) == 1
    assert all(r["text"] and r["when"] and r["icon"] for r in rows) and len({r["id"] for r in rows}) == len(rows)
