"""Yeni web arayüzü (wellcrew/web): ana sayfanın verisi ve /api/... istekleri.

Tarayıcı açılmaz; FastAPI'nin test istemcisi istekleri doğrudan sunucuya gönderir. Ekrandaki çizimi
static/ana.js yapar; burada sunucunun doğru veriyi verdiği ve düğmelerin işini yaptığı denenir."""
import json
import re
from datetime import date

import pytest
from fastapi.testclient import TestClient

from wellcrew import clock, db
from wellcrew.agents import head_coach
from wellcrew.services import demo_data
from wellcrew.web import views

H = {"X-WellCrew": "1"}


@pytest.fixture
def client():
    from wellcrew.web.server import app
    with TestClient(app) as c:
        yield c


@pytest.fixture
def low_day(tb, llm):
    """Örnek veri: bugün hazırlık düşük; sabah kontrolü antrenmanı taşır."""
    demo_data.load("dusuk_gun", toolbox=tb, llm=llm)
    head_coach.morning(clock.today(), tb, llm, force=True)
    return clock.today()


def test_turkish_time_suffix():
    assert views.de("16:30") == "16:30'da"
    assert views.de("18:00") == "18:00'de"
    assert views.de("17:45") == "17:45'te"
    assert views.de("09:00") == "09:00'da"
    assert views.de("13:00") == "13:00'te"
    assert views.de("10:40") == "10:40'ta"
    assert views.de("12:20") == "12:20'de"


def test_layout_puts_missing_types_under_missing():
    # Ahmet'in telefonu: VO2max hiç gelmiyor
    avail = {"sleep_hours", "hrv_ms", "resting_hr", "steps", "active_kcal", "exercise_min", "distance_km", "weight_kg"}
    lay = views.layout(avail)
    assert lay["left"] == ["sleep_hours", "hrv_ms", "resting_hr"]
    assert lay["right"] == ["steps", "water", "food"]
    assert lay["more"] == ["exercise_min", "active_kcal", "distance_km", "weight_kg"]
    assert lay["missing"] == ["vo2max"]
    # HRV gelmeyen biri: solda yerini sıradaki veri alır, HRV eksiklerde
    lay = views.layout({"sleep_hours", "resting_hr", "steps", "exercise_min", "weight_kg"})
    assert lay["left"] == ["sleep_hours", "resting_hr", "exercise_min"]
    assert "hrv_ms" in lay["missing"] and "exercise_min" not in lay["more"]
    # hiç saat verisi yok: su ve yemek yine görünür
    lay = views.layout(set())
    assert lay["left"] == [] and lay["right"] == ["water", "food"]


def test_page_data_low_day(low_day, tb, llm):
    d = views.ana(tb, llm)
    assert d["demo"] is True and d["today"] == low_day.isoformat()
    assert d["ready"]["state"] == "low" and d["ready"]["word"] == "Dinlen"
    assert d["coach"]["state"] == "moved"
    assert re.search(r"yarın \d\d:\d\d'(da|de|ta|te)$", d["coach"]["pill"])
    assert d["chips"][0] == "Neden taşıdın?"
    assert [t["key"] for t in d["left"]] == ["sleep_hours", "hrv_ms", "resting_hr"]
    assert [t["key"] for t in d["right"]] == ["steps", "water", "food"]
    # nabız "canlı" gösterilmez: her kutuda verinin geldiği zaman yazar
    hr = d["left"][2]
    assert hr["label"] == "Dinlenik nabız" and hr["when"]
    # 14 günlük geçmiş her kutu için hazır
    for key in [t["key"] for t in d["left"] + d["right"] + d["more"]]:
        h = d["history"][key]
        assert len(h["cols"]) == 14 and h["cols"][-1]["label"] == "Bugün" and h["ai"]
    # sabah kontrolünün adımları "Nasıl karar verdim?" için saklandı
    names = [s["name"] for s in d["replay"]["steps"]]
    assert "Toparlanma ajanı" in names and "Takvim ajanı" in names
    assert d["replay"]["time"] == "07:30"


def test_main_page_html_embeds_data(low_day, client):
    r = client.get("/")
    assert r.status_code == 200
    assert "Content-Security-Policy" in r.headers
    m = re.search(r'<script id="wc-data" type="application/json">(.*?)</script>', r.text, re.S)
    data = json.loads(m.group(1))
    assert data["coach"]["state"] == "moved"
    assert "__V__" not in r.text and "<!--DATA-->" not in r.text
    assert client.get("/static/ana.js").status_code == 200


def test_post_needs_wellcrew_header(low_day, client):
    assert client.post("/api/water", json={"ml": 250}).status_code == 403


def test_water_adds_up(low_day, client):
    r = client.post("/api/water", json={"ml": 250}, headers=H)
    assert r.status_code == 200 and r.json()["tile"]["ml"] == 250
    r = client.post("/api/water", json={"ml": 250}, headers=H)
    body = r.json()
    assert body["tile"]["ml"] == 500 and body["tile"]["sub"] == "Kalan 2 L"
    assert body["history"]["cols"][-1]["v"] == 500
    # örnek veri modunda girilen su örnek sayılır (örnek veri temizlenince silinir)
    demo_data.clear()
    assert db.water_by_day("2000-01-01", "2100-01-01") == {}


def test_undo_from_main_page_learns(low_day, client):
    d = client.get("/api/ana").json()
    action_id = d["coach"]["actionId"]
    r = client.post(f"/api/actions/{action_id}/undo", json={"reason": "iyi_hissediyorum"}, headers=H)
    assert r.status_code == 200
    body = r.json()
    assert body["coach"]["state"] == "undone"
    assert body["ready"]["threshold"] == d["ready"]["threshold"] - 5        # eşik 5 puan düştü
    assert "Geri aldım" in body["message"] and "16 Aralık" not in body["message"]
    again = client.post(f"/api/actions/{action_id}/undo", json={"reason": "iyi_hissediyorum"}, headers=H)
    assert again.status_code == 409
    after = client.get("/api/ana").json()["coach"]
    assert after["state"] == "undone" and after["text"].startswith("Geri aldın:")
    assert client.post(f"/api/actions/{action_id}/undo", json={"reason": "yok"}, headers=H).status_code == 400


def test_chat_meal_question_returns_page(low_day, client):
    r = client.post("/api/chat", json={"text": "Bugün ne yesem?"}, headers=H)
    assert r.status_code == 200
    body = r.json()
    assert "Kahvaltı" in body["reply"] or "Öğle" in body["reply"]
    assert body["page"]["coach"]["state"] == "moved"


def test_why_chip_explains_the_move(low_day, client):
    # 15 Aralık OptiPlex denemesi: "Neden taşıdın?" alan dışı sayılıp reddediliyordu
    page = client.get("/api/ana").json()
    assert page["chips"][0] == "Neden taşıdın?"
    reply = client.post("/api/chat", json={"text": "Neden taşıdın?"}, headers=H).json()["reply"]
    assert "ilgili değil" not in reply
    assert "Hazırlık skorun düşük" in reply and "Alt vücut A antrenmanını yarın 16:30 saatine taşıdım" in reply
    # soru eklenen seansı sorarsa önce onun nedeni gelir
    reply = client.post("/api/chat", json={"text": "neden hafif seans ekledin?"}, headers=H).json()["reply"]
    assert reply.startswith("Düşük hazırlık gününde") and "Ayrıca Alt vücut A" in reply
    # geri alındıktan sonra
    action_id = page["coach"]["actionId"]
    client.post(f"/api/actions/{action_id}/undo", json={"reason": "iyi_hissediyorum"}, headers=H)
    reply = client.post("/api/chat", json={"text": "Neden taşıdın?"}, headers=H).json()["reply"]
    assert "sen geri aldın" in reply
    # genel sorular bu yola girmez
    assert not head_coach.WHY.search("neden kas ağrısı olur?")
    assert not head_coach.WHY.search("neden protein eklemeliyim?")


def test_chat_logs_meal_and_food_tile_updates(low_day, client):
    client.post("/api/chat", json={"text": "kahvaltıda 2 yumurta yedim"}, headers=H)
    page = client.get("/api/ana").json()
    food = next(t for t in page["right"] if t["key"] == "food")
    assert food["spark"]["slots"][0] is True and food["value"][0][0] != "0"


def test_morning_button_runs_check(tb, llm, client):
    demo_data.load("dusuk_gun", toolbox=tb, llm=llm)
    d = client.get("/api/ana").json()
    assert d["coach"]["state"] == "run" and d["replay"]["steps"] == []
    assert client.post("/api/morning", json={}, headers=H).status_code == 200
    d = client.get("/api/ana").json()
    assert d["coach"]["state"] == "moved" and d["replay"]["steps"]


def test_no_data_page_still_works(client):
    db.set_setting("demo_today", None)
    d = client.get("/api/ana").json()
    assert d["ready"]["score"] is None and d["ready"]["word"] == "Veri yok"
    assert [t["key"] for t in d["right"]] == ["water", "food"]
    assert len(d["missing"]) == 9
    assert d["coach"]["state"] == "run"
    assert client.get("/").status_code == 200


def test_sync_chip_uses_phone_time(low_day, tb, llm):
    today = low_day.isoformat()
    db.set_setting("shortcuts_last", {"ts": today + "T10:31:00", "file_ts": today + "T10:30:12"})
    d = views.ana(tb, llm)
    assert d["sync"] == "10:30"
    assert next(t for t in d["left"] if t["key"] == "hrv_ms")["when"] == "10:30"
    assert views.chip("2026-12-14", date(2026, 12, 15), today + "T10:30") == "Dün"
    assert views.chip("2026-12-01", date(2026, 12, 15), None) == "1 Ara"
