"""WellCrew'un yeni web sunucusu (FastAPI): "Canlı" arayüzün sayfalarını ve /api/... adreslerini verir.

Streamlit arayüzü (app.py) yedek olarak kalır; ikisi aynı veritabanını ve aynı ajanları kullanır.
Çalıştırmak: python -m wellcrew.web   (varsayılan adres http://127.0.0.1:8600, yalnız bu bilgisayardan açılır)

İki çalışma şekli:
- Giriş kapalı (varsayılan): tek kullanıcı, Streamlit ile aynı veritabanı (data/wellcrew.db).
- Giriş açık (.env'de WELLCREW_AUTH=google): Gmail ile giriş ve kayıt, her kullanıcının verisi kendi klasöründe
  (data/users/<numara>/). Ayrıntılar: auth.py ve README, "Hesaplar ve giriş".

Güvenlik notları:
- Sunucu varsayılan olarak yalnız 127.0.0.1'i dinler. İnternete yalnız giriş açıkken ve bir tünel (https)
  arkasından açılır.
- Veri değiştiren her istek (POST) "X-WellCrew: 1" başlığı ister. Başka bir site tarayıcıya bu başlıkla
  istek attıramaz (tarayıcı önce izin sorar, bu sunucu izin vermez); böylece başka siteden gizli istek gelmez.
- Sayfalar sıkı bir içerik güvenlik politikasıyla (CSP) gönderilir: yalnız bu sunucudan dosya yüklenir.
"""
import html
import threading
import time
import traceback
from contextlib import asynccontextmanager

from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .. import accounts, clock, config, db, scheduler
from ..agents import goal_advice, head_coach, recovery
from ..llm import FakeLLM, get_llm
from ..services import actions, learning
from ..toolbox import get_toolbox
from ..ui import dashboard as dash
from . import antrenman, auth, gecmis, hedef
from . import ayarlar as ayarlar_view
from . import takvim as takvim_view
from . import views
from .render import STATIC, page as render_page

CSP = ("default-src 'self'; script-src 'self' 'unsafe-eval'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data:; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
       "form-action 'self'")
# Alpine.js sayfadaki x-text gibi ifadeleri çalıştırmak için 'unsafe-eval' ister; sayfaya dışarıdan betik
# girmediği (yalnız 'self') için risk düşük. Satır içi <script> çalışmaz; sayfanın verisi JSON olarak gömülür.


def start_accounts():
    """Giriş açıkken: kullanıcısı belli olmayan veritabanı erişimi hata olur (bir kullanıcının verisi başkasına ya da
    ortak veritabanına karışmasın), hesap veritabanı ve her kullanıcının veritabanı hazırlanır."""
    config.REQUIRE_USER = True
    accounts.init()
    for user in accounts.users():
        with config.as_user(accounts.folder(user)):
            db.init_db()


def _schedule(stop: threading.Event):
    """Giriş açıkken zamanlayıcı web sunucusunda çalışır: her dakika her kullanıcının sabah kontrolü ve pazar
    planı zamanı geldi mi diye bakar (scheduler.tick_all)."""
    while not stop.wait(60):
        try:
            scheduler.tick_all()
        except Exception:  # noqa: BLE001
            traceback.print_exc()


@asynccontextmanager
async def lifespan(_app):
    stop = threading.Event()
    if config.AUTH:
        start_accounts()
        threading.Thread(target=_schedule, args=(stop,), name="zamanlayici", daemon=True).start()
    else:
        db.init_db()        # yeni tablolar (ör. su) eski veritabanına da eklenir
    if not config.FAKE_LLM:
        threading.Thread(target=_watch_model, args=(stop,), name="model-durumu", daemon=True).start()
    yield
    stop.set()


app = FastAPI(title="WellCrew", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    """Tarayıcıların kendiliğinden istediği sekme simgesi (sayfalar ayrıca favicon.svg'yi gösterir)."""
    return FileResponse(STATIC / "img" / "favicon.ico", media_type="image/x-icon",
                        headers={"Cache-Control": "public, max-age=86400"})
app.include_router(auth.router)
app.include_router(gecmis.router)       # Sağlık dosyası yükleme (giriş açık ya da kapalı)
app.add_middleware(auth.UserMiddleware)     # içte: isteği kullanıcısının klasöründe çalıştırır (giriş açıkken)
STATUS_EVERY = 60           # saniye: modelin durumu arka planda bu aralıkla sorulur
_status: dict = {}          # {"ok": model hazır mı, "t": en son ne zaman soruldu}
_status_ready = threading.Event()


@app.middleware("http")
async def _headers(request: Request, call_next):
    # Telefonun veri gönderdiği adres bu başlığı istemez: çerez kullanmaz, adresteki kişiye özel anahtarla çalışır.
    if (request.method == "POST" and request.headers.get("x-wellcrew") != "1"
            and not request.url.path.startswith("/api/saglik/")):
        return JSONResponse({"detail": "İstek reddedildi."}, status_code=403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["X-Frame-Options"] = "DENY"
    if config.PUBLIC_URL.startswith("https://"):
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    if response.headers.get("content-type", "").startswith("text/html"):
        response.headers["Content-Security-Policy"] = CSP
        response.headers["Cache-Control"] = "no-store"
    return response


# --- ortak: araç kutusu ve dil modeli ------------------------------------------------------------------

def toolbox():
    return get_toolbox()


def _check_model():
    # Giriş açıkken bu kontrol hiçbir kullanıcıya ait değil: Ayarlar'daki model adı yerine varsayılan model sorulur
    # (EVREN'de model adı zaten .env'den gelir).
    status = get_llm(None if config.REQUIRE_USER else db.get_setting("model") or None).status()
    _status.update(ok=bool((status.get("ollama") or status.get("api")) and status.get("model")), t=time.time())
    _status_ready.set()


def _watch_model(stop: threading.Event):
    """Modelin (EVREN ya da Ollama) hazır olup olmadığını arka planda dakikada bir sorar. Sayfa istekleri bu
    kontrolü beklemez: OptiPlex'te birkaç dakika boş kaldıktan sonraki ilk kontrol 20 saniye sürüyordu (15 Aralık)
    ve o sırada sayfa da bekliyordu. Düzenli sorulduğu için modelle bağlantı da hazır kalır."""
    while not stop.is_set():
        try:
            _check_model()
        except Exception:  # noqa: BLE001 - ağ hatası: model yok sayılır, bir dakika sonra yine sorulur
            _status.update(ok=False, t=time.time())
            _status_ready.set()
        stop.wait(STATUS_EVERY)


def llm():
    """Model hazırsa gerçek modeli (EVREN ya da Ollama), değilse kural tabanlı yedeği verir. Durumu arka plandaki
    kontrol bilir (_watch_model); sunucu yeni açıldıysa ilk kontrol en fazla 3 saniye beklenir."""
    if config.FAKE_LLM or db.get_setting("force_fake_llm", False):
        return FakeLLM()
    if not _status_ready.is_set():
        _status_ready.wait(timeout=3)
    if _status.get("ok", True):         # henüz bilinmiyorsa gerçek model denenir; hata olursa sohbet bunu söyler
        return get_llm(db.get_setting("model") or None)
    return FakeLLM()


def page(request: Request, name: str, data: dict) -> HTMLResponse:
    """Sayfayı verisiyle verir; giriş açıkken üst menüye hesap düğmesi eklenir."""
    return render_page(name, data, fill={"<!--ME-->": auth.me_html(auth.current_user(request))
                                         if config.AUTH else ""})


# --- sayfalar --------------------------------------------------------------------------------------

@app.get("/", response_class=HTMLResponse)
def ana_page(request: Request):
    if hedef.needs_goal():              # yeni kullanıcı: önce boyunu, kilosunu ve hedefini girsin
        return RedirectResponse("/hedef", status_code=303)
    return page(request, "ana", views.ana(toolbox(), llm()))


@app.get("/hedef", response_class=HTMLResponse)
def hedef_page(request: Request):
    """İlk girişte hedef belirleme; Ayarlar > Profil'den "Koçla yeniden belirle" ile de açılır."""
    user = auth.current_user(request) if config.AUTH else None
    return page(request, "hedef", hedef.page_data((user or {}).get("name", "")))


@app.post("/api/hedef/oneri")
def api_goal_advice(body: hedef.AdviceIn):
    """Koçun hedef önerisi: sağlıklı kilo aralığı, önerilen hedef ve hedef kilo kodla; açıklamayı Baş Koç yazar."""
    return goal_advice.advice(body.sex, body.age, body.height_cm, body.weight_kg, llm())


@app.get("/takvim", response_class=HTMLResponse)
def takvim_page(request: Request):
    return page(request, "takvim", takvim_view.takvim(toolbox(), llm(), 0))


@app.get("/ayarlar", response_class=HTMLResponse)
def ayarlar_page(request: Request):
    if config.AUTH:
        # Her kullanıcının kendi hesabı; eski arayüz (Streamlit) tek kullanıcılı olduğu için bağlantısı gösterilmez
        data = ayarlar_view.ayarlar(_status.get("ok"), "")
        data["account"] = auth.account_view(request, auth.current_user(request))
        return page(request, "ayarlar", data)
    # Telefon bağlantısı, örnek veri ve veriyi silme gibi seyrek ayarlar şimdilik eski arayüzde (Streamlit, 8501)
    return page(request, "ayarlar", ayarlar_view.ayarlar(_status.get("ok"),
                                                         f"http://{request.url.hostname}:8501/ayarlar"))


@app.get("/yasal", response_class=HTMLResponse)
def yasal_page():
    """Aydınlatma metni, açık rıza, kullanım şartları ve çerezler (herkes açabilir; kayıt sayfası buraya bağlanır)."""
    contact = html.escape(config.CONTACT_EMAIL) if config.CONTACT_EMAIL else ""
    who = html.escape(config.CONTROLLER)
    return render_page("yasal", {"contact": config.CONTACT_EMAIL},
                       fill={"__SORUMLU__": who, "__ILETISIM__": (f'<a href="mailto:{contact}">{contact}</a>'
                                                                 if contact else "seni davet eden proje ekibi"),
                             "__SURUM__": html.escape(accounts.CONSENT_DATE)})


@app.get("/healthz")
def health():
    return {"ok": True}


# --- ana sayfanın istekleri ------------------------------------------------------------------------

@app.get("/api/ana")
def api_ana():
    return views.ana(toolbox(), llm())


class ChatIn(BaseModel):
    text: str = Field(min_length=1, max_length=500)


def _english(text: str, model) -> str:
    """Site İngilizceyken koçun cevabı İngilizceye çevrilir (sayılar ve birimler aynı kalır). Model yoksa Türkçe kalır."""
    if not text or model.is_fake:
        return text
    try:
        out = model.chat([{"role": "system", "content": "Translate the user's Turkish text into natural English. "
                           "Keep every number, unit and line break. Reply with the translation only."},
                          {"role": "user", "content": text}], profile="karar")
        return out.strip() or text
    except Exception:  # noqa: BLE001 - çeviri olmazsa Türkçe cevap gider
        return text


@app.post("/api/chat")
def api_chat(body: ChatIn, request: Request):
    tb, model = toolbox(), llm()
    try:
        state = head_coach.chat(body.text.strip(), tb, model)
    except Exception as e:  # noqa: BLE001 - dil modeli ya da ağ hatası: kullanıcıya kısa ve anlaşılır cevap
        raise HTTPException(503, "Koça şu an ulaşılamadı. Biraz sonra tekrar dene.") from e
    dash.remember("Sohbet", state.get("trace", []), body.text)
    reply = state.get("reply", "")
    if request.headers.get("x-lang") == "en":
        reply = _english(reply, model)
    return {"reply": reply, "page": views.ana(tb, model)}


class UndoIn(BaseModel):
    reason: str


@app.post("/api/actions/{action_id}/undo")
def api_undo(action_id: int, body: UndoIn):
    if body.reason not in learning.REASONS:
        raise HTTPException(400, "Bilinmeyen neden.")
    tb, model = toolbox(), llm()
    res = actions.undo(action_id, body.reason, "", tb, model)
    if not res["ok"]:
        raise HTTPException(409, res["message"])
    today = clock.today()
    ready = recovery.readiness(today, tb, learning.constraints()["readiness_offset"])
    state = views.coach(today, ready)
    state["text"] = dash.relative(res["message"], today)       # "16 Aralık Çarşamba" -> "yarın"
    return {"message": state["text"], "coach": state, "ready": views.ready_view(ready),
            "chips": views.chips(state["state"], state.get("kind"))}


class WaterIn(BaseModel):
    ml: int = Field(default=views.WATER_STEP_ML, ge=50, le=1000)


@app.post("/api/water")
def api_water(body: WaterIn):
    today = clock.today().isoformat()
    db.add_water(today, body.ml, source="demo" if db.demo_mode() else "app")
    data = views.ana(toolbox(), llm())
    tile = next(t for t in data["right"] + data["more"] if t["key"] == "water")
    return {"tile": tile, "history": data["history"]["water"]}


@app.post("/api/morning")
def api_morning():
    tb, model = toolbox(), llm()
    try:
        r = head_coach.morning(clock.today(), tb, model, force=True)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, "Sabah kontrolü şu an yapılamadı. Biraz sonra tekrar dene.") from e
    dash.remember("Sabah kontrolü", r.get("trace", []))
    return {"ok": True}


# --- takvim sayfasının istekleri -------------------------------------------------------------------

@app.get("/api/takvim")
def api_takvim(week: int = Query(default=0, ge=0, le=1)):
    return takvim_view.takvim(toolbox(), llm(), week)


# Takvim > Antrenmanlarım: yapılan antrenmanların kaydı (hareket, set, tekrar, kg; kardiyoda süre, mesafe)
@app.get("/api/antrenman")
def api_workouts():
    return antrenman.view()


@app.post("/api/antrenman")
def api_add_workout(body: antrenman.WorkoutIn):
    return antrenman.add_workout(body)


@app.post("/api/antrenman/{workout_id}/sil")
def api_delete_workout(workout_id: int):
    return antrenman.delete_workout(workout_id)


# Takvime elle ekleme: kullanıcının kendi etkinliği ya da antrenmanı; cevap o haftanın takvimi
@app.post("/api/etkinlik")
def api_add_event(body: antrenman.EventIn):
    day = antrenman.add_event(body)
    week = antrenman.week_of(day)
    return {"week": week, "date": day, "page": takvim_view.takvim(toolbox(), llm(), week)}


@app.post("/api/etkinlik/{event_id}/sil")
def api_delete_event(event_id: str, week: int = Query(default=0, ge=0, le=1)):
    antrenman.delete_event(event_id)
    return {"page": takvim_view.takvim(toolbox(), llm(), week)}


class ShopIn(BaseModel):
    done: bool


@app.post("/api/shopping/{item_id}")
def api_shopping(item_id: int, body: ShopIn):
    if not db.set_task_done(item_id, body.done):
        raise HTTPException(404, "Bu madde listede yok.")
    return {"ok": True}


@app.post("/api/weekly")
def api_weekly():
    """Gelecek haftanın planı (normalde pazar akşamı kendiliğinden yapılır): antrenmanlar, menü, alışveriş listesi."""
    tb, model = toolbox(), llm()
    try:
        r = head_coach.weekly(clock.today(), tb, model)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, "Haftalık plan şu an yapılamadı. Biraz sonra tekrar dene.") from e
    dash.remember("Haftalık plan", r.get("trace", []))
    return {"summary": r.get("summary", ""), "page": takvim_view.takvim(tb, model, 1)}


# --- ayarlar sayfasının istekleri ------------------------------------------------------------------

class AgentIn(BaseModel):
    name: str
    on: bool


@app.post("/api/agents")
def api_agents(body: AgentIn):
    try:
        head_coach.set_agent(body.name, body.on)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return {"agents": ayarlar_view.agents()}


class SwitchIn(BaseModel):
    on: bool


@app.post("/api/memory")
def api_memory(body: SwitchIn):
    db.set_setting("memory_enabled", body.on)
    return {"memory": learning.memory_enabled()}


@app.post("/api/rules/{rule_id}/forget")
def api_forget_rule(rule_id: int):
    if rule_id not in {r["id"] for r in db.active_rules()}:
        raise HTTPException(404, "Bu kural yok.")
    db.set_rule_active(rule_id, False)
    return {"rules": ayarlar_view.rules()}


class ModelIn(BaseModel):
    mode: str


@app.post("/api/model")
def api_model(body: ModelIn):
    try:
        ayarlar_view.set_model(body.mode)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return ayarlar_view.model_view(_status.get("ok"))


@app.post("/api/profile")
def api_profile(body: dict = Body(...)):
    try:
        reply = ayarlar_view.save_profile(body)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return {"reply": reply, "profile": ayarlar_view.profile_view(clock.today())}
