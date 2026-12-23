"""Giriş, kayıt ve hesap işleri (yalnız giriş açıkken: WELLCREW_AUTH=google).

Giriş Google ile yapılır; WellCrew parola tutmaz. Akış:
1. /giris sayfasındaki "Google ile giriş yap" düğmesi /auth/google'a, oradan Google'ın giriş sayfasına gider.
2. Google /auth/google/callback adresine tek kullanımlık bir kodla döner. Sunucu bu kodu Google'dan kimlik bilgisine
   (ad, e-posta) çevirir. Kod başkasının eline geçse bile işe yaramaz: kodu yalnız girişi başlatan sunucu, o girişe
   özel gizli bir anahtarla (PKCE) kullanabilir; dönüş de girişi başlatan tarayıcıya bağlıdır (state çerezi).
3. Hesabı olan girer. Davetli ama hesabı olmayan /kayit sayfasında aydınlatma metnini okur ve sağlık verisi için
   açık rıza verir; hesap ancak o zaman açılır. Davetli olmayan giremez.
4. Google Takvim'e yazmak isteyen Google'a bir kez daha gider (yalnız takvim ve yapılacaklar izni). İzin anahtarı
   o kullanıcının klasöründe durur.

Oturum: tarayıcıya HttpOnly bir çerez (wc_session) verilir; sayfadaki JavaScript onu okuyamaz. Veritabanında
anahtarın kendisi değil, özeti durur. UserMiddleware her isteği, isteği yapan kullanıcının klasörüne yönlendirir.
"""
import base64
import hashlib
import html
import json
import re
import secrets
import threading
import time
import traceback
from collections import defaultdict, deque
from urllib.parse import quote, urlencode

import requests
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse
from pydantic import BaseModel, Field

from .. import accounts, clock, config, db
from ..integrations import google_api, shortcuts_sync
from ..metrics import (SHORTCUT_HISTORY_DAYS, SHORTCUT_HISTORY_INPUT, SHORTCUT_NAME, SHORTCUT_PLACEHOLDER,
                       shortcut_description)
from .render import page

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
ISSUERS = {"https://accounts.google.com", "accounts.google.com"}
LOGIN_SCOPES = "openid email profile"
SESSION_COOKIE = "wc_session"
STATE_COOKIE = "wc_giris"
SIGNUP_COOKIE = "wc_kayit"
# Oturum açmadan açılabilen adresler. /api/saglik/ telefonun veri gönderdiği adres: çerez yerine adresteki
# kişiye özel anahtarla çalışır.
PUBLIC_EXACT = {"/giris", "/kayit", "/yasal", "/healthz", "/favicon.ico", "/api/kayit", "/api/cikis"}
PUBLIC_PREFIX = ("/auth/", "/static/", "/api/saglik/")

ERRORS = {
    "davet": "Bu Gmail adresi davetli değil. Seni eklemesi için proje ekibine yaz.",
    "iptal": "Giriş yarıda kaldı. İstersen yeniden dene.",
    "sure": "Giriş süresi doldu. Yeniden dene.",
    "google": "Google'a şu an ulaşılamadı. Biraz sonra yeniden dene.",
    "ayar": "Giriş henüz ayarlanmadı.",
    "dolu": "Deneme sürümü dolu.",
    "silindi": "Hesabın ve bütün verin silindi.",
    "cikis": "Çıkış yaptın.",
}



def _auth_on():
    """Bu adresler yalnız giriş açıkken var; tek kullanıcılı çalışmada (şimdiki OptiPlex) 404."""
    if not config.AUTH:
        raise HTTPException(404, "Bulunamadı.")


router = APIRouter(dependencies=[Depends(_auth_on)])


# --- yardımcılar ---------------------------------------------------------------------------------------

def oauth_ready() -> bool:
    return bool(config.GOOGLE_CLIENT_ID and config.GOOGLE_CLIENT_SECRET)


def _secure() -> bool:
    return config.PUBLIC_URL.startswith("https://")


def base_url(request: Request) -> str:
    """Sitenin dışarıdan görünen adresi. İnternete açıkken (tünel arkasında) .env'deki WELLCREW_PUBLIC_URL; yoksa
    tarayıcının kullandığı adres (ör. http://localhost:8600, deneme için)."""
    return config.PUBLIC_URL or f"{request.url.scheme}://{request.url.netloc}"


def _cookie(resp, name: str, value: str, max_age: int, path: str = "/"):
    resp.set_cookie(name, value, max_age=max_age, path=path, httponly=True, samesite="lax", secure=_secure())


def _go(url: str):
    return RedirectResponse(url, status_code=303)


def current_user(request: Request) -> dict | None:
    """Middleware'in bulduğu kullanıcı; açık adreslerde (ör. /auth/...) çerezden okunur."""
    user = request.scope.get("state", {}).get("user")
    if user is None:
        user = accounts.session_user(request.cookies.get(SESSION_COOKIE))
    return user


def is_public(path: str) -> bool:
    return path in PUBLIC_EXACT or path.startswith(PUBLIC_PREFIX)


def me_html(user: dict | None) -> str:
    """Sayfaların üst menüsündeki hesap düğmesi (adının baş harfi)."""
    if not user:
        return ""
    name = (user.get("name") or user["email"]).strip()
    letter = html.escape(name[:1].upper() or "?")
    return (f'<a class="me" href="/ayarlar#hesap" title="Hesap: {html.escape(user["email"])}" '
            f'aria-label="Hesap">{letter}</a>')


# --- her isteği kullanıcısına yönlendiren ara katman ---------------------------------------------------

class UserMiddleware:
    """Giriş açıkken: oturum çerezinden kullanıcıyı bulur ve isteği onun klasöründe çalıştırır (config.as_user).
    Oturumu olmayan sayfa isteği /giris'e, /api isteği 401'e gider. Aydınlatma metnini (yeni sürümünü) onaylamamış
    kullanıcı önce /kayit'a gider."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not config.AUTH or is_public(scope["path"]):
            await self.app(scope, receive, send)
            return
        token = None
        for key, value in scope.get("headers", []):
            if key == b"cookie":
                for part in value.decode("latin-1").split(";"):
                    name, _, val = part.strip().partition("=")
                    if name == SESSION_COOKIE:
                        token = val
        user = await run_in_threadpool(accounts.session_user, token)
        api = scope["path"].startswith("/api/")
        if user is None:
            resp = (JSONResponse({"detail": "Oturumun kapandı. Yeniden giriş yap."}, status_code=401) if api
                    else _go("/giris"))
            await resp(scope, receive, send)
            return
        if accounts.needs_consent(user):
            resp = (JSONResponse({"detail": "Önce aydınlatma metnini onayla."}, status_code=403) if api
                    else _go("/kayit"))
            await resp(scope, receive, send)
            return
        scope.setdefault("state", {})["user"] = user
        with config.as_user(accounts.folder(user)):
            await self.app(scope, receive, send)


# --- giriş sayfası --------------------------------------------------------------------------------------

@router.get("/giris")
def giris(request: Request, hata: str = "", durum: str = ""):
    if current_user(request):
        return _go("/")
    key = hata or durum
    note = ERRORS.get(key, "")
    if not oauth_ready():
        note, key = ERRORS["ayar"], "ayar"
    return page("giris", {"note": note, "bad": bool(hata) or key == "ayar", "ready": oauth_ready()})


@router.get("/auth/google")
def auth_start(request: Request, amac: str = "giris", yeni: int = 0):
    """Google'ın izin sayfasına yönlendirir. amac=giris: kim olduğunu öğrenmek (ad, e-posta);
    amac=takvim: girişli kullanıcının Google Takvim'ine ve yapılacaklar listesine yazma izni."""
    if not oauth_ready():
        return _go("/giris")
    user = None
    if amac == "takvim":
        user = current_user(request)
        if user is None:
            return _go("/giris")
    else:
        amac = "giris"
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    nonce = secrets.token_urlsafe(16)
    redirect = base_url(request) + "/auth/google/callback"
    state = accounts.put_pending("oauth", json.dumps({"v": verifier, "n": nonce, "amac": amac, "ru": redirect,
                                                      "uid": user["id"] if user else None, "yeni": int(yeni)}),
                                 minutes=10)
    params = {"client_id": config.GOOGLE_CLIENT_ID, "redirect_uri": redirect, "response_type": "code",
              "state": state, "nonce": nonce, "code_challenge": challenge, "code_challenge_method": "S256"}
    if amac == "takvim":
        params.update(scope=" ".join(["openid", "email", *google_api.SCOPES]), access_type="offline",
                      prompt="consent", include_granted_scopes="true", login_hint=user["email"])
    else:
        params.update(scope=LOGIN_SCOPES, prompt="select_account")
    resp = _go(AUTH_URL + "?" + urlencode(params))
    _cookie(resp, STATE_COOKIE, state, 600, path="/auth")
    return resp


def _claims(id_token: str, nonce: str) -> dict:
    """Google'ın kimlik bilgisindeki alanlar. Bilgi doğrudan Google'ın token adresinden (TLS ile) geldiği için imza
    ayrıca denetlenmez (OpenID Connect Core 3.1.3.7); alıcı, süre, tek kullanımlık sayı ve e-posta denetlenir."""
    try:
        payload = id_token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (IndexError, ValueError) as e:
        raise ValueError("Kimlik bilgisi okunamadı.") from e
    if claims.get("iss") not in ISSUERS or claims.get("aud") != config.GOOGLE_CLIENT_ID:
        raise ValueError("Kimlik bilgisi bu site için değil.")
    if float(claims.get("exp", 0)) < time.time() - 60 or claims.get("nonce") != nonce:
        raise ValueError("Kimlik bilgisinin süresi dolmuş.")
    if not claims.get("email") or claims.get("email_verified") not in (True, "true"):
        raise ValueError("Google hesabının e-postası doğrulanmamış.")
    return claims


def exchange_code(code: str, verifier: str, redirect: str) -> dict:
    """Google'dan dönen tek kullanımlık kodu izin anahtarlarına çevirir (testlerde yerine sahtesi konur)."""
    r = requests.post(google_api.TOKEN_URL, timeout=15, data={
        "code": code, "client_id": config.GOOGLE_CLIENT_ID, "client_secret": config.GOOGLE_CLIENT_SECRET,
        "redirect_uri": redirect, "grant_type": "authorization_code", "code_verifier": verifier})
    if r.status_code != 200:
        raise ValueError(f"Google kodu kabul etmedi ({r.status_code}).")
    return r.json()


@router.get("/auth/google/callback")
def auth_back(request: Request, state: str = "", code: str = "", error: str = ""):
    cookie = request.cookies.get(STATE_COOKIE, "")
    raw = None
    if state and cookie and secrets.compare_digest(state, cookie):
        raw = accounts.take_pending("oauth", state, minutes=10)
    if raw is None:
        return _done(_go("/giris?hata=sure"))
    data = json.loads(raw)
    takvim = data["amac"] == "takvim"
    back = "/hedef" if data.get("yeni") else "/ayarlar?takvim={}#hesap"
    if error or not code:
        return _done(_go(back.format("iptal") if takvim else "/giris?hata=iptal"))
    try:
        tokens = exchange_code(code, data["v"], data["ru"])
        claims = _claims(tokens.get("id_token", ""), data["n"])
    except (requests.RequestException, ValueError):
        traceback.print_exc()
        return _done(_go(back.format("hata") if takvim else "/giris?hata=google"))
    if takvim:
        return _done(_takvim_back(request, data, tokens, back))
    return _done(_login(claims))


def _done(resp):
    resp.delete_cookie(STATE_COOKIE, path="/auth")
    return resp


def _login(claims: dict):
    email, sub, name = claims["email"].strip().lower(), claims.get("sub", ""), claims.get("name", "")
    user = accounts.find_user(email, sub)
    if user is not None:
        accounts.update_login(user["id"], name, sub)
        resp = _go("/kayit" if accounts.needs_consent(user) else "/")
        _cookie(resp, SESSION_COOKIE, accounts.new_session(user["id"]), config.SESSION_DAYS * 86400)
        return resp
    if not accounts.is_invited(email):
        return _go("/giris?hata=davet")
    if len(accounts.users()) >= config.MAX_USERS:
        return _go("/giris?hata=dolu")
    pend = accounts.put_pending("signup", json.dumps({"email": email, "sub": sub, "name": name}), minutes=30)
    resp = _go("/kayit")
    _cookie(resp, SIGNUP_COOKIE, pend, 1800)
    return resp


def _takvim_back(request: Request, data: dict, tokens: dict, back: str):
    user = current_user(request)
    if user is None or user["id"] != data.get("uid"):
        return _go("/giris")
    granted = set((tokens.get("scope") or "").split())
    if not set(google_api.SCOPES) <= granted:
        return _go(back.format("izin"))
    folder = accounts.folder(user, own=True)
    with config.as_user(folder):
        google_api.save_web_tokens(folder, tokens)
        db.set_setting("calendar_backend", "google")
        db.set_setting("google_reconnect", False)
        try:
            from ..services import calendar
            calendar.push_local_events()
        except Exception:  # noqa: BLE001 - plan yine WellCrew'da durur; sonraki değişiklikler Google'a yazılır
            traceback.print_exc()
    return _go(back.format("ok"))


# --- kayıt (aydınlatma ve açık rıza) --------------------------------------------------------------------

def _signup_info(request: Request) -> dict | None:
    raw = accounts.take_pending("signup", request.cookies.get(SIGNUP_COOKIE), minutes=30, keep=True)
    return json.loads(raw) if raw else None


@router.get("/kayit")
def kayit(request: Request):
    user = current_user(request)
    if user is not None:
        if not accounts.needs_consent(user):
            return _go("/")
        return page("kayit", {"name": user.get("name") or "", "email": user["email"], "update": True,
                              "calendar": oauth_ready()})
    info = _signup_info(request)
    if info is None:
        return _go("/giris?hata=sure")
    return page("kayit", {"name": info.get("name") or "", "email": info["email"], "update": False,
                          "calendar": oauth_ready()})


class ConsentIn(BaseModel):
    aydinlatma: bool = False
    saglik: bool = False
    sartlar: bool = False
    takvim: bool = False


def _remember_consent(user: dict, body: ConsentIn):
    with config.as_user(accounts.folder(user)):
        db.set_setting("consent", {"version": accounts.CONSENT_VERSION, "at": db.now(), "aydinlatma": True,
                                   "saglik": True, "sartlar": True, "takvim": bool(body.takvim)})


@router.post("/api/kayit")
def api_kayit(request: Request, body: ConsentIn):
    if not (body.aydinlatma and body.saglik and body.sartlar):
        raise HTTPException(400, "Devam etmek için ilk üç kutuyu işaretle.")
    user = current_user(request)
    if user is not None:                       # metin güncellendi: yeniden onay
        accounts.give_consent(user["id"])
        _remember_consent(user, body)
        return {"next": "/"}
    info = _signup_info(request)
    if info is None:
        return JSONResponse({"detail": "Kayıt süresi doldu. Yeniden giriş yap.", "next": "/giris?hata=sure"},
                            status_code=401)
    try:
        user = accounts.create_user(info["email"], info["sub"], info.get("name", ""))
    except accounts.AccountError as e:
        raise HTTPException(400, str(e)) from e
    accounts.take_pending("signup", request.cookies.get(SIGNUP_COOKIE), minutes=30)
    accounts.give_consent(user["id"])
    _remember_consent(user, body)
    nxt = "/auth/google?amac=takvim&yeni=1" if body.takvim and oauth_ready() else "/hedef"
    resp = JSONResponse({"next": nxt})
    _cookie(resp, SESSION_COOKIE, accounts.new_session(user["id"]), config.SESSION_DAYS * 86400)
    resp.delete_cookie(SIGNUP_COOKIE, path="/")
    return resp


@router.post("/api/cikis")
def api_cikis(request: Request):
    accounts.end_session(request.cookies.get(SESSION_COOKIE))
    resp = JSONResponse({"next": "/giris?durum=cikis"})
    resp.delete_cookie(SESSION_COOKIE, path="/")
    resp.delete_cookie(SIGNUP_COOKIE, path="/")
    return resp


# --- Ayarlar > Hesap ------------------------------------------------------------------------------------

def phone_url(request: Request, user: dict) -> str:
    return f"{base_url(request)}/api/saglik/{user['phone_token']}"


RUN_INPUT = "dene"


def run_url(history: bool = False) -> str:
    """iPhone'da dokunulunca WellCrew kestirmesini bir kez çalıştıran bağlantı (Apple'ın shortcuts://run-shortcut
    adresi). Kestirme Sağlık izinlerini sorar, veriyi gönderir ve girdi geldiği için sunucunun cevabını gösterir.
    history=True: girdi "gecmis" olur ve kestirme son 3 günün yerine son 90 günü gönderir (tek dokunuşla geçmiş).
    Adres bağlantıda yoktur: kullanıcı onu kestirmenin en üstündeki kutuya bir kez yapıştırır."""
    text = SHORTCUT_HISTORY_INPUT if history else RUN_INPUT
    return f"shortcuts://run-shortcut?name={quote(SHORTCUT_NAME)}&input=text&text={text}"


SHORTCUT_KEY = "kestirme_link"
ICLOUD_RE = re.compile(r"^(?:https?://)?(?:www\.)?icloud\.com/shortcuts/([0-9a-z]{20,64})/?(?:[?#]\S*)?$", re.I)


def shortcut_link() -> str:
    """Yöneticinin kendi iPhone'unda kurup iCloud'da paylaştığı kestirmenin bağlantısı (yoksa boş)."""
    return accounts.site_get(SHORTCUT_KEY)


def clean_shortcut_link(text: str) -> str:
    text = (text or "").strip()
    if not text:
        return ""
    m = ICLOUD_RE.match(text)
    if not m:
        raise HTTPException(422, "Bu bir iCloud kestirme bağlantısı değil. Kestirmeler'de kestirmeyi paylaşıp "
                                 "iCloud bağlantısını kopyala.")
    return f"https://www.icloud.com/shortcuts/{m.group(1).lower()}"


def phone_setup(request: Request, user: dict) -> dict:
    link = shortcut_link()
    return {"url": phone_url(request, user), "run": run_url(), "history": run_url(True),
            "days": SHORTCUT_HISTORY_DAYS, "link": link, "name": SHORTCUT_NAME,
            "placeholder": SHORTCUT_PLACEHOLDER,
            # kestirmeyi yazarak oluşturma metni: bağlantı yoksa herkese, varsa yalnız yöneticiye (yeniden kurmak için)
            "recipe": shortcut_description(web=True) if user["admin"] or not link else ""}


def account_view(request: Request, user: dict) -> dict:
    """Ayarlar sayfasının Hesap bölümü. Bu fonksiyon kullanıcının klasöründe (as_user) çağrılır."""
    from .ayarlar import phone_view
    from .gecmis import view as history_view
    view = {
        "user": user.get("name") or user["email"].split("@")[0], "email": user["email"], "admin": user["admin"],
        "calendar": {"ready": oauth_ready(), "on": google_api.user_connected(),
                     "reconnect": bool(db.get_setting("google_reconnect", False))},
        "phone": {**phone_setup(request, user), **phone_view(clock.today())},
        "history": history_view(),          # Sağlık uygulamasından dışa aktarılan dosya (geçmiş veriler)
        "max": config.MAX_USERS - 1, "invites": None,
    }
    if user["admin"]:
        view["invites"] = invite_list()
    return view


def invite_list() -> list[dict]:
    joined = {u["email"] for u in accounts.users()}
    return [{"email": e, "joined": e in joined} for e in accounts.invites()]


def _me(request: Request) -> dict:
    user = current_user(request)
    if user is None:
        raise HTTPException(401, "Oturumun kapandı. Yeniden giriş yap.")
    return user


@router.post("/api/hesap/telefon")
def api_new_phone(request: Request):
    """Telefonun veri gönderdiği adresi değiştirir: eski adres o an çalışmaz olur (yenisi kestirmeye yapıştırılır)."""
    user = _me(request)
    accounts.new_phone_token(user["id"])
    return {"url": phone_url(request, accounts.get_user(user["id"]))}


class LinkIn(BaseModel):
    link: str = Field("", max_length=300)


@router.post("/api/hesap/kestirme")
def api_shortcut_link(request: Request, body: LinkIn):
    """Yönetici, iCloud'da paylaştığı kestirmenin bağlantısını herkes için kaydeder (boş bırakırsa kaldırır)."""
    _admin(request)
    link = clean_shortcut_link(body.link)
    accounts.site_set(SHORTCUT_KEY, link)
    return {"link": link}


@router.post("/api/hesap/takvim-kes")
def api_calendar_off(request: Request):
    user = _me(request)
    google_api.forget_user_token(accounts.folder(user))
    db.set_setting("calendar_backend", "local")
    db.set_setting("google_reconnect", False)
    return {"calendar": {"ready": oauth_ready(), "on": False, "reconnect": False}}


DELETE_WORDS = {"sil", "sıl", "si\u0307l", "delete"}      # SİL, SIL ve sil: Türkçe ve İngilizce klavyeyle yazılabilir


class DeleteIn(BaseModel):
    onay: str = Field(max_length=20)


@router.post("/api/hesap/sil")
def api_delete(request: Request, body: DeleteIn):
    """Hesabı ve bütün veriyi siler (geri alınamaz). Google izni de geri alınır."""
    if body.onay.strip().lower() not in DELETE_WORDS:
        raise HTTPException(400, "Silmek için kutuya SİL yaz.")
    user = _me(request)
    google_api.forget_user_token(accounts.folder(user, own=True))
    accounts.delete_user(user["id"])
    resp = JSONResponse({"next": "/giris?durum=silindi"})
    resp.delete_cookie(SESSION_COOKIE, path="/")
    return resp


class InviteIn(BaseModel):
    email: str = Field(max_length=254)


def _admin(request: Request) -> dict:
    user = _me(request)
    if not user["admin"]:
        raise HTTPException(403, "Bunu yalnız yönetici yapabilir.")
    return user


@router.post("/api/hesap/davet")
def api_invite(request: Request, body: InviteIn):
    user = _admin(request)
    try:
        accounts.invite(body.email, by=user["email"])
    except accounts.AccountError as e:
        raise HTTPException(400, str(e)) from e
    return {"invites": invite_list()}


class SunumIn(BaseModel):
    on: bool


@router.post("/api/sunum")
def api_sunum(request: Request, body: SunumIn):
    """Sunum görünümü (ajanlar, model adı...) yalnız yöneticinin kendi hesabında açılır."""
    _admin(request)
    db.set_setting("sunum_gorunumu", body.on)
    return {"inside": body.on}


@router.post("/api/hesap/davet-sil")
def api_uninvite(request: Request, body: InviteIn):
    _admin(request)
    if accounts.find_user(body.email):
        raise HTTPException(409, "Bu kişi hesabını açmış; hesabını kendisi Ayarlar'dan silebilir.")
    accounts.uninvite(body.email)
    return {"invites": invite_list()}


# --- telefondan gelen sağlık verisi ---------------------------------------------------------------------

MAX_BODY = 8 * 1024 * 1024        # bayt: son 90 günün verisi (girdi "gecmis") 1-2 MB tutar
PER_HOUR = 12                     # bir telefon adresine saatte en çok bu kadar gönderim
_recent: dict = defaultdict(deque)
_recent_lock = threading.Lock()


def _allow(token: str) -> bool:
    now = time.monotonic()
    with _recent_lock:
        q = _recent[token]
        while q and now - q[0] > 3600:
            q.popleft()
        if len(q) >= PER_HOUR:
            return False
        q.append(now)
        return True


async def _read_text(request: Request) -> str:
    size = request.headers.get("content-length")
    if size and size.isdigit() and int(size) > MAX_BODY:
        raise HTTPException(413, "Gönderilen veri çok büyük.")
    kind = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if kind in ("multipart/form-data", "application/x-www-form-urlencoded"):
        form = await request.form(max_part_size=MAX_BODY)
        for value in form.values():
            if hasattr(value, "read"):
                return (await value.read()).decode("utf-8-sig", errors="replace")
            if isinstance(value, str) and value.strip():
                return value
        return ""
    chunks, total = [], 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > MAX_BODY:
            raise HTTPException(413, "Gönderilen veri çok büyük.")
        chunks.append(chunk)
    raw = b"".join(chunks).decode("utf-8-sig", errors="replace")
    if kind == "application/json":
        try:
            data = json.loads(raw)
        except ValueError:
            return raw
        if isinstance(data, str):
            return data
        if isinstance(data, dict):
            for key in ("text", "veri", "data", "metin"):
                if isinstance(data.get(key), str):
                    return data[key]
            return next((v for v in data.values() if isinstance(v, str)), "")
        return ""
    return raw


def _ingest(user: dict, text: str) -> dict:
    with config.as_user(accounts.folder(user, own=True)):          # örnek veri açıkken de kendi verisine yazılır
        return shortcuts_sync.receive(text)


@router.post("/api/saglik/{token}")
async def api_health_in(token: str, request: Request):
    """Apple Sağlık kestirmesinin her sabah ve akşam son 3 günün verisini gönderdiği kişiye özel adres.
    Cevap kısa bir Türkçe cümle: kestirme isterse bildirim olarak gösterir."""
    user = await run_in_threadpool(accounts.user_by_phone_token, token)
    if user is None or accounts.needs_consent(user):
        return PlainTextResponse("WellCrew: bu adres geçersiz. Ayarlar > Hesap'taki adresi kullan.", status_code=404)
    if not _allow(token):
        return PlainTextResponse("WellCrew: çok sık gönderildi. Biraz sonra yeniden dene.", status_code=429)
    text = await _read_text(request)
    try:
        r = await run_in_threadpool(_ingest, user, text)
    except ValueError as e:
        return PlainTextResponse(f"WellCrew: {e}", status_code=413)
    if r["status"] == "demo":
        return PlainTextResponse("WellCrew: örnek veri açıkken telefon verisi alınmıyor.")
    if not r["rows"]:
        return PlainTextResponse("WellCrew: veri boş geldi. Kestirmenin Sağlık izinlerini kontrol et.",
                                 status_code=422)
    return PlainTextResponse(f"WellCrew: {len(r['days'])} günün verisi alındı.")
