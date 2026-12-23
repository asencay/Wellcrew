"""Hesaplar ve giriş (web sürümü, WELLCREW_AUTH=google): davet, oturum, kayıt (açık rıza), her kullanıcının verisinin
ayrı kalması, telefonun kişiye özel adresi, Google Takvim izni, hesabı silme.

Google'a gerçekten gidilmez: Google'ın kodu izin anahtarına çevirdiği adım (auth.exchange_code) sahtesiyle
değiştirilir; geri kalan her şey (çerezler, yönlendirmeler, veritabanları) gerçek çalışır."""
import base64
import json
import os
import re
import runpy
import stat
import time
from datetime import date
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from wellcrew import accounts, config, db, scheduler
from wellcrew.integrations import google_api
from wellcrew.services import sample
from wellcrew.web import auth

H = {"X-WellCrew": "1"}
ADMIN = "yonetici@gmail.com"
SAMPLE = """kod;baslangic;bitis;deger;birim;kaynak
adim;2026-12-14 10:00;2026-12-14 11:00;4200;count;iPhone
adim;2026-12-15 10:00;2026-12-15 11:00;6100;count;iPhone
nabiz;2026-12-15 07:00;2026-12-15 07:00;58;count/min;Watch
"""


@pytest.fixture
def site(monkeypatch):
    """Giriş açık bir sunucu; Google'ın cevabı sahte. ACCOUNT['email'] değiştirilerek farklı kişiler giriş yapar."""
    monkeypatch.setattr(config, "AUTH", "google")
    monkeypatch.setattr(config, "GOOGLE_CLIENT_ID", "test-istemci.apps.googleusercontent.com")
    monkeypatch.setattr(config, "GOOGLE_CLIENT_SECRET", "test-gizli")
    monkeypatch.setattr(config, "ADMIN_EMAIL", ADMIN)
    monkeypatch.setattr(config, "PUBLIC_URL", "")
    monkeypatch.setattr(config, "REQUIRE_USER", False)        # sunucu açılınca True olur; test bitince geri alınır
    auth._recent.clear()
    google = {"email": ADMIN, "name": "Ahmet Deneme", "scope": "openid email profile", "refresh": None}

    def fake_exchange(code, verifier, redirect):
        assert code == "kod-123" and len(verifier) >= 43 and redirect.endswith("/auth/google/callback")
        claims = {"iss": "https://accounts.google.com", "aud": config.GOOGLE_CLIENT_ID, "exp": time.time() + 300,
                  "nonce": google["nonce"], "email": google["email"], "email_verified": True,
                  "sub": "sub-" + google["email"], "name": google["name"]}
        body = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
        out = {"id_token": f"eyJhbGciOiJSUzI1NiJ9.{body}.imza", "access_token": "erisim", "expires_in": 3599,
               "scope": google["scope"]}
        if google["refresh"]:
            out["refresh_token"] = google["refresh"]
        return out

    monkeypatch.setattr(auth, "exchange_code", fake_exchange)
    from wellcrew.web.server import app
    with TestClient(app) as client:
        client.google = google
        yield client


def login(client, email=ADMIN, name="Ahmet Deneme"):
    """Google ile giriş: /auth/google -> (Google) -> /auth/google/callback. Son yönlendirmeyi döndürür."""
    client.google.update(email=email, name=name, scope="openid email profile", refresh=None)
    r = client.get("/auth/google", follow_redirects=False)
    assert r.status_code == 303
    q = parse_qs(urlparse(r.headers["location"]).query)
    assert q["code_challenge_method"] == ["S256"] and q["scope"] == ["openid email profile"]
    client.google["nonce"] = q["nonce"][0]
    r = client.get(f"/auth/google/callback?state={q['state'][0]}&code=kod-123", follow_redirects=False)
    assert r.status_code == 303
    return r.headers["location"]


def sign_up(client, email=ADMIN, name="Ahmet Deneme", takvim=False):
    assert login(client, email, name) == "/kayit"
    assert client.get("/kayit").status_code == 200
    r = client.post("/api/kayit", headers=H, json={"aydinlatma": True, "saglik": True, "sartlar": True,
                                                   "takvim": takvim})
    assert r.status_code == 200, r.text
    return r.json()["next"]


def test_sign_up_in_english(site):
    """Kayıttan önce kullanıcının veritabanı yoktur; İngilizce sayfa yine de çalışır."""
    site.cookies.set("wc-lang", "en")
    assert sign_up(site) == "/hedef"
    assert site.post("/api/hedef/oneri", headers=H, json={"sex": "male", "age": 25, "height_cm": 170, "weight_kg": 70}
                     ).json()["text"].startswith("Your weight (70 kg) is in the healthy range")


# --- hesap modülü -----------------------------------------------------------------------------------

def test_invites_sessions_and_tokens(monkeypatch):
    monkeypatch.setattr(config, "ADMIN_EMAIL", ADMIN)
    monkeypatch.setattr(config, "MAX_USERS", 3)
    accounts.init()
    assert accounts.is_invited(ADMIN) and not accounts.is_invited("a@gmail.com")
    accounts.invite(" A@Gmail.com ")
    accounts.invite("b@gmail.com")
    with pytest.raises(accounts.AccountError):
        accounts.invite("c@gmail.com")          # yönetici + 2 kişi
    with pytest.raises(accounts.AccountError):
        accounts.create_user("x@gmail.com", "sub-x")
    u = accounts.create_user("a@gmail.com", "sub-a", "A")
    assert (accounts.folder(u) / "wellcrew.db").exists()
    with pytest.raises(accounts.AccountError):
        accounts.create_user("a@gmail.com", "sub-a")
    token = accounts.new_session(u["id"])
    assert accounts.session_user(token)["email"] == "a@gmail.com"
    with accounts.connect() as c:          # veritabanında anahtarın kendisi yok, yalnız özeti
        assert c.execute("SELECT COUNT(*) FROM sessions WHERE token_hash=?", (token,)).fetchone()[0] == 0
    accounts.end_session(token)
    assert accounts.session_user(token) is None
    phone = u["phone_token"]
    assert accounts.user_by_phone_token(phone)["id"] == u["id"]
    new = accounts.new_phone_token(u["id"])
    assert accounts.user_by_phone_token(phone) is None and accounts.user_by_phone_token(new)
    p = accounts.put_pending("signup", "veri")
    assert accounts.take_pending("signup", p, keep=True) == "veri"
    assert accounts.take_pending("oauth", p) is None          # türü farklı
    assert accounts.take_pending("signup", p) == "veri" and accounts.take_pending("signup", p) is None
    accounts.delete_user(u["id"])
    assert accounts.get_user(u["id"]) is None and not accounts.folder(u).exists()


def test_user_folders_keep_data_apart(tmp_path, monkeypatch):
    a, b = tmp_path / "users" / "1", tmp_path / "users" / "2"
    for f in (a, b):
        with config.as_user(f):
            db.init_db()
    with config.as_user(a):
        db.add_water("2026-12-15", 250, source="app")
    with config.as_user(a):
        assert db.water_by_day("2026-12-15", "2026-12-15") == {"2026-12-15": 250}
    with config.as_user(b):
        assert db.water_by_day("2026-12-15", "2026-12-15") == {}
    assert db.water_by_day("2026-12-15", "2026-12-15") == {}            # ortak (tek kullanıcı) veritabanı
    monkeypatch.setattr(config, "REQUIRE_USER", True)
    with pytest.raises(RuntimeError):
        db.get_setting("x")


# --- giriş ve kayıt ---------------------------------------------------------------------------------

def test_pages_need_login(site):
    r = site.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/giris"
    assert site.get("/api/ana").status_code == 401
    r = site.get("/giris")
    assert r.status_code == 200 and "Google ile giriş yap" in r.text
    assert "Content-Security-Policy" in r.headers
    assert 'rel="apple-touch-icon"' in r.text and "<!--ICONS-->" not in r.text
    assert "<!--ORBW-->" not in r.text and 'class="wl" pathLength="100"' in r.text     # kürede logo çizilir
    for path in ("/favicon.ico", "/static/site.webmanifest", "/static/img/apple-touch-icon.png"):
        assert site.get(path).status_code == 200                  # simgeler girişten önce de açılır
    r = site.get("/yasal")
    assert r.status_code == 200 and "<!--MARK-->" not in r.text and 'class="brand"' in r.text


def test_sign_up_with_consent(site):
    assert login(site) == "/kayit"
    r = site.post("/api/kayit", headers=H, json={"aydinlatma": True, "saglik": False, "sartlar": True})
    assert r.status_code == 400                                   # açık rıza olmadan hesap açılmaz
    assert accounts.users() == []
    r = site.post("/api/kayit", headers=H, json={"aydinlatma": True, "saglik": True, "sartlar": True})
    assert r.status_code == 200 and r.json()["next"] == "/hedef"
    user = accounts.users()[0]
    assert user["email"] == ADMIN and user["admin"] and not accounts.needs_consent(user)
    # yeni kullanıcı önce boyunu, kilosunu ve hedefini girer (Ahmet, 17 Aralık); ana sayfa onu /hedef'e gönderir
    r = site.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/hedef"
    r = site.get("/hedef")
    assert r.status_code == 200 and 'class="me"' in r.text and 'x-data="hedef"' in r.text
    data = json.loads(re.search(r'<script id="wc-data" type="application/json">(.*?)</script>', r.text, re.S).group(1))
    assert data["first"] == "Ahmet" and data["v"]["sex"] is None and not data["confirmed"]
    adv = site.post("/api/hedef/oneri", headers=H, json={"sex": "male", "age": 22, "height_cm": 178,
                                                          "weight_kg": 92}).json()
    assert adv["goal"] == "kilo_ver" and adv["target"] < 92 and "kg" in adv["text"]
    body = {"age": 22, "height_cm": 178, "weight_kg": 92, "target_weight_kg": adv["target"],
            "weeks_to_target": adv["weeks"], "training_days": 3, "session_minutes": 45, "preferred_hour": 19,
            "sex": "male", "goal": "kilo_ver", "equipment": "salon", "activity": "az", "level": "yeni"}
    assert site.post("/api/profile", headers=H, json=body).status_code == 200
    r = site.get("/")
    assert r.status_code == 200 and 'class="me"' in r.text and 'x-data="hedef"' not in r.text
    with config.as_user(accounts.folder(user)):
        assert db.get_setting("consent")["takvim"] is False
    page = site.get("/ayarlar").text
    assert '"account"' in page and "/api/saglik/" + user["phone_token"] in page
    # ikinci giriş: kayıt sayfası yok, doğrudan ana sayfa
    site.post("/api/cikis", headers=H)
    assert site.get("/", follow_redirects=False).status_code == 303
    assert login(site) == "/"


def test_not_invited_and_bad_state(site):
    assert login(site, "yabanci@gmail.com", "Yabancı") == "/giris?hata=davet"
    assert accounts.users() == []
    r = site.get("/auth/google/callback?state=uydurma&code=kod-123", follow_redirects=False)
    assert r.headers["location"] == "/giris?hata=sure"
    assert "davetli değil" in site.get("/giris?hata=davet").text


def test_each_user_sees_only_own_data(site):
    sign_up(site)
    accounts.invite("ayse@gmail.com")
    assert site.post("/api/water", headers=H, json={"ml": 250}).status_code == 200
    admin = accounts.find_user(ADMIN)
    site.post("/api/cikis", headers=H)
    sign_up(site, "ayse@gmail.com", "Ayşe")
    ayse = accounts.find_user("ayse@gmail.com")
    with config.as_user(accounts.folder(admin)):
        assert sum(db.water_by_day("2000-01-01", "2100-01-01").values()) == 250
    with config.as_user(accounts.folder(ayse)):
        assert db.water_by_day("2000-01-01", "2100-01-01") == {}
    # Ayşe yönetici değil: davet edemez
    assert site.post("/api/hesap/davet", headers=H, json={"email": "x@gmail.com"}).status_code == 403
    # ortak veritabanı hiç kullanılmadı
    with pytest.raises(RuntimeError):
        db.get_setting("x")


def test_consent_text_update_asks_again(site, monkeypatch):
    sign_up(site)
    monkeypatch.setattr(accounts, "CONSENT_VERSION", "2027-01-01")
    r = site.get("/takvim", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/kayit"
    assert site.post("/api/water", headers=H, json={"ml": 250}).status_code == 403
    r = site.get("/kayit")
    assert r.status_code == 200 and '"update": true' in r.text
    r = site.post("/api/kayit", headers=H, json={"aydinlatma": True, "saglik": True, "sartlar": True})
    assert r.json()["next"] == "/"
    assert site.get("/takvim").status_code == 200


# --- telefon, takvim, silme ---------------------------------------------------------------------------

def test_phone_sends_health_data(site):
    sign_up(site)
    user = accounts.users()[0]
    r = site.post(f"/api/saglik/{user['phone_token']}", content=SAMPLE.encode(),
                  headers={"Content-Type": "text/plain"})
    assert r.status_code == 200 and "günün verisi alındı" in r.text
    with config.as_user(accounts.folder(user)):
        rows = {m["date"]: m for m in db.metrics_between("2026-12-14", "2026-12-15")}
        assert rows["2026-12-15"]["steps"] == 6100 and rows["2026-12-15"]["resting_hr"] == 58
        assert db.get_setting("shortcuts_last")["via"] == "web"
    # kestirme JSON da, dosya (türü belirsiz ham gövde) da, form da gönderebilir
    r = site.post(f"/api/saglik/{user['phone_token']}", json={"text": SAMPLE})
    assert r.status_code == 200
    r = site.post(f"/api/saglik/{user['phone_token']}", content=SAMPLE.encode(),
                  headers={"Content-Type": "application/octet-stream"})
    assert r.status_code == 200
    r = site.post(f"/api/saglik/{user['phone_token']}", files={"dosya": ("saglik.txt", SAMPLE.encode(), "text/plain")})
    assert r.status_code == 200
    assert site.post("/api/saglik/yanlis-anahtar", content=b"x").status_code == 404
    assert site.post(f"/api/saglik/{user['phone_token']}", content=b"bos").status_code == 422
    for _ in range(auth.PER_HOUR):
        last = site.post(f"/api/saglik/{user['phone_token']}", content=SAMPLE.encode())
    assert last.status_code == 429
    # adresi yenileyince eskisi çalışmaz
    new = site.post("/api/hesap/telefon", headers=H).json()["url"]
    assert user["phone_token"] not in new
    assert site.post(f"/api/saglik/{user['phone_token']}", content=SAMPLE.encode()).status_code == 404


def page_data(client, path="/ayarlar") -> dict:
    html = client.get(path).text
    return json.loads(re.search(r'<script id="wc-data" type="application/json">(.*?)</script>', html, re.S).group(1))


def test_phone_setup_steps(site):
    """Ayarlar > Hesap: adres kestirmenin en üstündeki kutuya yapıştırılır (telefonda dosya, iCloud Drive yok);
    "Kestirmeyi çalıştır" bağlantısında adres yoktur; kestirme bağlantısını yalnız yönetici kaydeder; yazarak
    oluşturma metninde kimsenin adresi yoktur."""
    sign_up(site)
    me = accounts.users()[0]
    phone = page_data(site)["account"]["phone"]
    assert phone["url"].endswith(f"/api/saglik/{me['phone_token']}")
    assert phone["run"] == "shortcuts://run-shortcut?name=WellCrew&input=text&text=dene"
    # tek dokunuşla son 3 ay: girdi "gecmis" (Ahmet, 17 Aralık)
    assert phone["history"] == "shortcuts://run-shortcut?name=WellCrew&input=text&text=gecmis" and phone["days"] == 90
    assert phone["placeholder"] == "ADRESİNİ BURAYA YAPIŞTIR"
    assert phone["link"] == "" and phone["state"] == "none"
    recipe = phone["recipe"]
    assert "URL İçeriğini Al" in recipe and phone["placeholder"] in recipe and me["phone_token"] not in recipe
    assert "adres.txt" not in recipe and "iCloud" not in recipe and "/api/saglik/" in recipe
    assert all(f"kod: {code}" in recipe for code in ("uyku", "hrv", "nabiz", "adim", "kalori", "egzersiz",
                                                     "mesafe", "vo2", "kilo"))
    # yöneticinin paylaştığı iCloud bağlantısı
    link = "https://www.icloud.com/shortcuts/0123456789ABCDEF0123456789abcdef"
    r = site.post("/api/hesap/kestirme", headers=H, json={"link": " " + link + " "})
    assert r.status_code == 200 and r.json()["link"] == link.lower()
    for bad in ("https://kotu.example/shortcuts/0123456789abcdef0123456789abcdef", "javascript:alert(1)",
                "https://www.icloud.com/shortcuts/<b>x</b>"):
        assert site.post("/api/hesap/kestirme", headers=H, json={"link": bad}).status_code == 422
    assert page_data(site)["account"]["phone"]["link"] == link.lower()
    # yeni adres: eskisi çalışmaz (kullanıcı yenisini kestirmeye yapıştırır)
    r = site.post("/api/hesap/telefon", headers=H).json()
    assert me["phone_token"] not in r["url"] and "/api/saglik/" in r["url"]
    # davetli kullanıcı: bağlantıyı görür, değiştiremez; bağlantı varken yazarak oluşturma metni ona gitmez
    accounts.invite("ayse@gmail.com")
    site.post("/api/cikis", headers=H)
    sign_up(site, "ayse@gmail.com", "Ayşe")
    phone = page_data(site)["account"]["phone"]
    assert phone["link"] == link.lower() and phone["recipe"] == ""
    assert site.post("/api/hesap/kestirme", headers=H, json={"link": ""}).status_code == 403
    # yönetici bağlantıyı kaldırırsa herkes metni görür
    accounts.site_set(auth.SHORTCUT_KEY, "")
    assert page_data(site)["account"]["phone"]["recipe"]


def test_google_calendar_permission(site, monkeypatch):
    pushed = []
    from wellcrew.services import calendar
    monkeypatch.setattr(calendar, "push_local_events", lambda days=14: pushed.append(config.user_dir()) or 0)
    nxt = sign_up(site, takvim=True)
    assert nxt == "/auth/google?amac=takvim&yeni=1"
    r = site.get(nxt, follow_redirects=False)
    q = parse_qs(urlparse(r.headers["location"]).query)
    assert google_api.SCOPES[0] in q["scope"][0] and q["access_type"] == ["offline"]
    site.google.update(scope="openid email " + " ".join(google_api.SCOPES), refresh="yenileme-anahtari",
                       nonce=q["nonce"][0])
    r = site.get(f"/auth/google/callback?state={q['state'][0]}&code=kod-123", follow_redirects=False)
    assert r.headers["location"] == "/hedef"
    user = accounts.users()[0]
    token = accounts.folder(user) / google_api.USER_TOKEN
    assert json.loads(token.read_text())["refresh_token"] == "yenileme-anahtari"
    assert "client_secret" not in token.read_text()
    if os.name == "posix":
        assert stat.S_IMODE(token.stat().st_mode) == 0o600
    assert pushed == [accounts.folder(user)]
    with config.as_user(accounts.folder(user)):
        assert db.get_setting("calendar_backend") == "google"
    # bağlantıyı kesmek: dosya silinir, takvim yerel
    monkeypatch.setattr(google_api, "forget_user_token",
                        lambda folder=None, revoke=True: google_api.user_token_file(folder).unlink())
    assert site.post("/api/hesap/takvim-kes", headers=H).json()["calendar"]["on"] is False
    assert not token.exists()


def test_calendar_without_tasks_permission_is_refused(site):
    sign_up(site)
    r = site.get("/auth/google?amac=takvim", follow_redirects=False)
    q = parse_qs(urlparse(r.headers["location"]).query)
    site.google.update(scope="openid email " + google_api.SCOPES[0], refresh="r", nonce=q["nonce"][0])
    r = site.get(f"/auth/google/callback?state={q['state'][0]}&code=kod-123", follow_redirects=False)
    assert r.headers["location"] == "/ayarlar?takvim=izin#hesap"
    assert not google_api.user_connected(accounts.folder(accounts.users()[0]))


def test_delete_account(site):
    sign_up(site)
    user = accounts.users()[0]
    assert site.post("/api/hesap/sil", headers=H, json={"onay": "evet"}).status_code == 400
    r = site.post("/api/hesap/sil", headers=H, json={"onay": "SİL"})
    assert r.status_code == 200 and r.json()["next"] == "/giris?durum=silindi"
    assert accounts.users() == [] and not accounts.folder(user).exists()
    assert site.get("/", follow_redirects=False).headers["location"] == "/giris"


def test_admin_invites(site):
    sign_up(site)
    r = site.post("/api/hesap/davet", headers=H, json={"email": "Can@Gmail.com"})
    assert r.status_code == 200 and r.json()["invites"] == [{"email": "can@gmail.com", "joined": False}]
    assert site.post("/api/hesap/davet", headers=H, json={"email": "yanlis"}).status_code == 400
    assert site.post("/api/hesap/davet-sil", headers=H, json={"email": "can@gmail.com"}).json()["invites"] == []


def test_sample_file_fills_the_site_and_can_be_closed(site, monkeypatch):
    """Örnek veri dosyası: geçmiş günleri gerçek ajanlar yaşatır. Koç, cumartesiye taşıdığı antrenman iki kez geri
    alınınca kural öğrenir ve sunum günü (25 Aralık cuma) antrenmanı pazara taşır. Kendi veriye dokunulmaz."""
    sign_up(site)
    with config.as_user(accounts.folder(1)):
        db.add_water("2026-12-15", 250)
    monkeypatch.setenv("WELLCREW_TODAY", "2026-12-25")
    data = runpy.run_path(str(config.ROOT / "scripts" / "make_sample.py"))["sample"]
    data["days"] = {d: v for d, v in data["days"].items() if d >= "2026-11-22"}            # test kısa sürsün
    r = site.post("/api/hesap/saglik-dosyasi", headers=H, content=json.dumps(data))
    assert r.status_code == 202, r.text
    for _ in range(100):
        if site.get("/api/hesap/saglik-dosyasi").json()["state"] == "ornek":
            break
        time.sleep(0.2)

    home = page_data(site, "/")
    assert home["demo"] and home["ready"]["score"] < 40
    assert "Pazar" in home["coach"]["text"] and "Cumartesi istemediğini hatırladım." in home["coach"]["text"]
    settings = page_data(site)
    assert [r["label"] for r in settings["rules"]] == ["Cumartesi antrenman yok", "Çarşamba akşamları halı saha maçı var"]
    assert [u["why"] for u in settings["undone"]] == ["Gün uymuyor", "Gün uymuyor"]

    monkeypatch.setenv("WELLCREW_TODAY", "2026-12-28")                 # aradaki günler sonraki sabah kendiliğinden gelir
    with config.as_user(accounts.folder(1)):
        sample.new_day(date(2026, 12, 28))
        assert db.metrics_between("2026-12-28", "2026-12-28")[0]["sleep_hours"]
        assert any(w["name"] == "deadlift" for w in db.workouts_between("2026-12-27", "2026-12-27"))

    assert site.post("/api/hesap/ornek-kapat", headers=H).json() == {"next": "/"}
    with config.as_user(accounts.folder(1)):
        assert not db.demo_mode() and db.water_by_day("2026-12-01", "2026-12-31") == {"2026-12-15": 250}


def test_scheduler_runs_for_each_user(site, monkeypatch):
    sign_up(site)
    accounts.invite("ayse@gmail.com")
    site.post("/api/cikis", headers=H)
    sign_up(site, "ayse@gmail.com", "Ayşe")
    seen = []
    monkeypatch.setattr(scheduler, "tick", lambda: seen.append(config.user_dir()) or [])
    scheduler.tick_all()
    assert seen == [accounts.folder(u) for u in accounts.users()]


def test_single_user_mode_unchanged():
    """Giriş kapalıyken (OptiPlex'te şimdiki hâli) giriş sayfaları yok, ana sayfa doğrudan açılır."""
    from wellcrew.web.server import app
    with TestClient(app) as c:
        assert c.get("/", follow_redirects=False).status_code == 200
        assert c.get("/giris", follow_redirects=False).status_code == 404
        assert c.get("/auth/google", follow_redirects=False).status_code == 404
        assert c.post("/api/saglik/x", content=b"x").status_code == 404
        assert 'class="me"' not in c.get("/").text


def test_mcp_tools_run_in_the_callers_folder(tmp_path, monkeypatch):
    """Ajanların araçları ayrı süreçlerde (MCP sunucuları) çalışır. Her çağrı, çağıranın kullanıcısıyla gider;
    kullanıcısız çağrı reddedilir ve bu alan ajanların gördüğü araç tanımında yoktur."""
    import asyncio

    from wellcrew.toolbox import MCPToolbox, ToolError
    a, b = tmp_path / "users" / "1", tmp_path / "users" / "2"
    for f in (a, b):
        with config.as_user(f):
            db.init_db()
    monkeypatch.setattr(config, "REQUIRE_USER", True)
    os.remove(config.DB_PATH)                    # ortak veritabanı yok: sunucular onu açmamalı
    tb = MCPToolbox()
    try:
        with config.as_user(a):
            tb.call("health", "log_workout", date="2026-03-10", name="squat", weight_kg=80, sets=5, reps=5)
            got = tb.call("health", "get_workouts", start="2026-03-10", end="2026-03-10")["items"]
            assert [w["name"] for w in got] == ["squat"]
        with config.as_user(b):
            assert tb.call("health", "get_workouts", start="2026-03-10", end="2026-03-10")["items"] == []
        with pytest.raises(ToolError):
            tb.call("health", "get_workouts", start="2026-03-10", end="2026-03-10")
        tools = asyncio.run_coroutine_threadsafe(tb.sessions["health"].list_tools(), tb.loop).result(10).tools
        props = next(t for t in tools if t.name == "log_workout").inputSchema["properties"]
        assert "wc_ctx" not in props and "name" in props
        assert not config.DB_PATH.exists()
    finally:
        tb.close()


# --- geçmiş veriler: Sağlık uygulamasından dışa aktarılan dosya ----------------------------------------

def health_zip(name="dışa aktarılan") -> bytes:
    """Türkçe iPhone'un dışa aktardığı gibi bir zip: dün ve bugün adım, bugün bir koşu, ayrıca klinik belge."""
    import io
    import unicodedata
    import zipfile
    from datetime import date, timedelta
    today, yesterday = date.today().isoformat(), (date.today() - timedelta(days=1)).isoformat()
    rec = ('<Record type="HKQuantityTypeIdentifierStepCount" sourceName="iPhone" unit="count" '
           'startDate="{d} 10:00:00 +0300" endDate="{d} 10:30:00 +0300" value="{v}"/>')
    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n<HealthData locale="tr_TR">\n'
           + rec.format(d=yesterday, v=4100) + "\n" + rec.format(d=today, v=5200) + "\n"
           f'<Workout workoutActivityType="HKWorkoutActivityTypeRunning" duration="30" durationUnit="min" '
           f'totalDistance="5" totalDistanceUnit="km" startDate="{today} 18:00:00 +0300" '
           f'endDate="{today} 18:30:00 +0300"/>\n</HealthData>\n')
    buf = io.BytesIO()
    name = unicodedata.normalize("NFD", name)
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(f"apple_health_export/{name}.xml", xml)
        z.writestr("apple_health_export/export_cda.xml", "<ClinicalDocument/>")
    return buf.getvalue()


def wait_history(client) -> dict:
    for _ in range(300):
        r = client.get("/api/hesap/saglik-dosyasi")
        assert r.status_code == 200, r.text
        if r.json()["state"] not in ("yukleniyor", "sirada", "okuyor"):
            return r.json()
        time.sleep(0.05)
    raise AssertionError("dosya okunup bitmedi")


def test_health_file_upload(site):
    from datetime import date
    sign_up(site)
    accounts.invite("ayse@gmail.com")
    admin = accounts.find_user(ADMIN)
    assert page_data(site)["account"]["history"] == {"state": "yok"}
    # yeni hesap: ana sayfa önce veri eklemeyi söyler (Ayarlar > Hesap'a giden düğme)
    ana = site.get("/api/ana").json()
    assert ana["coach"]["state"] == "data" and "Ayarlar > Hesap" in ana["coach"]["text"]
    raw = {**H, "Content-Type": "application/octet-stream"}
    # başlıksız istek (başka bir siteden) reddedilir
    assert site.post("/api/hesap/saglik-dosyasi", content=health_zip()).status_code == 403
    r = site.post("/api/hesap/saglik-dosyasi", headers=raw, content=health_zip())
    assert r.status_code == 202, r.text
    done = wait_history(site)
    assert done["state"] == "bitti" and done["days"] == 2 and done["workouts"] == 1
    assert done["last"] == date.today().isoformat()
    with config.as_user(accounts.folder(admin)):
        today = date.today().isoformat()
        assert db.metrics_between(today, today)[0]["steps"] == 5200
        assert [w["name"] for w in db.workouts_between(today, today)] == ["koşu"]
    assert not list(accounts.folder(admin).glob("saglik-yukleme-*"))      # dosya okununca silindi
    assert page_data(site)["account"]["history"]["state"] == "bitti"
    ana = site.get("/api/ana").json()
    assert ana["coach"]["state"] != "data" and [t["key"] for t in ana["right"]] == ["steps", "active_kcal",
                                                                                     "exercise_min"]
    assert [t.get("waiting", False) for t in ana["right"]] == [False, True, True]     # gelmeyenler yer tutar
    # aynı dosya yeniden yüklenirse antrenman çift olmaz
    assert site.post("/api/hesap/saglik-dosyasi", headers=raw, content=health_zip()).status_code == 202
    assert wait_history(site)["workouts"] == 1
    with config.as_user(accounts.folder(admin)):
        assert len(db.workouts_between(today, today)) == 1
    # yanlış dosyalar beklemeden anlaşılır bir cevap alır ve sunucuda kalmaz
    r = site.post("/api/hesap/saglik-dosyasi", headers=raw, content=b"%PDF-1.7 bir belge")
    assert r.status_code == 422 and "Apple Sağlık dosyası değil" in r.json()["detail"]
    r = site.post("/api/hesap/saglik-dosyasi", headers=raw, content=b"PK\x03\x04 yarim zip")
    assert r.status_code == 422 and "bozuk" in r.json()["detail"]
    assert site.post("/api/hesap/saglik-dosyasi", headers=raw, content=b"").status_code == 400
    assert not list(accounts.folder(admin).glob("saglik-yukleme-*"))
    # Ayşe'nin hesabı boş kalır
    site.post("/api/cikis", headers=H)
    sign_up(site, "ayse@gmail.com", "Ayşe")
    assert site.get("/api/hesap/saglik-dosyasi").json() == {"state": "yok"}
    with config.as_user(accounts.folder(accounts.find_user("ayse@gmail.com"))):
        assert db.metrics_between("2000-01-01", "2100-01-01") == []
    # oturum yoksa yüklenmez
    site.post("/api/cikis", headers=H)
    assert site.post("/api/hesap/saglik-dosyasi", headers=raw, content=health_zip()).status_code == 401
