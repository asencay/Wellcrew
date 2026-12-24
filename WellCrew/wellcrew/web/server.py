"""WellCrew'un web sunucusu (FastAPI): sayfaları ve /api/... adreslerini verir.

Çalıştırmak: python -m wellcrew.web   (varsayılan adres http://127.0.0.1:8600, yalnız bu bilgisayardan açılır)

İki çalışma şekli:
- Giriş kapalı (varsayılan): tek kullanıcı, veritabanı data/wellcrew.db.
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
import json
import threading
import time
import traceback
from contextlib import asynccontextmanager
from datetime import timedelta

from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .. import accounts, clock, config, db, scheduler
from ..agents import clashes, goal_advice, head_coach
from ..llm import FakeLLM, get_llm
from ..services import actions, learning
from ..toolbox import get_toolbox
from .. import dashboard as dash
from . import antrenman, auth, cards, gecmis, hedef, i18n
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
        for folder in {accounts.folder(user), accounts.folder(user, own=True)}:
            with config.as_user(folder):
                db.init_db()


def _schedule(stop: threading.Event):
    """Zamanlayıcı: her dakika her kullanıcının sabah kontrolü ve pazar planı zamanı geldi mi diye bakar."""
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
    else:
        db.init_db()        # yeni tablolar (ör. ajan günlüğü) eski veritabanına da eklenir
    threading.Thread(target=_schedule, args=(stop,), name="zamanlayici", daemon=True).start()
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


@app.middleware("http")
async def _language(request: Request, call_next):
    """İngilizce seçiliyse /api cevaplarındaki yazıları çevirir. UserMiddleware'in içinde: çeviriler kullanıcının
    veritabanında saklanır."""
    response = await call_next(request)
    if (not i18n.wanted(request) or not request.url.path.startswith("/api/")
            or response.headers.get("content-type") != "application/json"):
        return response
    body = b"".join([part async for part in response.body_iterator])
    data = await run_in_threadpool(lambda: i18n.translate(json.loads(body), llm()))
    answer = JSONResponse(data, status_code=response.status_code)
    answer.raw_headers += [h for h in response.raw_headers if h[0] not in (b"content-length", b"content-type")]
    return answer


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
    _status.update(ok=get_llm().status()["ok"], t=time.time())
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
    if config.FAKE_LLM:
        return FakeLLM()
    if not _status_ready.is_set():
        _status_ready.wait(timeout=3)
    if _status.get("ok", True):         # henüz bilinmiyorsa gerçek model denenir; hata olursa sohbet bunu söyler
        return get_llm()
    return FakeLLM()


def page(request: Request, name: str, data: dict) -> HTMLResponse:
    """Sayfayı verisiyle verir; giriş açıkken üst menüye hesap düğmesi eklenir. İngilizcede veri çevrilir (sayfadaki
    sabit yazıları tarayıcı çevirir: static/i18n.js)."""
    if i18n.wanted(request):
        data = i18n.translate(data, llm())
    return render_page(name, data, fill={"<!--ME-->": auth.me_html(auth.current_user(request))
                                         if config.AUTH else ""})


# --- sayfalar --------------------------------------------------------------------------------------

@app.get("/", response_class=HTMLResponse)
def ana_page(request: Request):
    if hedef.needs_goal():              # yeni kullanıcı: önce boyunu, kilosunu ve hedefini girsin
        return RedirectResponse("/hedef", status_code=303)
    return page(request, "ana", ana_data())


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
    return page(request, "takvim", takvim_view.takvim(toolbox()))


@app.get("/ayarlar", response_class=HTMLResponse)
def ayarlar_page(request: Request):
    data = ayarlar_view.ayarlar()
    if config.AUTH:
        data["account"] = auth.account_view(request, auth.current_user(request))
    return page(request, "ayarlar", data)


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
def ana_data() -> dict:
    tb = toolbox()
    return {**views.ana(tb), "cards": cards.view(tb)}


class ChatIn(BaseModel):
    text: str = Field(min_length=1, max_length=500)


@app.post("/api/chat")
def api_chat(body: ChatIn, request: Request):
    tb, model = toolbox(), llm()
    text = body.text.strip()
    if i18n.wanted(request):
        text = i18n.turkish(text, model)
    try:
        state = head_coach.chat(text, tb, model)
    except Exception as e:  # noqa: BLE001 - dil modeli ya da ağ hatası: kullanıcıya kısa ve anlaşılır cevap
        raise HTTPException(503, "Koça şu an ulaşılamadı. Biraz sonra tekrar dene.") from e
    return {"reply": state.get("reply", ""), "action": views.chat_action(state), "page": ana_data()}


class UndoIn(BaseModel):
    reason: str
    also: list[int] = []            # aynı cevapla yapılan ve birlikte geri alınacak diğer işler


@app.post("/api/actions/{action_id}/undo")
def api_undo(action_id: int, body: UndoIn):
    if body.reason not in learning.REASONS:
        raise HTTPException(400, "Bilinmeyen neden.")
    tb, model = toolbox(), llm()
    res = actions.undo(action_id, body.reason, "", tb, model, body.also)
    if not res["ok"]:
        raise HTTPException(409, res["message"])
    data, message = ana_data(), dash.relative(res["message"], clock.today())      # "16 Aralık Çarşamba" -> "yarın"
    if data["coach"].get("actionId") == action_id:         # günün kararı geri alındı: mesajın yerine bu yazar
        data["coach"]["text"] = message
    return {"message": message, "page": data}


class WaterIn(BaseModel):
    ml: int = Field(default=views.WATER_STEP_ML, ge=50, le=1000)


@app.post("/api/water")
def api_water(body: WaterIn):
    today = clock.today().isoformat()
    db.add_water(today, body.ml, source="demo" if db.demo_mode() else "app")
    data = views.ana(toolbox())
    tile = next(t for t in data["right"] + data["more"] if t["key"] == "water")
    return {"tile": tile, "history": data["history"]["water"]}


@app.post("/api/morning")
def api_morning():
    tb, model = toolbox(), llm()
    try:
        head_coach.morning(clock.today(), tb, model, force=True)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, "Sabah kontrolü şu an yapılamadı. Biraz sonra tekrar dene.") from e
    return {"ok": True}


# --- takvim sayfasının istekleri -------------------------------------------------------------------

@app.get("/api/takvim")
def api_takvim(week: int = Query(default=0, ge=0, le=1)):
    return takvim_view.takvim(toolbox(), week)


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


# Takvime elle ekleme ve düzenleme; cevap o haftanın takvimi
@app.post("/api/etkinlik")
def api_add_event(body: antrenman.EventIn):
    day = antrenman.add_event(body)
    return _calendar_of(day, clashes.solve(toolbox(), day))


@app.post("/api/etkinlik/{event_id}")
def api_edit_event(event_id: str, body: antrenman.EventIn):
    day, own = antrenman.edit_event(event_id, body)
    return _calendar_of(day, clashes.solve(toolbox(), day) if own else [])


@app.post("/api/etkinlik/{event_id}/tasi")
def api_move_clash(event_id: str):
    """Kullanıcı, çakışan antrenman için önerilen saati kabul etti."""
    start, done = antrenman.accept_move(toolbox(), event_id)
    return _calendar_of(start[:10], [done])


def _calendar_of(day: str, did: list[str]) -> dict:
    """Etkinliğin gününün olduğu haftanın takvimi. did: koçun çakışma yüzünden yaptığı taşımalar."""
    week = antrenman.week_of(day)
    return {"week": week, "date": day, "did": did, "page": takvim_view.takvim(toolbox(), week)}


@app.post("/api/etkinlik/{event_id}/sil")
def api_delete_event(event_id: str, week: int = Query(default=0, ge=0, le=1)):
    antrenman.delete_event(event_id)
    return {"page": takvim_view.takvim(toolbox(), week)}


class WeeklyIn(BaseModel):
    first: bool = False         # yeni kullanıcının ilk planı: cumaya kadar bu haftanın kalanı da planlanır


@app.post("/api/weekly")
def api_weekly(body: WeeklyIn):
    """Haftalık plan (normalde pazar akşamı kendiliğinden yapılır): antrenmanlar, menü, alışveriş listesi."""
    tb, model, today = toolbox(), llm(), clock.today()
    week = 0 if body.first and today.weekday() <= 4 else 1
    try:
        r = head_coach.weekly(today, tb, model, clock.monday_of(today) + timedelta(days=7 * week))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, "Haftalık plan şu an yapılamadı. Biraz sonra tekrar dene.") from e
    return {"summary": r.get("summary", ""), "page": takvim_view.takvim(tb, week)}


# --- ayarlar sayfasının istekleri ------------------------------------------------------------------

class SwitchIn(BaseModel):
    on: bool


@app.post("/api/kendiliginden")
def api_acts_alone(body: SwitchIn):
    """Koç takvimi kendiliğinden değiştirebilsin mi? Kapalıyken yalnız önerir (calendar_agent.acts_alone)."""
    db.set_setting("acts_alone", body.on)
    return {"on": body.on}


@app.post("/api/bildikleri/{memory_id}/unut")
def api_forget(memory_id: str):
    """Koçun bildiklerinden birini siler (ana sayfadaki kart)."""
    if not cards.forget(memory_id):
        raise HTTPException(404, "Bu kayıt yok.")
    return {"page": ana_data()}


@app.post("/api/profile")
def api_profile(body: dict = Body(...)):
    try:
        reply = ayarlar_view.save_profile(body, toolbox())
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return {"reply": reply, "profile": ayarlar_view.profile_view(clock.today())}
