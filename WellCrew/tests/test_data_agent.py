"""Veri ajanı: kullanıcının kendi verisiyle ilgili sorular gerçek ölçümlerle cevaplanmalı."""
from datetime import date, timedelta

import pytest

from wellcrew import db
from wellcrew.agents import data_agent, head_coach, recovery, router
from wellcrew.schemas import Intent

TODAY = date(2026, 10, 31)


@pytest.mark.parametrize("text, kind, metric", [
    ("en son hangi verilerimi görebiliyorsun", "inventory", None),
    ("kaç adım yürüdüm en son gün", "metrics", "steps"),
    ("dün gece kaç saat uyudum?", "metrics", "sleep_hours"),
    ("nabzım normal mi", "metrics", "resting_hr"),
    ("bu hafta kaç km yürüdüm", "metrics", "distance_km"),
    ("bugün ne yedim?", "metrics", "meals"),
    ("kalp atış hızı değişkenliğim kaç", "metrics", "hrv_ms"),
    ("bu hafta kaç antrenman yaptım", "metrics", "workouts"),
    ("bugün nasılım", "summary", None),
    ("hazırlık skorumu hesapla", "metrics", "readiness"),
])
def test_own_data_questions_are_recognized(text, kind, metric):
    want = data_agent.wants(text)
    assert want and want["kind"] == kind
    if metric:
        assert metric in want["metrics"]


@pytest.mark.parametrize("text", [
    "günde kaç adım atmalıyım?", "HRV nedir?", "bugün squat 80 kg 5x5 yaptım", "bacaklarım çok ağrıyor",
    "akşam çiğ köfte yesem mi", "80 kilo 5x5", "haftamı planla", "uykumu nasıl artırırım?",
    "uyku kas gelişimini nasıl etkiler?", "uykunun faydası ne?", "dinlenik nabız neden önemli?",
])
def test_advice_logs_and_feelings_are_not_data_questions(text):
    assert data_agent.wants(text) is None


def test_period_words():
    p = lambda t: data_agent.parse_period(t, TODAY)          # noqa: E731
    assert p("son 7 gün")["start"] == TODAY - timedelta(days=6)
    assert p("son üç gün")["start"] == TODAY - timedelta(days=2)
    week = p("geçen hafta")
    assert (week["start"], week["end"]) == (date(2026, 10, 19), date(2026, 10, 25))
    assert p("dün")["start"] == date(2026, 10, 30) and p("dün")["rel"] == "dun"
    assert p("28 ekim")["start"] == date(2026, 10, 28)
    assert p("pazartesi")["start"] == date(2026, 10, 26)
    assert p("en son gun")["kind"] == "latest"
    assert p("adım sayım") is None


def _real_data():
    """Gerçek kullanıma benzeyen durum (sayılar uydurma): 3 günlük telefon verisi, eski örnek veri de duruyor."""
    db.upsert_metrics("2026-10-20", source="demo", steps=12345, sleep_hours=7.4, hrv_ms=55)
    db.upsert_metrics("2026-10-29", source="iphone", steps=640, active_kcal=0)
    db.upsert_metrics("2026-10-30", source="iphone", steps=9120, active_kcal=245.5, hrv_ms=37.6)
    db.upsert_metrics("2026-10-31", source="iphone", steps=1200, active_kcal=40)
    db.upsert_metrics("2026-10-28", source="iphone", weight_kg=80.5)
    db.set_setting("shortcuts_last", {"ts": "2026-10-31T09:13:00", "files": 1, "days": ["2026-10-31"]})


def test_answers_use_real_numbers_and_never_demo(tb):
    _real_data()
    r = data_agent.answer("kaç adım yürüdüm en son gün", tb, TODAY)["reply"]
    assert "Dün: 9.120 adım" in r and "%114" in r              # son tam gün, hedefle karşılaştırma
    assert "Bugün: 1.200 adım" in r and "09:13" in r           # bugünün değeri ve son aktarım saati
    assert "12.345" not in r                                    # örnek veri gerçekmiş gibi gösterilmez
    inv = data_agent.answer("en son hangi verilerimi görebiliyorsun", tb, TODAY)["reply"]
    assert "Adım: 3 gün (29 Ekim - 31 Ekim)" in inv and "HRV: 1 gün" in inv and "Kilo: 1 gün" in inv
    assert "Henüz hiç gelmeyenler: Uyku, Dinlenik nabız" in inv
    hrv = data_agent.answer("hrv'm normal mi", tb, TODAY)["reply"]
    assert "38 ms" in hrv and "en az 5 günlük geçmiş" in hrv
    assert "verin yok" in data_agent.answer("dün gece kaç saat uyudum", tb, TODAY)["reply"]


def test_sleep_question_means_last_night_and_shows_stages(tb):
    db.upsert_metrics("2026-10-31", source="iphone", sleep_hours=7.25,
                      sleep_stages={"derin": 1.0, "rem": 1.5, "cekirdek": 4.75, "uyanik": 0.25})
    r = data_agent.answer("dün gece kaç saat uyudum", tb, TODAY)["reply"]
    assert r.startswith("Dün gece: 7 sa 15 dk") and "derin 1 sa 00 dk" in r


def test_chat_answers_data_question_and_follow_up(tb, llm, monkeypatch):
    _real_data()
    monkeypatch.setenv("WELLCREW_TODAY", TODAY.isoformat())
    s = head_coach.chat("kaç adım yürüdüm en son gün", tb, llm)
    assert "9.120 adım" in s["reply"] and any("Veri ajanı" in t for t in s["trace"])
    assert db.get_checkin(TODAY.isoformat()) is None           # eskiden boş bir durum bildirimi kaydediliyordu
    s = head_coach.chat("peki son 3 gün?", tb, llm)            # devam sorusu: aynı ölçüm, yeni zaman
    assert "Son 3 günde toplam 10.960 adım" in s["reply"]


def test_unclear_feeling_is_not_saved_as_checkin(tb, llm, monkeypatch):
    monkeypatch.setenv("WELLCREW_TODAY", TODAY.isoformat())
    s = head_coach.chat("bugün garip hissediyorum", tb, llm)
    assert "doğru anlamak istiyorum" in s["reply"] and db.get_checkin(TODAY.isoformat()) is None


def test_readiness_explains_short_history():
    metrics = [{"date": "2026-10-30", "hrv_ms": 40}, {"date": "2026-10-31", "hrv_ms": 36.0, "sleep_hours": 7}]
    r = recovery.compute(TODAY, metrics)
    assert r["score"] is not None and r["history_days"]["hrv"] == 1
    assert any("en az 5 günlük HRV geçmişi" in line for line in r["explain"])


def test_demo_rows_are_hidden_outside_demo_mode(tb):
    db.upsert_metrics("2026-10-20", source="demo", steps=12345)
    db.upsert_metrics("2026-10-21", source="iphone", steps=500)
    items = tb.call("health", "get_metrics", start="2026-10-01", end="2026-10-31")["items"]
    assert [i["steps"] for i in items] == [500]
    db.set_setting("demo_today", "2026-10-21")
    assert len(tb.call("health", "get_metrics", start="2026-10-01", end="2026-10-31")["items"]) == 2


@pytest.mark.parametrize("text, metric", [
    ("aktif kalorinin anlamı ne", "active_kcal"), ("HRV nedir?", "hrv_ms"),
    ("VO2max ne demek", "vo2max"), ("dinlenik nabız ne işe yarar", "resting_hr"),
])
def test_meaning_questions_are_recognized(text, metric):
    from wellcrew.agents import meaning
    assert meaning.wants(text) == [metric]


@pytest.mark.parametrize("text", ["bugün kaç kalori yaktım", "kaç adım yürüdüm", "squat 80 kg 5x5 yaptım"])
def test_value_questions_are_not_meaning_questions(text):
    from wellcrew.agents import meaning
    assert meaning.wants(text) is None


def test_chat_explains_what_active_calories_mean(tb, llm, monkeypatch):
    monkeypatch.setenv("WELLCREW_TODAY", TODAY.isoformat())
    db.upsert_metrics(TODAY.isoformat(), source="iphone", steps=6000, active_kcal=320, exercise_min=20)
    s = head_coach.chat("aktif kalorinin anlamı ne", tb, llm)
    assert s["intent"] == "meaning"
    assert "hareket ederek yaktığın enerji" in s["reply"]
    assert "320 kcal" in s["reply"]


def test_score_question_without_todays_measurements_says_why_and_shows_no_source():
    """25 Aralık 00:08: "hesaplayamadım" cevabı "yarın sabah" diyor ve altına kaynak yazıyordu."""
    reply = head_coach.chat("hazırlık skorumu hesapla")["reply"]
    assert "henüz gelmedi" in reply and "Nasıl hissettiğini yazarsan" in reply
    assert "Kaynak:" not in reply and "arın sabah" not in reply


@pytest.mark.parametrize("text", [
    "iyi gidiyor. sence haftalık maximum kaç kilo vermek sağlıklı kabul edilir", "günde kaç adım atmak iyi",
    "kaç saat uyku yeterli", "bir maratoncunun nabzı kaç", "ayda kaç kilo alınır", "sporcularda vo2max kaç",
    "Haftada güvenli bir şekilde kaç kilo verebilirim?"])
def test_general_questions_are_left_to_the_language_model(text, llm, monkeypatch):
    """25 Aralık: "haftada kaç kilo vermek sağlıklı" sorusuna kurallar "Dün: 74,8 kg" diye cevap verdi."""
    monkeypatch.setattr(llm, "structured", lambda *a, **k: Intent(intent="question", topic="general"))
    assert router.route(text, llm)["intent"] == "question"
    monkeypatch.setattr(llm, "structured", lambda *a, **k: Intent(intent="data", topic="general"))
    monkeypatch.setattr(llm, "is_fake", False)
    assert router.route(text, llm)["intent"] in ("question", "ask")    # model "veri sorusu" dese de kendi ölçümü yazılmaz
    assert router.route("formda mıyım sence", llm)["intent"] == "insight"


@pytest.mark.parametrize("text", [
    "kaç adım", "kilom kaç", "kaç kiloyum", "nabız kaç", "geçen hafta kaç antrenman", "dün gece uyku nasıldı",
    "hrv nasıl gidiyor", "adımlarım nasıl"])
def test_questions_about_the_user_still_go_to_the_data_agent(text, llm, monkeypatch):
    monkeypatch.setattr(llm, "structured", None)                       # modele sorulmadan, kuralla
    assert router.route(text, llm)["intent"] in ("data", "insight")
