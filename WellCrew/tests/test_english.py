"""İngilizce: sayfaların, bildirimlerin ve koçun cevaplarının çevrilmesi (web/i18n.py)."""
import json
import re

import pytest
from fastapi.testclient import TestClient

from wellcrew import clock, config
from wellcrew.agents import head_coach
from wellcrew.services import demo_data
from wellcrew.web import i18n

H = {"X-WellCrew": "1"}
QUESTIONS = ["bugün nasılım", "bugün antrenman yapmalı mıyım", "neden taşıdın", "bugün ne yesem",
             "dün gece kaç saat uyudum", "aktif kalori ne demek", "bench press gelişimim nasıl", "30 dk koştum",
             "500 ml su içtim", "dizim ağrıyor", "yarın planım ne",
             "göğsümde ağrı var nefes alamıyorum", "pazartesi 18:00 futbol ekle", "merhaba",
             "marketten protein için ne alayım", "squat yaptım", "öğlen mercimek çorbası içtim", "akşama ne yesem",
             "bacaklarım çok ağrıyor", "bu hafta nasıl uyudum", "bu hafta kaç adım attım"]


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
    """Dil modelinin yerine geçer: hep aynı çeviriyi verir, kaç kez sorulduğunu sayar."""
    is_fake = False

    def __init__(self, answer: str):
        self.answer, self.calls = answer, 0

    def structured(self, messages, schema, profile):
        self.calls += 1
        return schema(texts=[self.answer])


@pytest.mark.parametrize("turkish, english", [
    ("%57", "57%"),
    ("8.671 adım", "8,671 steps"),
    ("22 Aralık Salı", "Tuesday 22 December"),
    ("Kaydettim. Günlük hedefin artık 2.550 kcal ve 112 g protein.",
     "Saved. Your daily goal is now 2,550 kcal and 112 g protein."),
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
        assert turkish_left({"reply": r["reply"], "action": r["action"]}) == [], question


def test_model_translates_the_rest_once_and_must_keep_the_numbers():
    llm = FakeTranslator("You slept 7 hours, well done.")
    text = "Dün gece 7 saat uyumuşsun, harikasın."
    assert i18n.english({text}, llm) == {text: "You slept 7 hours, well done."}
    assert i18n.english({text}, llm)[text].startswith("You slept") and llm.calls == 1      # ikincisi saklanandan
    wrong = "Dün gece 8 saat uyumuşsun, harikasın."
    assert i18n.english({wrong}, llm) == {wrong: wrong}                                    # sayı değişmiş: çeviri atılır


def test_english_message_is_understood_and_shown_as_written():
    llm = FakeTranslator("dün kaç adım attım")
    assert i18n.turkish("How many steps did I take yesterday?", llm) == "dün kaç adım attım"
    assert i18n.english({"dün kaç adım attım"}, llm) == {"dün kaç adım attım": "How many steps did I take yesterday?"}
