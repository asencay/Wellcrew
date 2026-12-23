"""İngilizce: sayfaların, bildirimlerin ve koçun cevaplarının çevrilmesi (web/i18n.py)."""
import json
import re

import pytest
from fastapi.testclient import TestClient

from wellcrew import clock, config, dashboard, db
from wellcrew.agents import head_coach, safety
from wellcrew.services import demo_data
from wellcrew.web import i18n

H = {"X-WellCrew": "1"}
QUESTIONS = ["bugün nasılım", "bugün antrenman yapmalı mıyım", "neden taşıdın", "bugün ne yesem",
             "dün gece kaç saat uyudum", "aktif kalori ne demek", "bench press gelişimim nasıl", "30 dk koştum",
             "500 ml su içtim", "dizim ağrıyor", "yarın planım ne",
             "göğsümde ağrı var nefes alamıyorum", "pazartesi 18:00 futbol ekle", "merhaba",
             "marketten protein için ne alayım", "squat yaptım", "öğlen mercimek çorbası içtim", "akşama ne yesem",
             "bacaklarım çok ağrıyor", "bu hafta nasıl uyudum", "bu hafta kaç adım attım", "bu hafta ne değiştirdin",
             "hangi verilerimi görüyorsun", "neler yapabilirsin", "hızlı bir akşam yemeği fikri ver", "bu hafta ne yaptım"]


@pytest.fixture
def client():
    from wellcrew.web.server import app
    with TestClient(app, cookies={"wc-lang": "en"}) as c:
        yield c


def turkish_left(data) -> list[str]:
    """Ekranda görünüp Türkçe kalan yazılar"""
    seen: list[str] = []
    i18n.walk(data, lambda text: seen.append(text) or text)
    return [t for t in seen if re.search("[çğışöüÇĞİŞÖÜ]", t)]


def page(client, path: str) -> dict:
    html = client.get(path).text
    return json.loads(re.search(r'<script id="wc-data" type="application/json">(.*?)</script>', html, re.S).group(1))


class FakeTranslator:
    """Dil modelinin yerine geçer: verilen çevirileri sırayla (sonuncusunu hep) verir, kaç kez sorulduğunu sayar."""
    is_fake = False

    def __init__(self, *answers: str):
        self.answers, self.calls = answers, 0

    def structured(self, messages, schema, profile):
        self.calls += 1
        return schema(texts=[self.answers[min(self.calls, len(self.answers)) - 1]])


@pytest.mark.parametrize("turkish, english", [
    ("%57", "57%"),
    ("8.671 adım", "8,671 steps"),
    ("22 Aralık Salı", "Tuesday 22 December"),
    ("Kaydettim. Günlük hedefin artık 2.550 kcal ve 112 g protein.",
     "Saved. Your daily goal is now 2,550 kcal and 112 g protein."),
    ("Pazar günkü antrenmanını saat 17:00'ye aldım.", "I've moved your Sunday workout to 17:00."),
])
def test_dictionary_and_numbers(turkish, english):
    assert i18n.lookup(turkish) == english


def test_unknown_sentence_is_left_to_the_model():
    assert i18n.lookup("Bu cümle sözlükte yok, çevrilemez") is None


def test_codes_and_addresses_are_not_translated():
    data = {"goal": "kas", "next": "/hedef", "href": "/ayarlar#hesap", "title": "Ayarlar", "user": "Kas Adam"}
    assert i18n.walk(data, lambda t: i18n.lookup(t) or t) == {**data, "title": "Settings"}


@pytest.mark.parametrize("scenario", ["dusuk_gun", "kacirilan"])
def test_no_turkish_left_on_the_site(scenario, client, tb, llm, monkeypatch):
    demo_data.load(scenario, toolbox=tb, llm=llm)
    head_coach.morning(clock.today(), tb, llm, force=True)
    for path in ("/", "/takvim", "/ayarlar", "/hedef"):
        assert turkish_left(page(client, path)) == [], path
    for provider in ("ollama", "api"):                         # Ayarlar > Yapay zekâ ikisinde farklı yazar
        monkeypatch.setattr(config, "LLM_PROVIDER", provider)
        assert turkish_left(page(client, "/ayarlar")) == [], provider
    for question in QUESTIONS:
        r = client.post("/api/chat", json={"text": question}, headers=H).json()
        steps = i18n.translate(dashboard.steps(db.last_run("chat")), llm)                  # Ayarlar > Ajan grafiği
        assert turkish_left({"reply": r["reply"], "action": r["action"], "steps": steps}) == [], question


def test_model_translates_the_rest_once_and_must_keep_the_numbers():
    llm = FakeTranslator("You slept 7 hours, well done.")
    text = "Dün gece 7 saat uyumuşsun, harikasın."
    assert i18n.english({text}, llm) == {text: "You slept 7 hours, well done."}
    assert i18n.english({text}, llm)[text].startswith("You slept") and llm.calls == 1   # ikincisi saklanandan
    wrong = "Dün gece 8 saat uyumuşsun, harikasın."
    assert i18n.english({wrong}, llm) == {wrong: wrong} and llm.calls == 3                 # iki kez yanlış: Türkçe kalır


def test_wrong_number_is_asked_again_and_times_stay_24_hour():
    text = "Antrenmanını yarım saat ileri aldım, saat 17:30'da başlıyorsun."
    llm = FakeTranslator("I moved it 30 minutes later, to 5:30 PM.", "I moved it half an hour later, to 5:30 PM.")
    assert i18n.english({text}, llm) == {text: "I moved it half an hour later, to 17:30."}
    assert [i18n.clock24(t) for t in ("at 9 am.", "at 12 p.m.", "at 12:15 am", "I am 5")] == \
        ["at 09:00.", "at 12:00", "at 00:15", "I am 5"]


@pytest.mark.parametrize("turkish, model, english", [
    ("Antrenmanın sabah 7'de, geç kalma.", "It starts at 7 am, don't be late.", "It starts at 07:00, don't be late."),
    ("Antrenmanın akşam 6'da, geç kalma.", "It starts at 18:00, don't be late.", "It starts at 18:00, don't be late."),
    ("Haftada 4 antrenman yapıyorsun, 60 dakika.", "Four workouts a week, 60 minutes.", "Four workouts a week, 60 minutes."),
    ("Haftada 4 antrenman yapıyorsun, 60 dakika.", "Five workouts a week, 60 minutes.", "Haftada 4 antrenman yapıyorsun, 60 dakika."),
])
def test_same_number_may_be_written_another_way(turkish, model, english):
    assert i18n.english({turkish}, FakeTranslator(model)) == {turkish: english}


def test_one_word_message_is_shown_as_written():
    llm = FakeTranslator("Teşekkürler!")
    i18n.turkish("Thank you!", llm)
    assert i18n.english({"Teşekkürler!", "Merhabalar"}, llm) == {"Teşekkürler!": "Thank you!"} and llm.calls == 1


def test_emergency_in_english_without_the_model(client):
    r = client.post("/api/chat", json={"text": "I have chest pain and I can’t breathe"}, headers=H).json()
    assert "serious warning sign" in r["reply"] and "112" in r["reply"]
    for text in ("My heart is racing and irregular", "I almost passed out during squats", "I broke my ankle"):
        assert safety.rule_red_flag(text), text
    for text in ("Chest day was great", "My legs are sore", "I broke my record", "What should I eat today?"):
        assert not safety.rule_red_flag(text), text


def test_english_message_is_understood_and_shown_as_written():
    llm = FakeTranslator("dün kaç adım attım")
    assert i18n.turkish("How many steps did I take yesterday?", llm) == "dün kaç adım attım"
    assert i18n.english({"dün kaç adım attım"}, llm) == {"dün kaç adım attım": "How many steps did I take yesterday?"}
