"""Araç kullanan ajan ve uzun süreli hafıza. Dil modelinin yerine, hangi aracı çağıracağı önceden yazılmış bir
model konur; böylece döngü (düşün -> araç -> düşün -> cevap) gerçek model olmadan denenir."""
from datetime import date, datetime, timedelta

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from wellcrew import clock, db, memory, rule_parser
from wellcrew.agents import assistant, head_coach, router
from wellcrew.evaluation import agent_tasks
from wellcrew.llm import FakeLLM
from wellcrew.services import actions, demo_data
from wellcrew.web import cards


class Scripted(FakeLLM):
    """steps: sırayla verilecek cevaplar: (araç adı, değerler) ya da düz metin."""
    is_fake = False

    def __init__(self, *steps):
        self.steps, self.seen = list(steps), []

    def bind_tools(self, tools, profile="ajan"):
        return self

    def invoke(self, messages):
        self.seen.append(messages)
        step = self.steps.pop(0)
        if isinstance(step, str):
            return AIMessage(step)
        return AIMessage("", tool_calls=[{"name": step[0], "args": step[1], "id": f"c{len(self.steps)}"}])


@pytest.fixture
def workout(tb, llm):
    """Örnek haftanın yarından sonraki ilk kuvvet antrenmanı."""
    today = demo_data.load("normal", toolbox=tb, llm=llm)
    first, last = (today + timedelta(days=1)).isoformat(), (today + timedelta(days=6)).isoformat()
    return next(e for e in db.events_between(first, last) if e["kind"] == "training")


def test_agent_moves_and_adds_workouts_with_its_tools(tb, llm, workout):
    day = workout["start"][:10]
    new = f"{day}T20:30"
    model = Scripted(("read_calendar", {"start_day": day, "end_day": day}),
                     ("move_workout", {"event_id": workout["id"], "new_start": new}),
                     "Tamam, antrenmanını saat 20.30'a aldım.")
    s = head_coach.chat("antrenmanımı akşam 20:30'a al", tb, model)
    assert s["intent"] == "action" and s["reply"] == "Tamam, antrenmanını saat 20:30'a aldım."
    assert db.get_event(workout["id"])["start"] == new
    tools = [line for line in s["trace"] if line.startswith("Araç")]
    assert "etkinlik" in tools[0] and "move_workout" in tools[1]
    assert [r["node"] for r in db.last_run("chat")] == ["safety_scan", "router", "agent", "tools", "agent", "tools",
                                                        "agent", "safety_review"]
    assert actions.undo(s["action_ids"][0], "gerek_yok", toolbox=tb)["ok"]           # her değişiklik geri alınabilir
    assert db.get_event(workout["id"])["start"] == workout["start"]

    # "kuvvet antrenmanı ekle": kardiyo değil, hareketleri olan bir kuvvet antrenmanı eklenir
    day = date.fromisoformat(day)
    for name, kind, first in [("kuvvet antrenmanı", "training", "squat"), ("ek göğüs antrenmanı", "training", "bench press"),
                              ("bacak esnetme", "cardio", "bacak esnetme")]:
        model = Scripted(("add_session", {"name": name, "start": f"{day}T21:00"}), "Ekledim.")
        s = head_coach.chat(f"o güne {name} ekle", tb, model)
        event = db.get_action(s["action_ids"][0])["payload"]["event"]
        assert (event["kind"], event["details"]["exercises"][0]["name"]) == (kind, first)
        week = cards.week([event], clock.monday_of(day))["days"][day.weekday()]
        assert week["k"] == ("w" if kind == "training" else "k")                    # ana sayfadaki halkanın rengi
        asked = head_coach.chat(f"{clock.WEEKDAYS[day.weekday()].lower()} günü ne sporum var", tb, llm)["reply"]
        assert asked.startswith(f"Takvimine göre {clock.nice_date(day)} planın:") and f"21:00: {name.capitalize()}" in asked
        assert all(clock.nice_date(day) in line for line in asked.splitlines())     # yalnız sorulan gün
        assert actions.undo(s["action_ids"][0], "gerek_yok", toolbox=tb)["ok"]


def test_agent_cannot_touch_the_users_own_events_or_busy_times(tb, workout):
    day = (clock.today() + timedelta(days=1)).isoformat()
    lesson = next(e for e in db.events_between(day, day) if not e["created_by_agent"])
    model = Scripted(("move_workout", {"event_id": lesson["id"], "new_start": f"{day}T20:00"}),
                     ("move_workout", {"event_id": workout["id"], "new_start": f"{workout['start'][:10]}T20:30"}),
                     "Dersini taşıdım.", "Dersini taşıdım.")          # ikincisi, uyarıldıktan sonraki cevabı
    s = head_coach.chat("dersimi akşama taşı", tb, model)      # ders yerine antrenmanı da taşıyamaz
    assert db.get_event(lesson["id"])["start"] == lesson["start"] and s["action_ids"] == []
    assert s["reply"] == assistant.FAILED                      # yapmadığı bir işi "yaptım" diyemez

    # Model takvime bakıp "ekledim" derse bir kez uyarılır; yine eklemezse kullanıcı gerçeği görür
    day = clock.today() + timedelta(days=9)
    look = ("find_free_time", {"day": f"{day}", "minutes": 30, "near_hour": 9})
    said = "Yürüyüşünü ekledim."
    s = head_coach.chat("yürüyüş ekle", tb, Scripted(look, said, said))
    assert s["reply"] == assistant.FAILED and s["action_ids"] == []
    s = head_coach.chat("bunu unutma: pazartesi futbol oynuyorum", tb, Scripted(*["Bunu hemen not alıyorum."] * 2))
    assert s["reply"] == assistant.FAILED
    model = Scripted(look, said, ("add_session", {"name": "yürüyüş", "start": f"{day}T09:00", "minutes": 30}), said)
    s = head_coach.chat("yürüyüş ekle", tb, model)
    assert s["reply"] == said and len(s["action_ids"]) == 1
    # İkinci denemede eski "ekledim" cevapları modelin kendi mesajı gibi durmaz: taklit edecek bir örnek kalmaz
    again = assistant.second_try([HumanMessage("a"), AIMessage(said), HumanMessage("b")])
    assert assistant.claims("Hemen 17:00'ye çekiyorum.") and not assistant.claims("Cumartesi günü boş.")
    assert len(again) == 1 and f"You: {said}" in again[0].content and "new message: b" in again[0].content


def test_time_check_looks_at_the_whole_session(tb, workout):
    """Antrenman kendi saatine yakın bir saate alınabilir; bitişi başka bir etkinliğe taşan saat kabul edilmez."""
    tools = assistant.Tools(tb, FakeLLM(), clock.today())
    start = datetime.fromisoformat(workout["start"])
    later, earlier = (f"{start + timedelta(minutes=m):%Y-%m-%dT%H:%M}" for m in (30, -30))
    assert tools.check_time(later, 30, workout["id"]) == later
    for time in (later, earlier):
        with pytest.raises(ValueError, match="taken"):
            tools.check_time(time, 60)
    # Kullanıcı tek bir gün söylediyse araç başka güne bakamaz (model tarihi bir gün kaydırabiliyor)
    day = clock.today() + timedelta(days=4)
    name = clock.WEEKDAYS[day.weekday()].lower()
    tools.text = f"{name} sabah 10'a bisiklet koy"
    tools.check_day(f"{day}")
    tools.check_day(f"{clock.today()}", until=f"{day}")
    with pytest.raises(ValueError, match="Use that date"):
        tools.check_day(f"{day + timedelta(days=1)}")
    tools.text = f"{name} maçım var, başka güne koy"
    tools.check_day(f"{day + timedelta(days=1)}")

    # İki gün geçiyorsa istenen gün bulunur: "yarınki yürüyüşümü cumaya al" -> cuma (30 Aralık 2026 çarşambadır)
    for text, wanted in {
        "yarınki tempolu yürüyüşümü cuma gününe alır mısın ?": "2027-01-01",
        "Yarınki yürüyüşümü cuma akşam 8'e al": "2027-01-01",
        "Cuma günkü antrenmanımı cumartesi 16:00'ya taşı": "2027-01-02",
        "Pazardan pazartesiye al": "2027-01-04",
        "Antrenmanımı cuma akşamına kaydır": "2027-01-01",
        "Perşembe antrenmanımı bir gün ertele": None,
        "Cuma gününde olan antrenmanımı bir gün ertele": None,
        "Cuma olmaz, başka bir güne al": None,
        "Cumaya kadar antrenman koyma": None,
        "Pazartesi ve salıya yürüyüş ekle": None,                                    # iki gün birden
        "Cumaya yürüyüş ekle, pazar antrenmanımı 17:00'ye al": None,                 # iki ayrı iş
        "Yarınki yürüyüşü haftaya cumaya al": None,
    }.items():
        found = rule_parser.target_day(text, date(2026, 12, 30))
        assert (found and str(found)) == wanted, text
    old = date.fromisoformat(workout["start"][:10])
    day = next(d for d in (clock.today() + timedelta(days=i) for i in range(2, 7)) if d != old)
    was, wanted = (clock.WEEKDAYS[d.weekday()].lower() for d in (old, day))
    tools.text = f"{was} günkü antrenmanımı {wanted} gününe alır mısın?"
    for name, args in (("find_free_time", {"day": f"{day + timedelta(days=1)}"}),
                       ("move_workout", {"event_id": workout["id"], "new_start": f"{day + timedelta(days=1)}T06:00"})):
        with pytest.raises(ValueError, match=f"{day}. Use that date"):
            tools.by_name[name].invoke(args)
    tools.by_name["find_free_time"].invoke({"day": f"{day}"})


def test_free_time_follows_the_users_rules_and_says_when_a_rule_blocks_the_day(tb, workout):
    day = clock.today() + timedelta(days=9)                                         # planlanmamış hafta: gün boş
    find = assistant.Tools(tb, FakeLLM(), clock.today()).by_name["find_free_time"]
    assert find.invoke({"day": f"{day}", "minutes": 30, "near_hour": 9})[0] == f"{day}T09:00"
    memory.add("kural", "O gün antrenman koyma", rule_type="avoid_weekday", params={"weekday": day.weekday()})
    blocked = find.invoke({"day": f"{day}", "minutes": 30, "near_hour": 9})
    assert blocked.startswith("Blocked by a rule") and f"{day}T09:00" in blocked

    # Koçun sorusuna "evet" denirse kural yalnız o gün için bir kez esner
    look = ("find_free_time", {"day": f"{day}", "minutes": 30, "near_hour": 9})
    walk = lambda d: ("add_session", {"name": "yürüyüş", "start": f"{d}T09:00", "minutes": 30})
    question = "O gün antrenman istemiyordun. Yine de ekleyeyim mi?"

    # "Evet": model önce yanlış güne bakar, araç doğru günü söyler; kural o gün için sayılmaz ve yerinde kalır
    head_coach.chat("yürüyüş ekle", tb, Scripted(look, question))
    model = Scripted(walk(day + timedelta(days=1)), ("find_free_time", {"day": f"{day}", "minutes": 30}), walk(day), "Ekledim.")
    s = head_coach.chat("evet", tb, model)
    results = [str(m.content) for m in model.seen[-1] if isinstance(m, ToolMessage)]
    assert f"{day}. Use that date" in results[0] and f"{day}T09:00" in results[1] and "Blocked" not in results[1]
    assert db.get_action(s["action_ids"][0])["payload"]["event"]["start"] == f"{day}T09:00"
    assert [m["text"] for m in memory.recall("kural")] == ["O gün antrenman koyma"]
    actions.undo(s["action_ids"][0], "gerek_yok", toolbox=tb)

    # "Hayır" kuralı esnetmez; onay yalnız hemen sonraki mesajda geçerlidir
    for between in ("hayır gerek yok", "teşekkürler"):
        head_coach.chat("yürüyüş ekle", tb, Scripted(look, question))
        head_coach.chat(between, tb, Scripted("Tamam.", "Tamam."))
        model = Scripted(look, question)
        head_coach.chat("yürüyüş koy", tb, model)
        assert str(model.seen[-1][-1].content).startswith("Blocked by a rule")


def test_agent_answer_is_written_by_code_when_numbers_are_wrong(tb, workout):
    day = workout["start"][:10]
    model = Scripted(("move_workout", {"event_id": workout["id"], "new_start": f"{day}T20:30"}), "Saat 21:45'e aldım.")
    s = head_coach.chat("antrenmanı akşama al", tb, model)
    assert s["reply"].startswith("Tamam. ") and "20:30" in s["reply"]


def test_long_term_memory_is_kept_per_user_and_read_by_the_agent(tb, tmp_path):
    model = Scripted(("remember", {"fact": "Kullanıcı pazartesi akşamları futbol oynuyor."}), "Tamam, aklımda.")
    head_coach.chat("Bunu unutma: pazartesi akşamları futbol oynuyorum", tb, model)
    assert [m["text"] for m in memory.recall("bilgi")] == ["Pazartesi akşamları futbol oynuyor"]
    model = Scripted(("remember", {"fact": "pazartesi akşamları futbol oynuyor"}), "Tamam.")
    again = head_coach.chat("pazartesi akşamı futbolum olduğunu unutma", tb, model)
    assert not again["action_ids"] and len(memory.recall("bilgi")) == 1               # bildiğini yeniden yazmaz
    model = Scripted("Pazartesi akşamı futbolun var, antrenmanı salıya koyayım mı?")
    head_coach.chat("haftaya bir koşu ekle", tb, model)
    assert "Pazartesi akşamları futbol oynuyor" in model.seen[0][0].content       # uzun süreli hafıza istemde
    model = Scripted("Tamam, salıyı düşünürüm.")
    assert head_coach.chat("evet", tb, model)["intent"] == "action"                 # koçun sorusunun cevabı ajana döner
    assert "salıya koyayım mı?" in model.seen[0][-2].content                        # kısa süreli hafıza: son mesajlar
    assert head_coach.chat("evet", tb, Scripted("Süper."))["intent"] == "ask"       # koç bir şey sormadıysa sohbettir
    from wellcrew import config
    with config.as_user(tmp_path / "users" / "2"):                                  # başka kullanıcı göremez
        db.init_db()
        assert memory.recall() == []


def test_agent_answers_what_it_knows_from_profile_and_memory(tb):
    memory.add("bilgi", "Pazartesi akşamları futbol oynuyor.")
    reply = "Hedefin kas kazanmak, haftada 4 gün çalışıyorsun. Pazartesi akşamları futbol oynadığını not ettim."
    model = Scripted(reply)
    s = head_coach.chat("Benim hakkımda ne biliyorsun?", tb, model)
    assert s["intent"] == "ask" and s["reply"] == reply                    # iş istenmedi: "not ettim" diyebilir
    assert "goal kas, 4 workouts a week" in model.seen[0][0].content


def test_agent_reads_the_calendar_and_answers_with_a_list(tb, workout):
    day, time = workout["start"][:10], workout["start"][11:]
    model = Scripted(("read_calendar", {"start_day": day, "end_day": day}),
                     f"**O gün** takviminde şunlar var:\n- {time} antrenman\n- 23:59 uydurma etkinlik")
    s = head_coach.chat("Takvimimde o gün ne var?", tb, model)
    assert s["reply"] == f"O gün takviminde şunlar var:\n- {time} antrenman"          # takvimde olmayan saat silindi


def test_router_sends_requests_to_the_agent_not_past_events(llm):
    for text in ["Yarınki bacak antrenmanımı akşam 8'e al", "cuma antrenmanını iptal et", "yarın 30 dk yürüyüş ekle",
                 "antrenmanımı cumartesiye taşır mısın", "çakışan antrenmanları boş saate taşı", "bunu unutma: sabahları spor yapamıyorum",
                 "bugünkü antrenmanı hafiflet", "sabah antrenmanlarını sevmiyorum"]:
        assert router.route(text, llm)["intent"] == "action", text
    for text in ["hakkımda ne biliyorsun?", "takvimimde bu hafta sonu ne var?", "ne zaman maçım var, biliyor musun?",
                 "Hedeflerim neler?", "Benim hedefim nedir?", "neler yapabilirsin?", "şu an saat kaç", "bugün günlerden ne"]:
        assert router.route(text, Scripted())["intent"] == "ask", text
    for text, want in {"neden taşıdın?": "why", "bu hafta ne değiştirdin?": "why", "neler yapabilirsin?": "other",
                       "bugün bir şeyi değiştirdin mi?": "why", "kendinizden bahseder misiniz?": "other",
                       "adım hedefim ne?": "data", "hedefime ne kadar yakınım?": "insight",
                       "sağlıklı bir kahvaltı öner": "food", "bench press 60 kg 3x8 yaptım": "log", "bugün ne yesem?": "food",
                       "dizim ağrıyor": "injury", "belim iyileşti": "injury", "bacaklarım ağrıyor": "checkin",
                       "HRV nedir?": "meaning", "haftamı planla": "plan", "bugün antrenman yapmalı mıyım?": "plan",
                       "antrenmana gideyim mi?": "plan", "cumartesi günü ne sporum var": "plan",
                       "yarın antrenmanım var mı?": "plan", "cuma antrenmanım var ama yorgunum": "checkin", "haftada kaç gün antrenman yapmalıyım?": "question",
                       "bugün antrenmandan önce kahve içmeli miyim?": "question",
                       "bu hafta antrenmanlarım ne zaman?": "plan", "derslerimle çakışan antrenman var mı?": "plan",
                       "programıma ne eklemeliyim?": "question"}.items():
        assert router.route(text, llm)["intent"] == want, text


def test_task_audit_looks_at_what_changed_not_at_what_was_said(tmp_path):
    """İş denetimi: "taşıdım" demek yetmez, takvimde gerçekten taşınmış olmalı."""
    tasks = [(["Perşembe günkü dersimi cumaya taşı"], []),
             (["Yarın akşam 8'e 30 dakikalık yürüyüş ekle"], [("eklendi", "*ürüyüş*", agent_tasks.WED, "20:00")])]
    model = Scripted("Dersini cumaya taşıdım.", "Dersini cumaya taşıdım.",      # ikincisi, uyarıldıktan sonraki cevabı
                     ("add_session", {"name": "yürüyüş", "start": f"{demo_data.demo_day() + timedelta(days=1)}T20:00",
                                      "minutes": 30}), "Yürüyüş eklendi.")
    rows = agent_tasks.run(model, tasks, tmp_path)
    assert [r["doğru"] for r in rows] == [True, True]                      # ders yerinde kaldı; yürüyüş eklendi
    assert rows[1]["araçlar"] == ["add_session"] and rows[1]["değişen"][0][0] == "eklendi"
    model = Scripted("Yürüyüşü ekledim.", "Yürüyüşü ekledim.")
    assert not agent_tasks.run(model, tasks[1:], tmp_path)[0]["doğru"]
    assert "Doğru yapılan: 0/1" in (tmp_path / "ajan_isleri.md").read_text(encoding="utf-8")
