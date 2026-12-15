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

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .. import clock, config, db
from ..agents import head_coach, recovery
from ..llm import FakeLLM, get_llm
from ..services import actions, learning
from ..toolbox import get_toolbox
from ..ui import dashboard as dash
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
    yield


app = FastAPI(title="WellCrew", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")
VERSION = static_version()
_lock = threading.Lock()
_llm_cache: dict = {}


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


def llm():
    """Model hazırsa gerçek modeli (EVREN ya da Ollama), değilse kural tabanlı yedeği verir. Modelin durumu 30
    saniyede bir sorulur (her istekte sormamak için)."""
    if config.FAKE_LLM or db.get_setting("force_fake_llm", False):
        return FakeLLM()
    with _lock:
        cached = _llm_cache.get("status")
        if not cached or time.time() - cached[0] > 30:
            status = get_llm(db.get_setting("model") or None).status()
            cached = (time.time(), status)
            _llm_cache["status"] = cached
    status = cached[1]
    if (status.get("ollama") or status.get("api")) and status.get("model"):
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
