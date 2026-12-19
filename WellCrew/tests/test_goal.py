"""İlk girişte hedef belirleme (Ahmet, 17 Aralık 2026): koçun önerisi, "Kilo al" hedefi ve /hedef sayfası."""
import pytest
from fastapi.testclient import TestClient

from wellcrew import db
from wellcrew.agents import goal_advice, nutrition
from wellcrew.llm import FakeLLM
from wellcrew.web import ayarlar, hedef

H = {"X-WellCrew": "1"}


class Talker(FakeLLM):
    """Gerçek model gibi davranır: verilen cevabı aynen döndürür."""
    is_fake = False

    def __init__(self, text):
        super().__init__()
        self.text = text

    def chat(self, messages, **k):
        return self.text


def test_plan_by_body():
    over = goal_advice.plan("male", 22, 178, 92)
    assert over["state"] == "ust" and over["goal"] == "kilo_ver"
    assert over["range"] == [59.0, 78.5] and over["target"] == 83.0 and over["weeks"] == 18
    big = goal_advice.plan("male", 40, 180, 130)               # büyük hedef adım adım: ilk hedef en çok %10
    assert big["target"] == 117.0 and big["weekly"] <= 0.5
    under = goal_advice.plan("female", 30, 165, 48)
    assert under["goal"] == "kilo_al" and 48 < under["target"] <= 53 and under["weekly"] <= 0.25
    fine = goal_advice.plan("female", 25, 160, 52)
    assert fine["state"] == "uygun" and fine["goal"] == "kas" and fine["target"] is None
    teen = goal_advice.plan("male", 16, 175, 95)                # gençlere kilo hedefi önerilmez
    assert teen["state"] == "genc" and teen["target"] is None
    assert "18 yaşından küçük" in goal_advice.code_text(teen)


def test_code_text_has_the_numbers():
    text = goal_advice.code_text(goal_advice.plan("male", 22, 178, 92))
    assert "59 ile 78,5 kg" in text and "92 kg" in text and "83 kg" in text and "18 haftada" in text
    assert "obez" not in text.lower() and "doktor" not in text.lower()
    text = goal_advice.code_text(goal_advice.plan("female", 30, 165, 48))
    assert "0,25 kg" in text and "kiloya çıkmak" in text


def test_model_text_is_checked():
    good = ("Boyuna göre sağlıklı kilo aralığın 59 ile 78,5 kg arası, şu an 92 kg'sın. "
            "Haftada 0,5 kg vererek 18 haftada 83 kg'a inebilirsin. Karar senin.")
    r = goal_advice.advice("male", 22, 178, 92, Talker(good))
    assert r["used_model"] and r["text"].startswith("Boyuna göre")
    bad = "Sağlıklı kilon 70 kg. 6 haftada 15 kg verebilirsin. Hadi başlayalım."
    r = goal_advice.advice("male", 22, 178, 92, Talker(bad))
    assert not r["used_model"] and "15 kg" not in r["text"] and "83 kg" in r["text"]
    r = goal_advice.advice("male", 22, 178, 92, FakeLLM())
    assert not r["used_model"] and r["goal"] == "kilo_ver"
    # 18 yaş altı: model hiç çağrılmaz, yetişkin aralığı söylenmez (EVREN denetimi, 17 Aralık)
    r = goal_advice.advice("male", 16, 175, 95, Talker("Boyuna göre sağlıklı kilo aralığın 57-76 kg. Tamam."))
    assert not r["used_model"] and "57" not in r["text"] and "18 yaşından küçük" in r["text"]


def test_gain_goal_in_nutrition_and_profile():
    base = dict(db.DEFAULT_PROFILE, weight_kg=50, height_cm=170, age=25)
    keep = nutrition.targets(dict(base, goal="koru"))
    gain = nutrition.targets(dict(base, goal="kilo_al", target_weight_kg=56, weeks_to_target=24))
    assert keep["kcal"] < gain["kcal"] <= keep["kcal"] + 510
    raw = {k: db.DEFAULT_PROFILE[k] for k in list(ayarlar.STEPPERS) + list(ayarlar.CHOICES)}
    raw.update(goal="kilo_al", weight_kg=50, target_weight_kg=48, weeks_to_target=10)
    with pytest.raises(ValueError):
        ayarlar.clean_profile(raw)                             # kilo alırken hedef daha az olamaz
    raw["target_weight_kg"] = 55
    assert ayarlar.clean_profile(raw)["target_weight_kg"] == 55
    raw.update(goal="kas")
    assert ayarlar.clean_profile(raw)["target_weight_kg"] is None


def test_goal_page_and_advice_route():
    from wellcrew.web.server import app
    with TestClient(app) as c:
        r = c.get("/hedef")
        assert r.status_code == 200 and 'x-data="hedef"' in r.text and "wheel.js" in r.text
        a = c.post("/api/hedef/oneri", headers=H, json={"sex": "female", "age": 30, "height_cm": 165,
                                                        "weight_kg": 48}).json()
        assert a["goal"] == "kilo_al" and a["text"]
        assert c.post("/api/hedef/oneri", headers=H, json={"sex": "x", "age": 30, "height_cm": 165,
                                                           "weight_kg": 48}).status_code == 422
        assert c.post("/api/hedef/oneri", headers=H, json={"sex": "male", "age": 30, "height_cm": 300,
                                                           "weight_kg": 48}).status_code == 422
        # giriş kapalıyken (tek kullanıcı) ana sayfa /hedef'e göndermez
        assert not hedef.needs_goal() and c.get("/", follow_redirects=False).status_code == 200
        assert "Koçla yeniden belirle" in c.get("/ayarlar").text and "wheel.css" in c.get("/ayarlar").text
