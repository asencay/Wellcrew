from wellcrew import db
from wellcrew.agents import head_coach, nutrition
from wellcrew.services import demo_data


def test_chat_log_question_and_emergency(tb, llm):
    today = demo_data.load("normal", toolbox=tb, llm=llm)
    s = head_coach.chat("Bugün bench press 60 kg 3x8 yaptım", tb, llm)
    assert "Kaydettim" in s["reply"]
    assert any(w["name"] == "bench press" and w["source"] == "chat"
               for w in db.workouts_between(today.isoformat(), today.isoformat()))
    s = head_coach.chat("Günde ne kadar protein almalıyım?", tb, llm)
    assert "Kaynak:" in s["reply"]
    s = head_coach.chat("Antrenmanda göğsümde baskı hissettim", tb, llm)
    assert "112" in s["reply"]
    cancelled = [e for e in db.events_between(today.isoformat(), today.isoformat()) if e["intensity"] == "iptal"]
    assert cancelled


def test_food_question_is_calculated_not_guessed(tb, llm):
    demo_data.load("normal", toolbox=tb, llm=llm)
    s = head_coach.chat("akşam cig kofte yesem mi", tb, llm)
    assert s["reply"].startswith("Çiğ köfte (yaklaşık 200 g): 340 kcal")
    assert "günlük hedefin" in s["reply"]
    s = head_coach.chat("bitcoin alayım mı?", tb, llm)
    assert "sağlık ve sporla ilgili değil" in s["reply"]


def test_protein_question_gets_concrete_foods_not_general_advice(tb, llm):
    msg = ("bugün çok bi şey yemedim diye düşünüyorum protein olarak ucuz ve marketten hemen alıp "
           "yemelik ne önerirsin")
    assert nutrition.protein_question(msg) and nutrition.protein_question("Protein için ne yesem?")
    assert not nutrition.protein_question("Kas yapmak için günde ne kadar protein almalıyım?")
    demo_data.load("normal", toolbox=tb, llm=llm)
    s = head_coach.chat(msg, tb, llm)
    assert s["intent"] == "food" and "henüz öğün kaydetmemişsin" in s["reply"]
    assert "- Süzme yoğurt, 1 kase (200 g): 18 g protein, 194 kcal" in s["reply"]
    assert "Lor peyniri" in s["reply"] and "fiyatları bilmiyorum" in s["reply"]
    head_coach.chat("2 haşlanmış yumurta yedim", tb, llm)
    s = head_coach.chat(msg, tb, llm)
    assert "Bugün kaydettiğin öğünlerde 13 g protein var; günlük hedefin 120 g, 107 g kaldı." in s["reply"]
    s = head_coach.chat("Kas yapmak için günde ne kadar protein almalıyım?", tb, llm)
    assert s["intent"] == "question"        # bilgi sorusu yine bilgi tabanından cevaplanır


def test_protein_suggestions_skip_disliked_foods_and_see_reached_target(tb):
    day = "2026-03-10"
    r = nutrition.protein_suggestions(tb, day, excluded={"süzme yoğurt"})
    assert "Süzme yoğurt" not in r["reply"] and r["options"][0]["label"] == "Yumurta"
    db.add_meal(day, "ogle", "tavuk göğsü", kcal=600, protein_g=125)
    r = nutrition.protein_suggestions(tb, day)
    assert "hedefe ulaşmışsın. Yine de istersen marketten" in r["reply"]


def test_pending_question_flow(tb, llm):
    demo_data.load("normal", toolbox=tb, llm=llm)
    first = head_coach.chat("squat yaptım", tb, llm)
    assert "set" in first["reply"]
    second = head_coach.chat("80 kilo 5x5", tb, llm)
    assert "squat 80 kg 5x5" in second["reply"]


def test_agents_cannot_touch_user_events(tb):
    from wellcrew.toolbox import ToolError
    db.add_event({"id": "user1", "title": "Ders", "start": "2026-03-10T09:00", "end": "2026-03-10T11:00"})
    try:
        tb.call("calendar", "delete_event", event_id="user1")
        assert False, "silinmemeliydi"
    except ToolError:
        pass
    assert db.get_event("user1")


def test_mcp_servers_respond():
    """Gerçek MCP sunucuları ayrı süreç olarak açılır ve araç çağrısına cevap verir."""
    from wellcrew.toolbox import MCPToolbox
    tb = MCPToolbox()
    try:
        assert "log_workout" in tb.list_tools()["health"]
        tb.call("health", "log_workout", date="2026-03-10", name="squat", weight_kg=80, sets=5, reps=5)
        items = tb.call("health", "get_workouts", start="2026-03-10", end="2026-03-10")["items"]
        assert items[0]["name"] == "squat"
        tb.call("health", "log_workout", date="2026-03-10", name="bench press", weight_kg=60, sets=3, reps=8)
        week = tb.call("health", "weekly_summary", end_date="2026-03-10")
        assert week["workout_days"] == 1 and week["strength_days"] == 1   # iki egzersiz, tek antrenman günü
    finally:
        tb.close()


def test_rag_finds_relevant_chunk():
    from wellcrew.rag import KnowledgeBase
    kb = KnowledgeBase().build()
    hits = kb.search("haftada kaç dakika aerobik aktivite önerilir", k=3)
    assert any("aerobik" in h["text"].lower() for h in hits)


def test_rag_finds_warm_up_advice():
    from wellcrew.rag import KnowledgeBase
    hits = KnowledgeBase().build().search("antrenmandan önce ısınma neden önemli", k=3)
    assert any("ısınma" in h["text"].lower() for h in hits)


def test_chat_bubble_warms_up_the_model_once(monkeypatch):
    from wellcrew.llm import FakeLLM
    from wellcrew.ui import chat

    class Stub:
        is_fake = False
        calls = 0

        def warm_up(self):
            Stub.calls += 1

    monkeypatch.setattr(chat, "_warmed_at", 0.0)
    assert chat.warm_up(FakeLLM()) is None
    chat.warm_up(Stub()).join(5)
    assert chat.warm_up(Stub()) is None and Stub.calls == 1     # 4 dakika içinde tekrar yüklemez


def test_health_questions_are_not_refused(tb, llm):
    demo_data.load("normal", toolbox=tb, llm=llm)
    for msg in ["Kefir içmem sağlığıma nasıl yararlı olur?", "Protein tozu gelişimimi etkiler mi?",
                "Preworkout ile parol beraber alsam sorun olur mu?"]:
        s = head_coach.chat(msg, tb, llm)
        assert s["intent"] == "question", msg
        assert "yardımcı olamıyorum" not in s["reply"] and "ilgili değil" not in s["reply"], msg
    s = head_coach.chat("Protein tozu gelişimimi etkiler mi?", tb, llm)
    assert "Takviyeler" in s["reply"]             # yeni bilgi tabanı dosyası kaynak olarak gelir


def test_general_sleep_question_is_not_a_data_question(tb, llm):
    demo_data.load("normal", toolbox=tb, llm=llm)
    s = head_coach.chat("Akşam kahve içmek uykumu bozar mı?", tb, llm)
    assert s["intent"] == "question"
    s = head_coach.chat("Bu hafta nasıl uyudum?", tb, llm)
    assert s["intent"] == "yorum"            # kendi verisi + yorum: Veri ajanının kesin cevabı ve eğilim
    assert s["reply"].startswith("Bu hafta") and "önceki 7 güne göre" in s["reply"]


def test_model_offline_says_so_instead_of_unrelated_text(tb, llm):
    from wellcrew.llm import FakeLLM

    class Offline(FakeLLM):
        is_fake = False

        def chat(self, *a, **k):
            raise ConnectionError("Failed to connect to Ollama")

        def structured(self, *a, **k):
            raise ConnectionError("Failed to connect to Ollama")

    demo_data.load("normal", toolbox=tb, llm=llm)
    s = head_coach.chat("Bitkisel çay mide yanmasına iyi gelir mi?", tb, Offline())
    assert s["reply"] == head_coach.OFFLINE_REPLY
    s = head_coach.chat("Preworkout ile parol beraber alsam sorun olur mu?", tb, Offline())
    assert "aerobik" not in s["reply"]


def test_sampling_settings_are_in_one_place():
    from wellcrew import config
    assert set(config.SAMPLING) == {"karar", "soru", "aciklama", "yorum"}
    for opts in config.SAMPLING.values():
        assert {"temperature", "top_k", "top_p", "num_predict"} <= set(opts)
    assert config.sampling("karar")["temperature"] == 0.0
    assert config.sampling("soru", num_predict=60)["num_predict"] == 60


def test_real_llm_sends_sampling_options(monkeypatch):
    from wellcrew.llm import LLM

    seen = []

    class Client:
        def chat(self, model, messages, options, format=None):
            seen.append(options)
            return type("R", (), {"message": type("M", (), {"content": "Tamam."})()})()

    llm = LLM.__new__(LLM)
    llm.model, llm.client = "x", Client()
    llm.chat([{"role": "user", "content": "selam"}], profile="soru")
    assert seen[-1] == {"temperature": 0.1, "top_k": 20, "top_p": 0.8, "num_predict": 400}
