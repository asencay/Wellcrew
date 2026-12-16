"""WellCrew'un yeni web sunucusu (FastAPI): "Canlı" arayüzün sayfalarını ve /api/... adreslerini verir.

Streamlit arayüzü (app.py) yedek olarak kalır; ikisi aynı veritabanını ve aynı ajanları kullanır.
Çalıştırmak: python -m wellcrew.web   (varsayılan adres http://127.0.0.1:8600, yalnız bu bilgisayardan açılır)

Güvenlik notları:
- Sunucu varsayılan olarak yalnız 127.0.0.1'i dinler. İnternete açmadan önce giriş (hesap) eklenecek.
- Veri değiştiren her istek (POST) "X-WellCrew: 1" başlığı ister. Başka bir site tarayıcıya bu başlıkla
  istek attıramaz (tarayıcı önce izin sorar, bu sunucu izin vermez); böylece başka siteden gizli istek gelmez.
- Sayfalar sıkı bir içerik güvenlik politikasıyla (CSP) gönderilir: yalnız bu sunucudan dosya yüklenir.
"""
import json
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .. import clock, config, db
from ..agents import head_coach, recovery
from ..llm import FakeLLM, get_llm
from ..services import actions, learning
from ..toolbox import get_toolbox
from ..ui import dashboard as dash
from . import ayarlar as ayarlar_view
from . import takvim as takvim_view
from . import views

HERE = Path(__file__).parent
STATIC = HERE / "static"
PAGES = HERE / "pages"

CSP = ("default-src 'self'; script-src 'self' 'unsafe-eval'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data:; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
       "form-action 'self'")
# Alpine.js sayfadaki x-text gibi ifadeleri çalıştırmak için 'unsafe-eval' ister; sayfaya dışarıdan betik
# girmediği (yalnız 'self') için risk düşük. Satır içi <script> çalışmaz; sayfanın verisi JSON olarak gömülür.


def static_version() -> str:
    """Statik dosyaların en son değişme zamanı: adreslere ?v= olarak eklenir; güncellemeden sonra tarayıcı eski
    CSS/JS'yi önbellekten kullanmaz."""
    return str(int(max(p.stat().st_mtime for p in STATIC.rglob("*") if p.is_file())))


@asynccontextmanager
async def lifespan(_app):
    db.init_db()            # yeni tablolar (ör. su) eski veritabanına da eklenir
    stop = threading.Event()
    if not config.FAKE_LLM:
        threading.Thread(target=_watch_model, args=(stop,), name="model-durumu", daemon=True).start()
    yield
    stop.set()


app = FastAPI(title="WellCrew", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")
VERSION = static_version()
STATUS_EVERY = 60           # saniye: modelin durumu arka planda bu aralıkla sorulur
_status: dict = {}          # {"ok": model hazır mı, "t": en son ne zaman soruldu}
_status_ready = threading.Event()


@app.middleware("http")
async def _headers(request: Request, call_next):
    if request.method == "POST" and request.headers.get("x-wellcrew") != "1":
        return JSONResponse({"detail": "İstek reddedildi."}, status_code=403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["X-Frame-Options"] = "DENY"
    if response.headers.get("content-type", "").startswith("text/html"):
        response.headers["Content-Security-Policy"] = CSP
        response.headers["Cache-Control"] = "no-store"
    return response


# --- ortak: araç kutusu ve dil modeli ------------------------------------------------------------------

def toolbox():
    return get_toolbox()


def _check_model():
    status = get_llm(db.get_setting("model") or None).status()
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


def page(name: str, data: dict) -> HTMLResponse:
    """pages/<name>.html'i verisiyle birlikte verir. Veri <script type="application/json"> içinde gider ('<'
    karakteri kaçırılır, böylece veri içindeki bir metin HTML'i bozamaz)."""
    html = (PAGES / f"{name}.html").read_text(encoding="utf-8")
    blob = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    html = html.replace("<!--DATA-->", f'<script id="wc-data" type="application/json">{blob}</script>')
    return HTMLResponse(html.replace("__V__", VERSION))


# --- sayfalar --------------------------------------------------------------------------------------

@app.get("/", response_class=HTMLResponse)
def ana_page():
    return page("ana", views.ana(toolbox(), llm()))


@app.get("/takvim", response_class=HTMLResponse)
def takvim_page():
    return page("takvim", takvim_view.takvim(toolbox(), llm(), 0))


@app.get("/ayarlar", response_class=HTMLResponse)
def ayarlar_page(request: Request):
    # Telefon bağlantısı, örnek veri ve veriyi silme gibi seyrek ayarlar şimdilik eski arayüzde (Streamlit, 8501)
    return page("ayarlar", ayarlar_view.ayarlar(_status.get("ok"), f"http://{request.url.hostname}:8501/ayarlar"))


@app.get("/healthz")
def health():
    return {"ok": True}


# --- ana sayfanın istekleri ------------------------------------------------------------------------

@app.get("/api/ana")
def api_ana():
    return views.ana(toolbox(), llm())


class ChatIn(BaseModel):
    text: str = Field(min_length=1, max_length=500)


@app.post("/api/chat")
def api_chat(body: ChatIn):
    tb, model = toolbox(), llm()
    try:
        state = head_coach.chat(body.text.strip(), tb, model)
    except Exception as e:  # noqa: BLE001 - dil modeli ya da ağ hatası: kullanıcıya kısa ve anlaşılır cevap
        raise HTTPException(503, "Koça şu an ulaşılamadı. Biraz sonra tekrar dene.") from e
    dash.remember("Sohbet", state.get("trace", []), body.text)
    return {"reply": state.get("reply", ""), "page": views.ana(tb, model)}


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
    tile = next(t for t in data["right"] if t["key"] == "water")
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
