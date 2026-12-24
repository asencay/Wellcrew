from datetime import date, timedelta

import pytest

from wellcrew import clock, config, db, memory
from wellcrew.agents import checks, head_coach, nutrition, recovery, safety
from wellcrew.agents.calendar_agent import CalendarAgent
from wellcrew.services import actions, demo_data, learning


def test_readiness_low_and_normal():
    day = date(2026, 3, 10)
    metrics = [{"date": (day - timedelta(days=i)).isoformat(), "hrv_ms": 55 + (i % 3), "resting_hr": 58,
                "sleep_hours": 7.5} for i in range(1, 31)]
    normal = recovery.compute(day, metrics + [{"date": day.isoformat(), "hrv_ms": 56, "resting_hr": 58,
                                               "sleep_hours": 7.5}])
    low = recovery.compute(day, metrics + [{"date": day.isoformat(), "hrv_ms": 38, "resting_hr": 64,
                                            "sleep_hours": 5.0}])
    assert not normal["low"] and normal["score"] > 60
    assert low["low"] and low["score"] < config.READINESS_LOW
    assert recovery.compute(day, [])["score"] is None


# Örnek günler ve sabah kontrolünün yapması gereken değişiklikler
SCENARIOS = {"normal": [], "dusuk_gun": ["create_event", "move_event"], "uc_dusuk_gun": ["change_events"],
             "kacirilan": ["move_event"]}


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_morning_check_acts_as_expected(scenario, tb, llm):
    demo_data.load(scenario, toolbox=tb, llm=llm)
    r = head_coach.morning(toolbox=tb, llm=llm)
    assert sorted(db.get_action(a)["action_type"] for a in r["action_ids"]) == SCENARIOS[scenario]


def test_direction_slip_catches_reversed_measurements():
    explain = ["HRV bugün 38 ms, 30 günlük ortalaman 52 ms (normalin altında).",
               "Dinlenik nabız 63, ortalaman 56 (yüksek).", "Uyku 5 sa 48 dk (7 saatin altında)."]
    assert checks.direction_slip("HRV'n ve dinlenik nabzın yüksek, uykun da kısa kalmış.", explain)
    assert checks.direction_slip("Dinlenik nabzın düşük.", explain)
    assert not checks.direction_slip("HRV'n ortalamanın altında, dinlenik nabzın yüksek ve uykun kısa.", explain)
    assert not checks.direction_slip("HRV'n düşük ve dinlenik nabzın yüksek; vücudun yorgun görünüyor.", explain)


def test_morning_uses_measurements_when_model_reverses_hrv(tb, llm):
    from wellcrew.llm import FakeLLM

    class Reversed(FakeLLM):
        is_fake = False

        def chat(self, messages, profile="aciklama", num_predict=None):
            return "HRV'n ve dinlenik nabzın yüksek, uykun da kısa kalmış."

    demo_data.load("dusuk_gun", toolbox=tb, llm=llm)
    text = head_coach.morning(toolbox=tb, llm=Reversed(), force=True)["notification"]
    assert "HRV bugün" in text and "nabzın yüksek" not in text


def test_undo_restores_calendar_and_learns(tb, llm):
    demo_data.load("dusuk_gun", toolbox=tb, llm=llm)
    r = head_coach.morning(toolbox=tb, llm=llm)
    move_id = next(a for a in r["action_ids"] if db.get_action(a)["action_type"] == "move_event")
    before = db.get_action(move_id)["payload"]
    res = actions.undo(move_id, "iyi_hissediyorum", toolbox=tb, llm=llm)
    assert res["ok"] and res["learned"]
    assert db.get_event(before["event_id"])["start"] == before["old_start"]
    assert all(db.get_action(a)["status"] == "undone" for a in r["action_ids"])   # bağlı hafif seans da gitti
    assert learning.constraints()["readiness_offset"] == -5


def test_time_rule_after_two_undos(tb, llm):
    demo_data.load("normal", toolbox=tb, llm=llm)
    today = demo_data.demo_day()
    head_coach.weekly(today, tb, llm)
    evening = [a for a in db.list_actions(100) if a["action_type"] == "create_event" and a["status"] == "done"
               and int(a["payload"]["event"]["start"][11:13]) >= 17][:2]
    for a in evening:
        actions.undo(a["id"], "saat_uymuyor", toolbox=tb, llm=llm)
    assert "evening" in learning.constraints()["avoid_slots"]
    r = head_coach.weekly(today, tb, llm)
    starts = [s["start"] for s in r["training"]["sessions"] if s.get("start")]
    assert starts and all(int(s[11:13]) < 17 for s in starts)


def test_rule_for_one_evening_does_not_block_the_others(tb, llm):
    """"Pazartesi akşamları futbol oynuyorum": yalnız pazartesi akşamı boş bırakılır."""
    for _ in range(2):
        assert learning.rule_from_text("Pazartesi akşamları futbol oynuyorum", llm) == (
            "Pazartesi akşam saatlerine antrenman koyma")
    assert len(learning.rules()) == 1                                         # aynı kural ikinci kez yazılmaz
    monday, cal = clock.next_monday(clock.today()), CalendarAgent(tb, "pazar", "")
    hours = {day: [int(s[11:13]) for s in cal.free_slots(monday + timedelta(days=day), 60, learning.constraints(), 18)]
             for day in (0, 1)}
    assert hours[0] and max(hours[0]) < 17 and 18 in hours[1]


def test_memory_off_ignores_rules():
    memory.add("kural", "x", rule_type="avoid_slot", params={"slot": "evening"})
    db.set_setting("memory_enabled", False)
    assert learning.constraints()["avoid_slots"] == set()


def test_weekly_reflection_fixes_unsafe_target(tb, llm):
    demo_data.load("normal", toolbox=tb, llm=llm)
    db.save_profile({"goal": "kilo_ver", "target_weight_kg": 60, "weeks_to_target": 4})
    r = head_coach.weekly(demo_data.demo_day(), tb, llm)
    tg = r["nutrition"]["targets"]
    assert r["tries"] >= 1
    assert tg["kcal"] >= config.MIN_KCAL
    assert tg["weekly_change_kg"] >= -config.MAX_LOSS_KG_PER_WEEK - 0.01
    assert any("Güvenlik denetçisi planı geri gönderdi" in t for t in r["trace"])


def test_targets_formula():
    p = dict(db.DEFAULT_PROFILE)
    t = nutrition.targets(p)
    bmr = 10 * 75 + 6.25 * 178 - 5 * 22 + 5
    assert t["bmr"] == round(bmr)
    assert t["protein_g"] == round(1.6 * 75)


def test_safety_red_flags_and_reply_review():
    assert safety.rule_red_flag("Koşarken göğsümde sıkışma oldu")
    assert safety.rule_red_flag("Göğüs ağrım yok, sadece kaslarım yorgun") is None
    assert safety.rule_red_flag("Bacaklarım çok ağrıyor") is None
    assert "doktor" not in safety.review_reply("Dinlen. Bir doktora görün. Su iç.")
    assert "112" in safety.review_reply("Bu bir kalp hastalığı tanısı olabilir")
    fine = "Yumurta sarısı kalp hastalığı riskini artırmaz."                    # genel bilgi: teşhis değil
    assert safety.review_reply(fine + " Sen hastasın.") == fine
    cited = fine + "\n\nKaynak: Amerikan Spor Hekimliği Koleji; T.C. Sağlık Bakanlığı"       # kaynak satırı kesilmez
    assert safety.review_reply(cited) == cited


def test_grounding_check_rejects_invented_numbers():
    from wellcrew.agents.checks import clean_citations, first_sentences, grounded
    assert not grounded("Saat 23:59'da", {"id": "a59b23c1d", "start": "2026-12-26T18:00"})        # numaradaki rakamlar sayılmaz
    assert grounded("Saat 18:00'de", {"id": "a59b23c1d", "start": "2026-12-26T18:00"})
    facts = {"skor": 27, "açıklama": ["HRV 38 ms, ortalama 56 ms", "Uyku 5.8 saat"]}
    assert grounded("Skorun 27, HRV'n 38 ms; uykun 5,8 saat.", facts)
    assert not grounded("Dün gece 6 saatten az uyumuşsun.", facts)
    assert first_sentences("Bir. İki! Üç? Yarım kal", 2) == "Bir. İki!"
    assert clean_citations("Günde 120 g protein[g2] al [2].") == "Günde 120 g protein al [2]."
    assert (clean_citations("120 g almalısın [2, Kullanıcı Verisi]. Dün 88 g aldın [Kullanıcı Verisi].")
            == "120 g almalısın [2]. Dün 88 g aldın.")


def test_should_i_train_today(tb, llm):
    """Cevap genel bilgiyle değil, bugünün skoruna ve takvime bakılarak verilir."""
    today = demo_data.load("dusuk_gun", toolbox=tb, llm=llm)
    head_coach.morning(today, tb, llm, force=True)
    reply = head_coach.chat("Bugün antrenman yapmalı mıyım?", tb, llm)["reply"]
    assert reply.startswith("Bugün ağır antrenman yapma") and "taşıdım" in reply and "Hafif seans" in reply
    moved = next(a["payload"] for a in db.list_actions(5) if a["action_type"] == "move_event")
    db.update_event(moved["event_id"], start=moved["new_start"][:11] + "21:00", end=moved["new_start"][:11] + "22:00")
    for question in ("Bugün antrenman yapmalı mıyım?", "Neden taşıdın?"):                    # son saati söyler
        assert "21:00 saatine taşıdım" in head_coach.chat(question, tb, llm)["reply"]
    demo_data.load("normal", toolbox=tb, llm=llm)
    assert "hazırsın" in head_coach.chat("Bugün spor yapayım mı?", tb, llm)["reply"].lower()


def test_what_did_you_change_this_week(tb, llm):
    demo_data.load("dusuk_gun", toolbox=tb, llm=llm)
    r = head_coach.morning(toolbox=tb, llm=llm)
    reply = head_coach.chat("Bu hafta ne değiştirdin?", tb, llm)["reply"]
    assert reply.startswith("Bu hafta yaptıklarım:\n- Haftanın planını yaptım: takvime") and "saatine taşıdım" in reply
    reply = head_coach.chat("Bugün neleri değiştirdin?", tb, llm)["reply"]                     # yalnız bugünün işleri
    assert reply.startswith("Bugün yaptıklarım:\n- ") and "saatine taşıdım" in reply and "Haftanın planını" not in reply
    actions.undo(r["action_ids"][0], "gerek_yok", toolbox=tb, llm=llm)
    assert "(geri alındı)" in head_coach.chat("Bu hafta ne değiştirdin?", tb, llm)["reply"]
