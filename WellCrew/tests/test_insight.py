"""Koçun yorumu: soruların doğru ajana gitmesi, bütün verinin pakete girmesi ve uydurma sayı kontrolü."""
from datetime import timedelta

from wellcrew import clock, db
from wellcrew.agents import data_agent, head_coach, insight
from wellcrew.llm import FakeLLM
from wellcrew.services import demo_data


def test_questions_go_to_the_right_place(tb, llm):
    demo_data.load("normal", toolbox=tb, llm=llm)
    cases = {
        "squat'ta kaç kilo kaldırıyorum?": "insight",
        "bench press gelişimim nasıl?": "insight",
        "son antrenmanımda bench kaç set yaptım?": "insight",
        "verilerimi yorumla": "insight",
        "bu hafta geçen haftadan daha mı aktifim?": "insight",
        "dinlenik nabzım yükseliyor mu?": "insight",
        "dün kaç adım attım?": "data",
        "solunum hızım kaç?": "data",
        "kaç kat çıktım?": "data",
        "bench 60 kg 3x8 yaptım": "log",
        "Akşam kahve içmek uykumu bozar mı?": "question",
    }
    for text, intent in cases.items():
        assert head_coach.chat(text, tb, llm)["intent"] == intent, text


def test_metric_words_do_not_mix_up():
    f = insight.fold
    assert insight._metrics_in(f("yürüme nabzım nasıl?")) == ["walking_hr"]
    assert insight._metrics_in(f("geçen hafta kaç km yürüdüm?")) == ["distance_km"]
    assert insight._metrics_in(f("squat'ta kaç kilo kaldırıyorum?")) == []
    assert insight._metrics_in(f("kilom ne durumda?")) == ["weight_kg"]
    assert insight._metrics_in(f("kalp atış hızı değişkenliğim")) == ["hrv_ms"]
    assert insight.exercise_in(f("dambıl bench press yaptım")) == "dambıl bench press"


def test_follow_up_does_not_swallow_a_new_question(tb, llm):
    demo_data.load("normal", toolbox=tb, llm=llm)
    head_coach.chat("dün ne yedim?", tb, llm)
    assert head_coach.chat("bugün ne yesem?", tb, llm)["intent"] == "food"
    assert head_coach.chat("peki geçen hafta?", tb, llm)["intent"] == "data"


def test_exercise_progress_comes_from_the_records(tb, llm):
    demo_data.load("normal", toolbox=tb, llm=llm)
    today = clock.today()
    rows = [w for w in db.workouts_between((today - timedelta(days=89)).isoformat(), today.isoformat())
            if w["name"] == "squat"]
    reply = head_coach.chat("squat'ta kaç kilo kaldırıyorum?", tb, llm)["reply"]
    last = rows[-1]
    assert f"{last['weight_kg']:g} kg".replace(".", ",") in reply and f"{len(rows)} kayıt" in reply


def test_data_pack_sees_everything(tb, llm):
    demo_data.load("normal", toolbox=tb, llm=llm)
    db.upsert_metrics(clock.today().isoformat(), source="demo", resp_rate=14.2, flights=6)
    pack = insight.data_pack(tb)
    assert {"Uyku", "HRV", "Adım", "Kilo", "Solunum hızı", "Kat çıkma"} <= set(pack["ölçümler"])
    assert "Yürüme nabzı" in pack["hiç_gelmeyen_ölçümler"]
    assert pack["ölçümler"]["Uyku"]["yön"] in ("artıyor", "azalıyor", "aşağı yukarı aynı")
    moves = pack["antrenmanlar"]["hareketler"]
    assert "bench press" in moves and "×" in moves["bench press"]["son"]


class Talker(FakeLLM):
    """Gerçek model gibi davranır: verilen cevabı aynen döndürür."""
    is_fake = False

    def __init__(self, text):
        super().__init__()
        self.text = text
        self.seen = []

    def chat(self, messages, **k):
        self.seen.append(messages)
        return self.text


def test_model_comment_is_checked_against_the_numbers(tb, llm):
    demo_data.load("normal", toolbox=tb, llm=llm)
    pack = insight.data_pack(tb)
    sleep = pack["ölçümler"]["Uyku"]
    avg = sleep["son_7_gün_ortalama"].split(" (")[0]
    good = (f"Son 7 günde ortalama {avg} uyumuşsun. Bu, kendi normaline yakın. Yatma saatini sabit tut. "
            "Bu arada geçen ay 8817 gece çok iyi uyudun.")
    r = insight.answer("uykum nasıl gidiyor?", tb, Talker(good))
    assert r["used_model"] and avg in r["reply"]
    assert "8817" not in r["reply"]                     # uydurma sayı geçen cümle atıldı
    bad = "Son 7 günde ortalama 9 saat 41 dakika uyudun. HRV'n 120 ms. Harika."
    r = insight.answer("uykum nasıl gidiyor?", tb, Talker(bad))
    assert not r["used_model"] and "41" not in r["reply"]      # çoğu uydurma: kodun cevabı kullanıldı


def test_model_sees_workouts_and_all_metrics(tb, llm):
    demo_data.load("normal", toolbox=tb, llm=llm)
    talker = Talker("Tamam. Devam.")
    insight.answer("bench press gelişimim nasıl?", tb, talker)
    system = talker.seen[0][0]["content"]
    assert "bench press" in system and "Dinlenik nabız" in system and "SORUNUN ODAĞI: bench press" in system


def test_off_topic_router_answer_still_reads_data(tb):
    class Router(FakeLLM):
        def structured(self, messages, schema, **k):
            return schema(intent="other", topic="general")
    s = head_coach.chat("kardiyo toparlanma değerim", tb, Router())
    assert s["intent"] == "insight"
    assert "sağlık ve sporla ilgili değil" not in s["reply"]


def test_inventory_points_to_the_web_page(tb, llm):
    demo_data.load("normal", toolbox=tb, llm=llm)
    reply = data_agent.inventory(tb, clock.today())
    assert "Ayarlar > Telefon" not in reply and "Eksik veriler" in reply


def test_accuracy_audit_runs_in_rules_mode(tmp_path):
    from wellcrew.evaluation import coach_accuracy
    s = coach_accuracy.run(fake=True, out_dir=tmp_path)
    assert s["tam_doğru"] == s["soru"] >= 20
    assert (tmp_path / "koc_dogrulugu.md").exists()


def test_exercise_answer_states_the_last_record(tb, llm):
    """EVREN denetimi: "squat'ta kaç kilo?" sorusuna model yalnız "+5 kg" dedi, son kilo (75 kg) hiç geçmedi."""
    demo_data.load("normal", toolbox=tb, llm=llm)
    last = insight.data_pack(tb)["antrenmanlar"]["hareketler"]["squat"]["son"]
    kg = last.split(", ")[-1]
    vague = "Squat'ta ilk kaydına göre ilerliyorsun. Formunu koru. Bir sonraki seansta biraz artır."
    r = insight.answer("squat'ta kaç kilo kaldırıyorum?", tb, Talker(vague))
    assert r["used_model"] and r["reply"].startswith("Son squat kaydın") and kg in r["reply"]
    said = f"Son squat kaydında {kg} kaldırdın. Formunu koru. Bir sonraki seansta biraz artır."
    r = insight.answer("squat'ta kaç kilo kaldırıyorum?", tb, Talker(said))
    assert r["reply"].startswith("Son squat kaydında")              # değer zaten var: başa bir şey eklenmez


def test_partial_week_and_optional_meals_are_explained(tb, llm):
    demo_data.load("normal", toolbox=tb, llm=llm)
    pack = insight.data_pack(tb)
    w = pack["antrenmanlar"]
    assert "henüz bitmedi" in w["bu_hafta_notu"] and w["son_7_gün_antrenman_günü"].endswith("gün")
    if "öğünler_son_7_gün" in pack:
        assert "isteğe bağlı" in pack["öğünler_son_7_gün"]["not"]


def test_checkin_tells_the_score_before_it(tb, llm):
    demo_data.load("normal", toolbox=tb, llm=llm)
    reply = head_coach.chat("kendimi çok yorgun hissediyorum", tb, llm)["reply"]
    assert "hazırlık skorun" in reply
    if "bildiriminden önce" in reply:
        a, b = [int(x) for x in __import__("re").findall(r"(\d+)/100", reply)[:2]]
        assert a != b


def test_comparison_question_uses_last_7_days_not_the_calendar_week(tb, llm):
    """EVREN denetimi: "bu hafta geçen haftadan daha mı aktifim?" cevabı emojiyle ve 2 günlük takvim haftası
    toplamıyla başlıyordu. Karşılaştırmada Veri ajanının hafta toplamı başa eklenmez; model Evet/Hayır'la başlar."""
    demo_data.load("normal", toolbox=tb, llm=llm)
    q = "bu hafta geçen haftadan daha mı aktifim?"
    talker = Talker("Kısmen: adımların artmış. Formunu koru. Akşam kısa bir yürüyüş yap.")
    r = insight.answer(q, tb, talker)
    assert r["used_model"] and r["reply"].startswith("Kısmen")
    system = talker.seen[0][0]["content"]
    assert "Evet, Hayır, Kısmen" in system and "toplam" not in system.split("veri_ajanının_kesin_cevabı")[1][:60]
    code = insight.answer(q, tb, llm)["reply"]                       # kural modu: emoji ve takvim haftası yok
    assert not insight.EMOJI.search(code) and "önceki 7 güne göre" in code
    assert insight.lead({"metrics": ["steps"]}, insight.data_pack(tb), "👟 Dün: 5.947 adım.",
                        "dün kaç adım attım?")[0] == "Dün: 5.947 adım."


def test_exercise_record_count_is_written_with_its_unit(tb, llm):
    """EVREN denetimi: "Toplam 3 kaydın var" doğruydu ama pakette sayı birimsizdi (3), denetim uydurma sandı."""
    demo_data.load("normal", toolbox=tb, llm=llm)
    f = insight.data_pack(tb)["antrenmanlar"]["hareketler"]["squat"]
    n = f["kayıt_sayısı"]
    assert n.endswith(" kayıt")
    facts = insight._norm(__import__("json").dumps({"veri": insight.data_pack(tb)}, ensure_ascii=False))
    assert insight.checked(f"Toplam {n.split()[0]} kaydın var.", facts)
