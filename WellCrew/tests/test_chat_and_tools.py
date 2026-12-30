from langchain_core.messages import AIMessage

from wellcrew import catalog, config, db
from wellcrew.agents import assistant, checks, head_coach, knowledge, nutrition, router
from wellcrew.evaluation import natural_chat
from wellcrew.llm import FakeLLM
from wellcrew.services import demo_data


def test_chat_log_question_and_emergency(tb, llm):
    today = demo_data.load("normal", toolbox=tb, llm=llm)
    s = head_coach.chat("Bugün bench press 60 kg 3x8 yaptım", tb, llm)
    assert "Kaydettim" in s["reply"]
    assert any(w["name"] == "bench press" and w["source"] == "chat"
               for w in db.workouts_between(today.isoformat(), today.isoformat()))
    s = head_coach.chat("Günde ne kadar protein almalıyım?", tb, llm)
    assert "Kaynak:" in s["reply"]
    assert head_coach.chat("squat nasıl yapılır?", tb, llm)["reply"] == catalog.HOW["squat"]     # hareketin tarifi
    s = head_coach.chat("Antrenmanda göğsümde baskı hissettim", tb, llm)
    assert "112" in s["reply"]
    cancelled = [e for e in db.events_between(today.isoformat(), today.isoformat()) if e["intensity"] == "iptal"]
    assert cancelled


def test_food_question_is_calculated_not_guessed(tb, llm):
    demo_data.load("normal", toolbox=tb, llm=llm)
    s = head_coach.chat("akşam cig kofte yesem mi", tb, llm)
    assert s["reply"].startswith("Çiğ köfte (yaklaşık 200 g): 340 kcal")
    assert "günlük hedefin" in s["reply"]


def test_everything_the_rules_do_not_know_goes_to_the_model(tb, llm, tmp_path):
    """Kuralların tanımadığı mesajlar hazır metne değil, sohbeti ve saati gören ajana gider."""
    class Talker(FakeLLM):
        is_fake = False
        reply, seen = "", []

        def structured(self, messages, schema, **k):
            return schema(answers=True, why="") if "answers" in schema.model_fields else schema(intent="other", topic="general")

        def bind_tools(self, tools, profile="ajan"):
            assert profile == "yorum"
            return self

        def invoke(self, messages):
            self.seen.append(messages)
            return AIMessage(self.reply)

        def chat(self, messages, profile="aciklama", num_predict=None):
            return self.reply
    assert "yeniden sorar mısın" in head_coach.chat("bitcoin alayım mı?", tb, llm)["reply"]    # model kapalıyken
    model = Talker()
    for text, model.reply, want in [
            ("bitcoin alayım mı?", "Para konularında fikir vermeyeyim. İstersen yarını konuşalım:", None),
            ("acıktım gibi", "Bir yumurtada 6 g protein var, güzel bir atıştırmalık. Dün 3 saat uyudun.",
             "Bir yumurtada 6 g protein var, güzel bir atıştırmalık."),                 # uydurma ölçüm silinir
            ("öyle işte", "Antrenmanını 19:45'e taşıdım.", assistant.NO_ANSWER)]:       # yapmadığı işi söyleyemez
        s = head_coach.chat(text, tb, model)
        assert s["intent"] == "ask" and s["reply"] == (want or model.reply), text
    assert "The time is" in model.seen[-1][0].content and model.seen[-1][-2].content.startswith("Bir yumurtada")
    model.reply = "Saat şu an tam bilemiyorum ama akşam oldu."
    assert head_coach.chat("saat kaç", tb, model)["intent"] == "ask"         # koçun sorusundan sonra yeni bir soru
    # Kodun hesapladığı cevabı model söyler; bilgide olmayan bir sayı yazarsa kodun cevabı kalır
    model.reply = "Yersen 95 kcal kalır."
    assert checks.retell(model, "x", "Yersen 120 kcal kalır.") == "Yersen 120 kcal kalır."
    model.reply = "Ye gitsin, yine de 120 kcal kalıyor."
    assert checks.retell(model, "x", "Yersen 120 kcal kalır.") == model.reply
    rows = natural_chat.run(model, [["selam"], ["peki", "ya sen"]], tmp_path)                  # iki mesaja aynı cevap
    assert [r["hazır"] for r in rows] == [True] * 3 and (tmp_path / "sohbet_denetimi.md").exists()


def test_everyday_foods_have_sensible_values():
    def look(name, **kw):
        r = nutrition.lookup_food(name, online=False, **kw)
        return r["name"], r["kcal"], r["protein_g"]
    assert look("balık")[0] == "balık" and look("bal") == ("bal", 61, 0.1)          # "balık" bal değildir
    assert look("tavuk") == ("tavuk", 248, 46.5) and look("tavuk göğsü", amount=200, unit="g")[1] == 240
    assert look("öğlen tavuklu pilav")[0] == "tavuklu pilav" and look("ton balıklı makarna")[0] == "makarna"
    assert look("ekmek", amount=2, unit="dilim")[1] == 132 and look("sütlü kahve")[0] == "kahve"


def test_protein_question_gets_concrete_foods_not_general_advice(tb, llm):
    msg = ("bugün çok bi şey yemedim diye düşünüyorum protein olarak ucuz ve marketten hemen alıp "
           "yemelik ne önerirsin")
    assert nutrition.protein_question(msg) and nutrition.protein_question("Protein için ne yesem?")
    assert not nutrition.protein_question("Kas yapmak için günde ne kadar protein almalıyım?")
    assert not nutrition.protein_question("protein tozlarını gün içerisinde ne zaman tüketmemi önerirsin")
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
    from scripts.download_knowledge import clean_pages
    from wellcrew.rag import KnowledgeBase
    # İndirilen bir kitap: sayfa başlığı, içindekiler, tablo ve kaynakça aramaya girmez, yalnız cümleler girer
    text = "Yer fıstığı, ceviz ve badem gibi yağlı tohumlar magnezyum içerir ve her gün küçük bir avuç yemek yeterli " \
           "olur; tuzlu ve kavrulmuş olanlar yerine çiğ olanları seçmek, tuz alımını azalt-\nmaya da yardımcı olur."
    pages = ["Beslenme Rehberi\nGiriş ........ 5"] + [f"2 Beslenme Rehberi\n{text}"] + ["3 Beslenme Rehberi"] * 3 + [
        "Beslenme Rehberi\nEnerji 120 240 360\nProtein 10 20 30", "KAYNAKLAR\nBaysal A. Beslenme. 2009."]
    config.SOURCES_DIR.mkdir()
    (config.SOURCES_DIR / "sb-deneme.txt").write_text(
        f"# T.C. Sağlık Bakanlığı: Deneme\n\nKaynak: https://x\n\n## Metin\n\n{clean_pages(pages)}\n", encoding="utf-8")
    kb = KnowledgeBase().build()
    book = [c for c in kb.chunks if c["file"] == "sb-deneme.txt"]
    assert book and book[0]["name"] == "T.C. Sağlık Bakanlığı, Deneme" and "azaltmaya" in book[0]["text"]
    assert not any(w in c["text"] for c in book for w in ("Beslenme Rehberi", "Giriş", "Baysal"))
    hits = kb.search("haftada kaç dakika aerobik aktivite önerilir", k=3)
    assert any("aerobik" in h["text"].lower() for h in hits)


def test_rag_index_is_ready_for_a_new_user():
    """Dizin bir kez kurulur; yeni bir kullanıcının ilk sorusunda metinler yeniden vektöre çevrilmez."""
    from wellcrew.rag import KnowledgeBase
    KnowledgeBase().build()
    config.DB_PATH.unlink()                                    # başka bir kullanıcının boş veritabanı
    db.init_db()
    kb, embedded = KnowledgeBase(), []
    kb.llm.embed = lambda texts: embedded.append(len(texts))
    assert kb.build().mode == "chroma" and embedded == []


def test_rag_finds_warm_up_advice():
    from wellcrew.rag import KnowledgeBase
    hits = KnowledgeBase().build().search("antrenmandan önce ısınma neden önemli", k=3)
    assert any("ısınma" in h["text"].lower() for h in hits)


def test_health_questions_are_not_refused(tb, llm):
    demo_data.load("normal", toolbox=tb, llm=llm)
    for msg in ["Kefir içmem sağlığıma nasıl yararlı olur?", "Protein tozu gelişimimi etkiler mi?",
                "Preworkout ile parol beraber alsam sorun olur mu?"]:
        s = head_coach.chat(msg, tb, llm)
        assert s["intent"] == "question", msg
        assert "yardımcı olamıyorum" not in s["reply"] and "ilgili değil" not in s["reply"], msg
    s = head_coach.chat("Protein tozu gelişimimi etkiler mi?", tb, llm)
    assert s["reply"].endswith("Kaynak: Uluslararası Spor Beslenmesi Derneği (ISSN) görüşleri")
    assert "[" not in s["reply"]                  # modelin [1] işaretleri kullanıcıya gitmez


def test_general_sleep_question_is_not_a_data_question(tb, llm):
    demo_data.load("normal", toolbox=tb, llm=llm)
    s = head_coach.chat("Akşam kahve içmek uykumu bozar mı?", tb, llm)
    assert s["intent"] == "question"
    s = head_coach.chat("Bu hafta nasıl uyudum?", tb, llm)
    assert s["intent"] == "insight"            # kendi verisi + yorum: Veri ajanının kesin cevabı ve eğilim
    assert s["reply"].startswith("Bu hafta") and "önceki 7 güne göre" in s["reply"]
    # "uyumadan önce" kendi uykusunu sormak değildir (30 Aralık 2026)
    s = head_coach.chat("Protein tozunu uyumadan önce içmem sağlıklı mıdır?", tb, llm)
    assert s["intent"] == "question" and "Dün gece" not in s["reply"]

    class Reads(FakeLLM):                      # kural cümlenin her kelimesini tanımıyorsa kararı dil modeli verir
        is_fake, says, asked = False, "question", 0

        def structured(self, messages, schema, **k):
            self.asked += 1
            return schema(intent=self.says, topic="recovery")

    model = Reads()
    for text in ("yatakta telefona bakmam uykumu bozuyor olabilir mi", "babamın nabzı 95 bu yüksek mi",
                 "her gün 10 bin adım atmam şart mı", "diz ağrısı olanlar koşabilir mi"):
        assert router.route(text, model)["intent"] == "question", text
    assert model.asked == 4
    assert router.route("dün gece kaç saat uyudum", model)["intent"] == "data" and model.asked == 4      # kural emin
    assert router.route("dizim ağrıyor", model)["intent"] == "injury" and model.asked == 4
    model.says = "data"                        # kendi verisi ama hazır cümleye uymuyor: bütün veri okunup cevaplanır
    r = router.route("en az uyuduğum gece hangisiydi", model)
    assert r["intent"] == "insight" and r["want"]["metrics"] == ["sleep_hours"]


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
    assert s["reply"] == knowledge.OFFLINE_REPLY
    s = head_coach.chat("Preworkout ile parol beraber alsam sorun olur mu?", tb, Offline())
    assert "aerobik" not in s["reply"]


def test_sampling_settings_are_in_one_place():
    from wellcrew import config
    assert set(config.SAMPLING) == {"karar", "ajan", "soru", "aciklama", "yorum", "ceviri"}
    for opts in config.SAMPLING.values():
        assert {"temperature", "top_k", "top_p", "num_predict"} <= set(opts)
    assert config.sampling("karar")["temperature"] == 0.0
    assert config.sampling("soru", num_predict=60)["num_predict"] == 60
