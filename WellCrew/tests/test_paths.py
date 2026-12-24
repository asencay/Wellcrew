"""Yeni başlayan ve sakatlık yolu: program kullanıcının seviyesine ve zorlanan bölgelerine göre değişir."""
from datetime import timedelta

from wellcrew import catalog, db
from wellcrew.agents import head_coach, limits, safety, training
from wellcrew.services import actions, demo_data, learning


def plan(tb, **profile):
    return training.plan_week({**db.DEFAULT_PROFILE, **profile}, learning.constraints(), tb)


def names(p):
    return {e["name"] for s in p["sessions"] for e in s["exercises"]}


def test_every_exercise_has_a_description_and_known_loads():
    assert set(catalog.HOW) == set(catalog.EXERCISES)
    assert set(catalog.LOADS) == set(catalog.AREAS)
    assert catalog.risky(catalog.AREAS) <= set(catalog.EXERCISES)


def test_beginner_gets_a_small_easy_program_that_grows(tb):
    p = plan(tb, level="yeni", training_days=5)
    strength = [s for s in p["sessions"] if s["kind"] == "training"]
    assert len(strength) == 3 and all(e["sets"] == 2 for s in strength for e in s["exercises"])
    assert not names(p) & {"deadlift", "squat", "barbell row"}
    assert p["aerobic_minutes"] == 60
    beginner = {"level": "yeni"}
    assert training.aerobic_goal(beginner, 60) == 80 and training.aerobic_goal(beginner, 400) == 150
    issues = safety.review_week_plan(p, {"targets": {"kcal": 2500, "protein_g": 120, "weekly_change_kg": 0}},
                                     {**db.DEFAULT_PROFILE, "level": "yeni"})
    assert [i["severity"] for i in issues] == ["info"]           # 60 dakika yeni başlayan için engel değil


def test_program_never_loads_a_limited_area(tb):
    for area in catalog.AREAS:
        for equipment in ("salon", "dambil", "ekipmansiz"):
            for level in ("yeni", "duzenli"):
                p = plan(tb, limitations=[area], equipment=equipment, level=level)
                assert not names(p) & catalog.risky([area]), (area, equipment)
                assert all(s["exercises"] for s in p["sessions"]), (area, equipment)


def test_injury_message_changes_the_calendar_and_can_be_undone(tb, llm):
    today = demo_data.load("normal", toolbox=tb, llm=llm)

    def week():
        evs = db.events_between(today.isoformat(), (today + timedelta(days=6)).isoformat())
        return {x["name"] for e in evs if e["created_by_agent"] for x in e["details"].get("exercises") or []}
    assert "squat" in week()
    s = head_coach.chat("dizim ağrıyor", tb, llm)
    assert s["intent"] == "injury" and "squat: yerine" in s["reply"] and "doktor" not in s["reply"]
    assert not week() & catalog.risky(["diz"]) and db.get_profile()["limitations"] == ["diz"]
    actions.undo(s["action_ids"][0], "gerek_yok", toolbox=tb)
    assert "squat" in week() and db.get_profile()["limitations"] == []
    head_coach.chat("dizim ağrıyor", tb, llm)
    assert "kaldırdım" in head_coach.chat("dizim iyileşti", tb, llm)["reply"]
    assert db.get_profile()["limitations"] == []


def test_injury_words():
    assert limits.parse("Omzum sakat, ne yapayım?") == ("add", "omuz")
    assert limits.parse("bel fıtığım var") == ("add", "bel")
    assert limits.parse("ayak bileğimi burktum") == ("add", "ayak_bilegi")
    assert limits.parse("diz ağrım geçti") == ("remove", "diz")
    assert limits.parse("squat dizlere zararlı mı?") is None
    assert limits.parse("akşam dizi izledim") is None


def test_a_chest_press_is_replaced_with_another_chest_press(tb):
    exercises = [{"name": n, "sets": 3} for n in ("bench press", "lateral raise")]
    _, changes = training.avoid_risky(exercises, {**db.DEFAULT_PROFILE, "limitations": ["omuz"]}, learning.constraints())
    assert changes == [("bench press", "floor press"), ("lateral raise", "triceps pushdown")]
