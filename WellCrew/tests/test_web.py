"""Yeni web arayüzü (wellcrew/web): ana sayfanın verisi ve /api/... istekleri.

Tarayıcı açılmaz; FastAPI'nin test istemcisi istekleri doğrudan sunucuya gönderir. Ekrandaki çizimi
static/ana.js yapar; burada sunucunun doğru veriyi verdiği ve düğmelerin işini yaptığı denenir."""
import json
import re
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from wellcrew import clock, db, memory
from wellcrew.agents import explain, head_coach, morning_graph, recovery
from wellcrew.services import demo_data
from wellcrew.web import takvim, views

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
    # yuvarlağın sağında kendiliğinden gelen hareket verileri; elle girilen su ve yemek değil (Ahmet, 16 Aralık)
    assert lay["right"] == ["steps", "active_kcal", "exercise_min"]
    # su en sonda, isteğe bağlı; öğün yazılmadıysa yemek kutusu hiç yok
    assert lay["more"] == ["distance_km", "weight_kg", "water"]
    assert views.layout(avail, has_food=True)["more"] == ["distance_km", "weight_kg", "water", "food"]
    # VO2max ve onun telefonunun göndermediği ek türler "Eksik veriler"de (tasarımdaki gibi 8 tane)
    assert lay["missing"] == ["vo2max", "walking_hr", "resp_rate", "cardio_recovery", "body_fat", "flights",
                              "stand_min", "mindful_min"]
    # ek türleri gönderen biri: hepsi alttaki küçük kutularda, eksikte yok
    lay = views.layout(avail | {"walking_hr", "flights", "body_fat"})
    assert lay["more"][-4:] == ["walking_hr", "body_fat", "flights", "water"] and "flights" not in lay["missing"]
    # HRV gelmeyen biri: solda yerini alttaki sıradaki veri alır, HRV eksiklerde; sağdaki hareket verisi yerinde kalır
    lay = views.layout({"sleep_hours", "resting_hr", "steps", "exercise_min", "weight_kg"})
    assert lay["left"] == ["sleep_hours", "resting_hr", "weight_kg"]
    assert lay["right"] == ["steps", "exercise_min", "active_kcal"] and lay["waiting"] == ["active_kcal"]
    assert "hrv_ms" in lay["missing"] and lay["more"] == ["water"]
    # hiç veri yok: yuvarlağın yanında gelmesi gereken veriler yer tutar, altta yalnız su kutusu
    lay = views.layout(set())
    assert lay["left"] == views.LEFT and lay["right"] == views.RIGHT and lay["more"] == ["water"]


def test_page_data_low_day(low_day, tb, llm):
    d = views.ana(tb)
    assert d["today"] == low_day.isoformat()
    assert d["ready"]["state"] == "low" and d["ready"]["word"] == "Dinlen"
    assert d["coach"]["state"] == "moved"
    assert re.search(r"yarın \d\d:\d\d'(da|de|ta|te)$", d["coach"]["pill"])
    assert d["chips"][0] == "Neden taşıdın?"
    assert [t["key"] for t in d["left"]] == ["sleep_hours", "hrv_ms", "resting_hr"]
    assert [t["key"] for t in d["right"]] == ["steps", "active_kcal", "exercise_min"]
    assert [t["key"] for t in d["more"]][-2:] == ["water", "food"]        # örnek veride öğün var
    # nabız "canlı" gösterilmez: her kutuda verinin geldiği zaman yazar
    hr = d["left"][2]
    assert hr["label"] == "Dinlenik nabız" and hr["when"]
    # 14 günlük geçmiş her kutu için hazır
    for key in [t["key"] for t in d["left"] + d["right"] + d["more"]]:
        h = d["history"][key]
        assert len(h["cols"]) == 14 and h["cols"][-1]["label"] == "Bugün" and h["ai"]


def test_extra_types_get_their_own_small_tiles(low_day, tb, llm):
    """Telefonu yürüme nabzı, vücut yağı ve kat gönderen kullanıcı: üçü de alttaki küçük kutularda, eksikte değil."""
    for i in range(5):
        d = (low_day - timedelta(days=i)).isoformat()
        db.upsert_metrics(d, source="iphone", walking_hr=95 + i, body_fat=21.5 + i / 10, flights=10 + i)
    d = views.ana(tb)
    more = {t["key"]: t for t in d["more"]}
    assert {"walking_hr", "body_fat", "flights"} <= set(more)
    assert more["body_fat"]["value"] == [["%21,5", ""]] and more["walking_hr"]["value"] == [["95", "atım/dk"]]
    assert more["flights"]["value"] == [["10", "kat"]]
    labels = [m["label"] for m in d["missing"]]
    assert "Kat çıkma" not in labels and "Farkındalık" in labels
    assert d["history"]["flights"]["kind"] == "bar" and "kat çıktın" in d["history"]["flights"]["ai"]
    assert d["history"]["body_fat"]["kind"] == "dot" and d["history"]["body_fat"]["big"] == ["%21,5", ""]
    assert d["history"]["walking_hr"]["ai"].startswith("14 günlük ortalaman")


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


def test_undo_from_main_page_learns(low_day, client):
    d = client.get("/api/ana").json()
    action_id = d["coach"]["actionId"]
    r = client.post(f"/api/actions/{action_id}/undo", json={"reason": "iyi_hissediyorum"}, headers=H)
    assert r.status_code == 200
    body = r.json()
    page, message = body["page"], body["message"]                           # sayfanın bütün kartları birlikte yenilenir
    assert page["coach"]["state"] == "undone" and page["coach"]["text"] == message
    assert page["ready"]["threshold"] == d["ready"]["threshold"] - 5        # eşik 5 puan düştü
    assert "Geri aldım" in message and "16 Aralık" not in message
    notes = [r["note"] for r in page["cards"]["done"] if r["undone"]]       # eklenen hafif seans da geri alındı
    assert notes.count("geri aldın") == 1 and "birlikte geri alındı" in notes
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
    assert not explain.WHY.search("neden kas ağrısı olur?")
    assert not explain.WHY.search("neden protein eklemeliyim?")


def test_chat_logs_meal_and_food_tile_updates(low_day, client):
    client.post("/api/chat", json={"text": "kahvaltıda 2 yumurta yedim"}, headers=H)
    page = client.get("/api/ana").json()
    assert all(t["key"] != "food" for t in page["left"] + page["right"])      # yemek yuvarlağın yanında değil
    food = next(t for t in page["more"] if t["key"] == "food")
    assert food["spark"]["slots"][0] is True and food["value"][0][0] != "0"


def test_morning_button_runs_check(tb, llm, client):
    demo_data.load("dusuk_gun", toolbox=tb, llm=llm)
    d = client.get("/api/ana").json()
    assert d["coach"]["state"] == "run"
    assert client.post("/api/morning", json={}, headers=H).status_code == 200
    d = client.get("/api/ana").json()
    assert d["coach"]["state"] == "moved"


def test_no_data_page_still_works(client):
    db.set_setting("demo_today", None)
    d = client.get("/api/ana").json()
    assert d["ready"]["score"] is None and d["ready"]["word"] == "Nasılsın?"
    assert all(t["waiting"] for t in d["left"] + d["right"]) and [t["key"] for t in d["more"]] == ["water"]
    assert len(d["missing"]) == 10 and d["chips"][0] == "Bugün iyiyim"
    assert d["coach"]["state"] == "run"            # giriş kapalıyken (tek kullanıcı) eskisi gibi
    assert client.get("/").status_code == 200


def test_sync_chip_uses_phone_time(low_day, tb, llm):
    today = low_day.isoformat()
    db.set_setting("shortcuts_last", {"ts": today + "T10:30:12"})
    d = views.ana(tb)
    assert d["sync"] == "10:30"
    assert next(t for t in d["left"] if t["key"] == "hrv_ms")["when"] == "10:30"
    assert views.chip("2026-12-14", date(2026, 12, 15), today + "T10:30") == "Dün"
    assert views.chip("2026-12-01", date(2026, 12, 15), None) == "1 Ara"


# --- takvim sayfası ---------------------------------------------------------------------------------

def test_takvim_shows_the_move(low_day, client):
    d = client.get("/api/takvim").json()
    monday = clock.monday_of(clock.today())
    assert d["title"] == takvim.week_title(monday) and d["sub"] == "Koç bu hafta 1 antrenmanı taşıdı."
    tue, wed = d["days"][1], d["days"][2]
    assert tue["today"] and tue["ghosts"][0]["title"] == "Alt vücut A"
    assert tue["ghosts"][0]["low"]                 # eski yerin başında koçun eklediği hafif seans var
    moved = next(e for e in wed["ev"] if e["title"] == "Alt vücut A")
    assert moved["move"] == {"col": 1, "top": 480.0} and moved["badge"] and moved["time"] == "16:30, 60 dk"
    card = d["cards"][0]
    assert card["title"] == "Alt vücut A yarın 16:30'da" and card["sub"].startswith("Eski saati bugün 18:00.")
    assert tue["cards"] == [0] and wed["cards"] == [0]
    row = next(r for r in wed["rows"] if r["id"] == moved["id"])
    assert row["tag"] == "Koç" and row["ex"][0]["dose"] == "3×8"
    assert tue["menu"]["meals"][0]["slot"] == "Kahvaltı"
    assert {x["k"] for x in d["legend"]} >= {"w", "k", "c", "g"}
    assert d["height"] == 672.0 and d["labels"][0] == {"t": "08", "top": 0.0}


def test_takvim_page_html(low_day, client):
    r = client.get("/takvim")
    assert r.status_code == 200 and 'id="wc-data"' in r.text and "Content-Security-Policy" in r.headers
    assert client.get("/api/takvim?week=2").status_code == 422


def test_takvim_undo_puts_workout_back(low_day, client):
    d = client.get("/api/takvim").json()
    r = client.post(f"/api/actions/{d['cards'][0]['actionId']}/undo", json={"reason": "saat_uymuyor"}, headers=H)
    assert r.status_code == 200
    d = client.get("/api/takvim").json()
    tue = d["days"][1]
    assert not tue["ghosts"] and any(e["title"] == "Alt vücut A" and e["top"] == 480.0 for e in tue["ev"])
    assert not any(e["title"] == "Hafif seans" for e in tue["ev"])       # bağlı hafif seans da geri alındı
    assert d["cards"][0]["state"] == "undone" and d["cards"][0]["undoneTitle"] == "Alt vücut A yine bugün 18:00'de"


def test_plan_next_week(low_day, client):
    d = client.get("/api/takvim?week=1").json()
    assert d["canPlan"] and not d["plan"]
    assert d["title"] == takvim.week_title(clock.monday_of(clock.today()) + timedelta(days=7))
    page = client.post("/api/weekly", json={}, headers=H).json()["page"]
    assert page["plan"] and not page["canPlan"]
    assert any(e["k"] == "w" for day in page["days"] for e in day["ev"])
    assert page["sub"].endswith("planlı; değişiklik yok.")


def test_takvim_hours_grow_for_early_events(tb, llm, client):
    demo_data.load("normal", toolbox=tb, llm=llm)
    monday = clock.monday_of(clock.today())
    db.add_event({"id": "erken", "title": "Sabah koşusu", "start": f"{monday}T06:30", "end": f"{monday}T07:15",
                  "kind": "external", "created_by_agent": False})
    d = client.get("/api/takvim").json()
    assert d["labels"][0] == {"t": "06", "top": 0.0} and d["height"] == 16 * 48
    ev = next(e for e in d["days"][0]["ev"] if e["id"] == "erken")
    assert ev["top"] == 24.0 and ev["h"] == 36.0 and ev["k"] == "c"


# --- Ayarlar ---------------------------------------------------------------------------------------

def _page_data(html: str) -> dict:
    return json.loads(re.search(r'<script id="wc-data" type="application/json">(.*?)</script>', html, re.S).group(1))


def test_coach_only_suggests_when_the_switch_is_off(tb, llm, client):
    """Ayarlar > Profil'deki anahtar kapalıyken sabah kontrolü takvime dokunmaz; taşımayı öneri olarak yazar."""
    demo_data.load("dusuk_gun", toolbox=tb, llm=llm)
    today = clock.today().isoformat()
    heavy = [e for e in db.events_between(today, today) if e["kind"] == "training"]
    assert client.post("/api/kendiliginden", json={"on": False}, headers=H).json() == {"on": False}
    assert _page_data(client.get("/ayarlar").text)["actsAlone"] is False
    r = head_coach.morning(clock.today(), tb, llm, force=True)
    assert r["action_ids"] == [] and r["tips"]
    assert [e["start"] for e in db.events_between(today, today) if e["kind"] == "training"] == [e["start"] for e in heavy]
    note = db.list_notifications(1)[0]["text"]
    assert "taşımanı öneririm" in note and morning_graph.TIPS_NOTE in note
    coach = views.coach(clock.today(), recovery.readiness(clock.today(), tb))
    assert coach["state"] == "tip" and "yarın" in coach["text"] and coach["text"].endswith(morning_graph.TIPS_NOTE)
    # dersle çakışan antrenmanı da taşımaz: takvim işaretler, sohbet boş saati söyler
    db.add_event({"id": "w9", "title": "WellCrew · Kol antrenmanı", "start": f"{today}T21:00", "end": f"{today}T21:45",
                  "kind": "training", "created_by_agent": True})
    d = client.post("/api/etkinlik", headers=H, json={"date": today, "time": "20:45", "minutes": 60, "title": "Kurs"}).json()
    assert d["did"] == [] and [c["id"] for x in d["page"]["days"] for c in x["clash"]] == ["w9"]
    said = client.post("/api/chat", headers=H, json={"text": "derslerimle çakışan antrenman var mı?"}).json()["reply"]
    assert said.startswith("Evet, çakışma var") and "Kol" in said and "Kurs" in said
    # açınca yine kendisi taşır
    client.post("/api/kendiliginden", json={"on": True}, headers=H)
    assert head_coach.morning(clock.today(), tb, llm, force=True)["action_ids"]


def test_ayarlar_page_html(low_day, client):
    r = client.get("/ayarlar")
    assert r.status_code == 200 and "Content-Security-Policy" in r.headers
    d = _page_data(r.text)
    assert d["actsAlone"] is True and d["profile"]["phone"] == {"state": "demo", "text": "Yüklenen dosya"}
    assert client.get("/static/ayarlar.js").status_code == 200 and client.get("/static/ayarlar.css").status_code == 200


@pytest.mark.parametrize("path", ["/", "/takvim", "/ayarlar", "/hedef"])
def test_customer_never_sees_technical_words(low_day, client, path):
    """Ahmet, 24 Aralık: site bir ürün; dil modeli, ajan ve örnek veri yazıları müşteriye görünmez (yasal metin hariç)."""
    text = re.sub(r"<!--.*?-->", "", client.get(path).text, flags=re.S)
    found = re.findall(r"(?i)evren|gemma|ollama|langgraph|yapay zek|dil modeli|ajan|örnek veri|simülasyon|\bdemo\b(?!\")", text)
    assert found == []


def _png_size(body: bytes) -> str:
    assert body[:8] == b"\x89PNG\r\n\x1a\n"
    return f"{int.from_bytes(body[16:20], 'big')}x{int.from_bytes(body[20:24], 'big')}"


def test_pages_show_the_logo_and_icons(low_day, client):
    for path in ("/", "/takvim", "/ayarlar"):
        html = client.get(path).text
        assert "<!--ICONS-->" not in html and "<!--MARK-->" not in html and "mark.svg" not in html
        assert 'rel="apple-touch-icon"' in html and 'rel="manifest"' in html and 'href="/favicon.ico"' in html
        brand = re.search(r'class="brand"[^>]*>(<svg.*?</svg>)', html, re.S).group(1)
        assert 'width="32"' in brand and 'aria-hidden="true"' in brand
        assert "class=" not in brand and "xmlns" not in brand            # sayfanın CSS'indeki .wl ile çakışmaz
        assert "<!--MARK" not in html and "M8.5 12l3.4" not in html       # eski mürdüm yuvarlak logo kalmadı
        ids = re.findall(r'id="(wcg-\d+)"', html)                       # logonun renk geçişi her kopyada ayrı
        assert ids and len(ids) == len(set(ids)) and f"url(#{ids[0]})" in brand


def test_icons_are_served(client):
    r = client.get("/favicon.ico")
    assert r.status_code == 200 and r.content[:4] == b"\x00\x00\x01\x00"     # .ico dosyası
    assert client.get("/static/img/favicon.svg").headers["content-type"].startswith("image/svg+xml")
    assert _png_size(client.get("/static/img/apple-touch-icon.png").content) == "180x180"
    man = client.get("/static/site.webmanifest").json()
    assert man["name"] == "WellCrew" and man["start_url"] == "/"
    for icon in man["icons"]:
        r = client.get(icon["src"])
        assert r.headers["content-type"] == "image/png" and _png_size(r.content) == icon["sizes"]


def test_profile_save(client):
    body = {"age": 23, "height_cm": 180, "weight_kg": 76.5, "target_weight_kg": 70, "weeks_to_target": 12,
            "training_days": 3, "session_minutes": 45, "preferred_hour": 19, "sex": "male", "goal": "kas",
            "equipment": "dambil", "activity": "az", "level": "yeni", "limitations": []}
    r = client.post("/api/profile", json=body, headers=H)
    assert r.status_code == 200
    reply = r.json()["reply"]
    assert reply.startswith("Kaydettim.") and "kcal" in reply and "g protein" in reply
    p = db.get_profile()
    assert p["weight_kg"] == 76.5 and p["training_days"] == 3 and p["goal"] == "kas"
    assert p["target_weight_kg"] is None            # hedef kilo yalnız "Kilo ver" hedefinde saklanır
    assert db.get_setting("profile_confirmed") is True
    bad = client.post("/api/profile", json=dict(body, age=200), headers=H)
    assert bad.status_code == 400 and bad.json()["detail"] == "Yaş 14 ile 90 arasında olmalı."
    heavier = client.post("/api/profile", json=dict(body, goal="kilo_ver", target_weight_kg=80), headers=H)
    assert heavier.status_code == 400
    assert client.post("/api/profile", json=dict(body, goal="uc"), headers=H).status_code == 400
    ok = client.post("/api/profile", json=dict(body, goal="kilo_ver"), headers=H)
    assert ok.status_code == 200 and db.get_profile()["target_weight_kg"] == 70


def test_health_file_upload_without_sign_in(client):
    """Giriş kapalıyken de Sağlık dosyası yüklenir (tek kullanıcının veritabanına); okunurken ikinci dosya beklemez,
    hemen 'hâlâ okunuyor' der."""
    import time

    from tests.test_accounts import health_zip
    from wellcrew import config
    from wellcrew.web import gecmis
    raw = {**H, "Content-Type": "application/octet-stream"}
    gecmis._jobs[""] = {"state": "okuyor", "records": 200000}
    try:
        r = client.post("/api/hesap/saglik-dosyasi", headers=raw, content=health_zip("export"))
        assert r.status_code == 409 and "okunuyor" in r.json()["detail"]
        assert client.get("/api/hesap/saglik-dosyasi").json() == {"state": "okuyor", "records": 200000}
    finally:
        gecmis._jobs.pop("", None)
    assert client.post("/api/hesap/saglik-dosyasi", headers=raw, content=health_zip("export")).status_code == 202
    for _ in range(300):
        state = client.get("/api/hesap/saglik-dosyasi").json()
        if state["state"] == "bitti":
            break
        time.sleep(0.05)
    assert state["days"] == 2
    today = date.today().isoformat()
    assert db.metrics_between(today, today)[0]["steps"] == 5200
    assert not list(config.DATA_DIR.glob("saglik-yukleme-*"))


# --- Takvim > Antrenmanlarım ve takvime elle ekleme (Ahmet, 17 Aralık) -----------------------------------

def test_workouts_view_add_and_delete(tb, llm, client):
    demo_data.load("normal", toolbox=tb, llm=llm)
    page = takvim.takvim(tb)
    assert page["sport"]["days"] and takvim.takvim(tb, 1)["sport"] is None
    assert page["sport"]["days"] and page["sport"]["weeks"][-1]["label"] == "Bu hafta"
    assert any(p["name"] == "Bench press" for p in page["sport"]["progress"])
    today = clock.today().isoformat()
    d = client.post("/api/antrenman", headers=H, json={"date": today, "name": "bench", "sets": 4, "reps": 6,
                                                       "weight_kg": 65}).json()
    row = next(r for r in d["days"][0]["rows"] if r["name"] == "Bench press")
    assert d["days"][0]["label"] == "Bugün" and row["dose"].startswith("4×6") and "65 kg" in row["dose"]
    assert "Sen ekledin" in (row["src"], d["days"][0]["src"])
    # koç da görür: veri paketinde bugünkü bench 4×6, 65 kg
    from wellcrew.agents import insight
    assert "65 kg" in insight.data_pack(tb)["antrenmanlar"]["hareketler"]["bench press"]["son"]
    d = client.post(f"/api/antrenman/{row['id']}/sil", headers=H).json()
    assert all(r["id"] != row["id"] for g in d["days"] for r in g["rows"])
    assert client.post(f"/api/antrenman/{row['id']}/sil", headers=H).status_code == 404


def test_workout_input_is_checked(client):
    today = clock.today()
    bad = [{"date": (today + timedelta(days=1)).isoformat(), "name": "squat", "sets": 3, "reps": 5},
           {"date": today.isoformat(), "name": "squat"},
           {"date": today.isoformat(), "name": "squat", "sets": 99, "reps": 5},
           {"date": "17-12-2026", "name": "squat", "sets": 3}]
    for body in bad:
        assert client.post("/api/antrenman", headers=H, json=body).status_code == 422, body
    assert client.post("/api/antrenman", json=bad[1]).status_code == 403          # X-WellCrew başlığı yok
    d = client.post("/api/antrenman", headers=H, json={"date": today.isoformat(), "name": "koşu",
                                                       "duration_min": 30, "distance_km": 5}).json()
    row = d["days"][0]["rows"][0]
    assert row["cardio"] and row["dose"] == "30 dk · 5 km"


def rows_of(page: dict) -> dict:
    return {x["id"]: x for d in page["days"] for x in d["rows"]}


def test_manual_event_on_calendar(tb, llm, client):
    demo_data.load("normal", toolbox=tb, llm=llm)
    day = clock.today().isoformat()
    r = client.post("/api/etkinlik", headers=H, json={"date": day, "time": "20:30", "minutes": 90, "training": True,
                                                      "title": "Halı saha", "note": "Krampon ve su al"})
    assert r.status_code == 200
    d = r.json()
    assert d["date"] == day and d["week"] == 0
    ev = next(e for e in db.events_between(day, day) if e["title"] == "Halı saha")
    assert not ev["created_by_agent"] and ev["kind"] == "training"
    # koç dokunmaz: Takvim ajanı yalnız kendi eklediği antrenmanları taşır
    from wellcrew.agents.calendar_agent import CalendarAgent
    assert ev["id"] not in {e["id"] for e in CalendarAgent(tb, "normal", day).training_events(day, day)}
    mine = rows_of(d["page"])[ev["id"]]                         # sayfada turuncu antrenman kutusu, notu ve sil düğmesi
    assert mine["k"] == "w" and mine["edit"] == {"date": day, "time": "20:30", "min": 90, "title": "Halı saha",
                                                 "note": "Krampon ve su al", "own": True, "del": True}
    # düzenleme: ad, saat, süre ve not değişir; boşaltılan not silinir
    r = client.post(f"/api/etkinlik/{ev['id']}", headers=H, json={"date": day, "time": "21:00", "minutes": 60,
                                                                  "title": "Halı saha: final", "note": ""})
    new = rows_of(r.json()["page"])[ev["id"]]
    assert (new["time"], new["edit"]["min"], new["edit"]["title"], new["edit"]["note"]) == ("21:00", 60,
                                                                                         "Halı saha: final", "")
    assert client.post(f"/api/etkinlik/{ev['id']}/sil?week=0", headers=H).status_code == 200
    assert db.get_event(ev["id"]) is None
    assert client.post(f"/api/etkinlik/{ev['id']}/sil?week=0", headers=H).status_code == 404
    # ders koçun antrenmanının üstüne gelirse antrenman aynı gün boş saate gider, sebebi yazar, geri alınabilir
    monday = clock.monday_of(clock.today()) + timedelta(days=7)
    db.add_event({"id": "w1", "title": "WellCrew · Bacak antrenmanı", "start": f"{monday}T10:00", "end": f"{monday}T11:00",
                  "kind": "training", "created_by_agent": True})
    lesson = {"date": str(monday), "time": "09:00", "minutes": 180, "title": "Ders"}
    d = client.post("/api/etkinlik", headers=H, json=lesson).json()
    moved, act = db.get_event("w1"), db.list_actions(1)[0]
    assert d["did"] == [act["summary"]] and act["summary"].startswith("Bacak antrenmanını ")
    assert moved["start"][:10] == str(monday) and (moved["start"][11:] >= "12:00" or moved["end"][11:] <= "09:00")
    assert "Ders" in act["reason"] and not any(x["clash"] for x in d["page"]["days"])
    # geri alınca çakışma görünür, koç aynı antrenmanı bir daha kendisi taşımaz; düğmeye basınca taşır
    assert client.post(f"/api/actions/{act['id']}/undo", headers=H, json={"reason": "diger"}).status_code == 200
    lesson_id = next(e["id"] for e in db.events_between(str(monday), str(monday)) if e["title"] == "Ders")
    d = client.post(f"/api/etkinlik/{lesson_id}", headers=H, json={**lesson, "minutes": 170}).json()
    card = d["page"]["days"][0]["clash"][0]
    assert d["did"] == [] and card["id"] == "w1" and card["free"] and db.get_event("w1")["start"].endswith("10:00")
    assert rows_of(d["page"])["w1"]["tag"] == "Çakışıyor"
    d = client.post("/api/etkinlik/w1/tasi", headers=H).json()
    assert d["did"] and not d["page"]["days"][0]["clash"]
    assert client.post("/api/etkinlik/w1/tasi", headers=H).status_code == 409


def test_coach_event_can_be_edited_and_deleted(tb, llm, client):
    """Koçun etkinliğinin günü, saati, süresi ve notu değişir; adı koçundur. Google'dan gelen etkinlik silinemez."""
    demo_data.load("normal", toolbox=tb, llm=llm)
    today = clock.today()
    ev = next(e for e in db.events_between(today.isoformat(), (clock.monday_of(today) + timedelta(days=6)).isoformat())
              if e["created_by_agent"] and e["kind"] == "training")
    body = {"date": ev["start"][:10], "time": "10:15", "minutes": 40, "title": "Başka ad", "note": "Kemeri unutma"}
    assert client.post(f"/api/etkinlik/{ev['id']}", headers=H, json=body).status_code == 200
    now = db.get_event(ev["id"])
    assert now["start"][11:] == "10:15" and now["end"][11:] == "10:55" and now["title"] == ev["title"]
    assert now["details"] == {**ev["details"], "note": "Kemeri unutma"}
    assert client.post(f"/api/etkinlik/{ev['id']}/sil?week=0", headers=H).status_code == 200
    assert db.get_event(ev["id"]) is None

    db.add_event({"id": "g1", "title": "Ders", "start": f"{today}T09:00", "end": f"{today}T10:00",
                     "kind": "external", "created_by_agent": False, "external_id": "g1"})
    assert client.post("/api/etkinlik/g1/sil?week=0", headers=H).status_code == 403


def test_manual_event_input_is_checked(client):
    day = clock.today().isoformat()
    for body in [{"date": day, "time": "25:99", "minutes": 60, "title": "x"},
                 {"date": day, "time": "18:00", "minutes": 4, "title": "x"},
                 {"date": day, "time": "18:00", "minutes": 60, "title": ""},
                 {"date": "2030-01-01", "time": "18:00", "minutes": 60, "title": "uzak"}]:
        assert client.post("/api/etkinlik", headers=H, json=body).status_code == 422, body


# --- ana sayfanın yan kartları (cards.py) ---------------------------------------------------------------

def test_side_cards_with_data(low_day, client):
    c = client.get("/api/ana").json()["cards"]
    assert c["start"] is None                                   # örnek veride "Başlarken" yok
    assert c["next"]["title"] == "Hafif seans" and c["next"]["when"] == "Bugün 18:00"
    assert [d["state"] for d in c["week"]["days"]].count("done") >= 1
    assert [b["label"] for b in c["week"]["bars"]] == ["Kuvvet antrenmanı", "Haftalık hareket"]
    assert len(c["menu"]["meals"]) == 4
    assert any("taşıdım" in a["text"] for a in c["done"])


def test_week_card_shows_done_and_left(low_day, client):
    """Her günün halkası gerçek kaydı ya da planı gösterir: dolu yapıldı, boş planlandı."""
    week = client.get("/api/ana").json()["cards"]["week"]
    today = clock.today()
    monday = clock.monday_of(today)
    did = {w["date"]: bool(w["sets"]) for w in db.workouts_between(monday.isoformat(), today.isoformat())}
    for i, d in enumerate(week["days"]):
        iso = (monday + timedelta(days=i)).isoformat()
        assert (d["state"] == "done") == (iso in did) and d["today"] == (iso == today.isoformat())
        assert d["tip"].startswith({"done": ("Kuvvet yapıldı", "Kardiyo yapıldı"), "plan": "Planlanan: ",
                                    "": "Dinlenme günü"}[d["state"]])
    left = [d for d in week["days"] if d["state"] == "plan" and d["k"] == "w"]
    bar = week["bars"][0]
    assert bar["now"] == len([1 for strength in did.values() if strength]) and bar["goal"] >= bar["now"] + len(left)
    assert all(d["tip"].split(": ")[1] in bar["sub"] for d in left)


def test_new_user_steps_and_first_week(client):
    """Boş hesap: sıradaki adımlar görünür; "İlk haftanı planla" bu haftanın kalan günlerine plan yapar."""
    steps = client.get("/api/ana").json()["cards"]["start"]["steps"]
    assert [s["done"] for s in steps] == [False] * 5
    r = client.post("/api/weekly", json={"first": True}, headers=H)
    assert r.status_code == 200
    today, days = clock.today(), r.json()["page"]["days"]
    assert not any(d["ev"] for d in days if d["date"] < today.isoformat())
    steps = client.get("/api/ana").json()["cards"]["start"]["steps"]
    assert steps[2]["done"] and not steps[3]["done"]


def test_injury_from_chat_changes_the_plan_and_can_be_undone(low_day, client):
    r = client.post("/api/chat", json={"text": "dizim ağrıyor"}, headers=H).json()
    assert r["action"]["pill"].endswith("bölgeni zorlayan hareketleri çıkardım")
    assert db.get_profile()["limitations"] == ["diz"]
    u = client.post(f"/api/actions/{r['action']['actionId']}/undo", json={"reason": "diger"}, headers=H)
    assert u.status_code == 200 and db.get_profile()["limitations"] == []


def test_injury_in_profile_changes_the_plan(low_day, client):
    v = _page_data(client.get("/ayarlar").text)["profile"]["v"]
    r = client.post("/api/profile", json={**v, "limitations": ["diz"]}, headers=H)
    assert "Takvimindeki antrenmanlardan diz bölgeni zorlayan hareketleri çıkardım" in r.json()["reply"]
    names = {x["name"].lower() for d in client.get("/api/takvim").json()["days"] for row in d["rows"] for x in row["ex"]
             if d["date"] >= clock.today().isoformat()}
    assert "squat" not in names
    assert client.post("/api/profile", json={**v, "limitations": ["kulak"]}, headers=H).status_code == 400


def test_beginner_sees_how_to_do_each_exercise(low_day, client):
    rows = lambda: [x for d in client.get("/api/takvim").json()["days"] for r in d["rows"] for x in r["ex"]]   # noqa: E731
    assert not any(x["how"] for x in rows())
    db.save_profile({"level": "yeni"})
    assert any(x["how"] for x in rows())


def test_what_the_coach_knows_can_be_forgotten(client):
    """Ana sayfadaki "Hakkında bildikleri": zorlanan bölge, kural ve söylenen bilgi; hepsi tek düğmeyle unutulur."""
    memory.add("kural", "'brokoli' yemeğini menüye koyma", rule_type="exclude_food", params={"food": "brokoli"})
    memory.add("bilgi", "Pazartesi akşamları futbol oynuyor.")
    db.save_profile({"limitations": ["diz"]})
    rows = client.get("/api/ana").json()["cards"]["knows"]
    assert [r["label"] for r in rows] == ["Diz bölgeni zorlamaz", "Brokoli yok", "Pazartesi akşamları futbol oynuyor"]
    for left in (2, 1, 0):
        key = client.get("/api/ana").json()["cards"]["knows"][0]["id"]
        page = client.post(f"/api/bildikleri/{key}/unut", headers=H).json()["page"]
        assert len(page["cards"]["knows"]) == left
    assert db.get_profile()["limitations"] == []
    assert client.post(f"/api/bildikleri/{key}/unut", headers=H).status_code == 404
