"""SQLite veritabanı: bütün kayıtlar, takvim, eylem kaydı ve ajan günlüğü burada. Uzun süreli hafıza da aynı
dosyada, LangGraph'ın kendi tablosunda durur (memory.py).

Tarihler metin olarak saklanır: gün 'YYYY-AA-GG', saat 'YYYY-AA-GGTSS:DD'.
"""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

from . import clock, config
from .metrics import COLUMNS as METRIC_COLUMNS

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS profile (key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE IF NOT EXISTS workouts (
    id INTEGER PRIMARY KEY, date TEXT, name TEXT, weight_kg REAL, sets INTEGER, reps INTEGER,
    duration_min REAL, distance_km REAL, source TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS meals (
    id INTEGER PRIMARY KEY, date TEXT, meal TEXT, name TEXT, amount REAL, unit TEXT,
    kcal REAL, protein_g REAL, source TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS daily_metrics (
    date TEXT PRIMARY KEY, sleep_hours REAL, hrv_ms REAL, resting_hr REAL, steps REAL,
    active_kcal REAL, vo2max REAL, source TEXT, weight_kg REAL, exercise_min REAL, distance_km REAL,
    sleep_stages TEXT);
CREATE TABLE IF NOT EXISTS checkins (
    date TEXT PRIMARY KEY, soreness INTEGER, stress INTEGER, mood INTEGER, note TEXT);
CREATE TABLE IF NOT EXISTS ratings (date TEXT PRIMARY KEY, rating INTEGER, readiness REAL);

CREATE TABLE IF NOT EXISTS events (
    id TEXT PRIMARY KEY, title TEXT, start TEXT, end TEXT, kind TEXT, intensity TEXT,
    created_by_agent INTEGER, details TEXT, external_id TEXT);
CREATE TABLE IF NOT EXISTS task_items (
    id INTEGER PRIMARY KEY, list_title TEXT, title TEXT, notes TEXT, done INTEGER DEFAULT 0,
    batch_id TEXT, external_id TEXT);

CREATE TABLE IF NOT EXISTS actions (
    id INTEGER PRIMARY KEY, ts TEXT, routine TEXT, agent TEXT, action_type TEXT, summary TEXT,
    reason TEXT, payload TEXT, status TEXT DEFAULT 'done', undo_reason_code TEXT,
    undo_reason_text TEXT, undone_at TEXT);
CREATE TABLE IF NOT EXISTS feedback (
    id INTEGER PRIMARY KEY, ts TEXT, action_id INTEGER, reason_code TEXT, context TEXT);
CREATE TABLE IF NOT EXISTS agent_log (
    id INTEGER PRIMARY KEY, run_id TEXT, ts TEXT, graph TEXT, title TEXT, node TEXT, text TEXT, ms INTEGER);
CREATE TABLE IF NOT EXISTS translations (tr TEXT PRIMARY KEY, en TEXT);
CREATE TABLE IF NOT EXISTS plans (week_start TEXT PRIMARY KEY, plan TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY, ts TEXT, text TEXT, action_ids TEXT, seen INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS chat (
    id INTEGER PRIMARY KEY, ts TEXT, role TEXT, content TEXT);
CREATE TABLE IF NOT EXISTS water (
    id INTEGER PRIMARY KEY, date TEXT, ml REAL, source TEXT, created_at TEXT);
"""


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


@contextmanager
def connect():
    path = config.db_path()          # tek kullanıcıda DB_PATH; giriş açıkken isteği yapan kullanıcının veritabanı
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


# Sonradan eklenen sütunlar: eski veritabanlarına da eklenir (veri silinmez)
ADDED_COLUMNS = {"daily_metrics": {"weight_kg": "REAL", "exercise_min": "REAL", "distance_km": "REAL",
                                   "sleep_stages": "TEXT", "walking_hr": "REAL", "resp_rate": "REAL",
                                   "cardio_recovery": "REAL", "body_fat": "REAL", "flights": "REAL",
                                   "stand_min": "REAL", "mindful_min": "REAL"}}


def init_db():
    with connect() as c:
        c.executescript(SCHEMA)
        for table, cols in ADDED_COLUMNS.items():
            have = {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}
            for col, kind in cols.items():
                if col not in have:
                    _add_column(c, table, col, kind)


def _add_column(c, table, col, kind):
    """Eksik sütunu ekler. Güncellemeden sonraki ilk açılışta web sunucusu ve MCP sunucuları
    aynı anda başlar; biri sütunu bir an önce eklediyse ötekiler hata vermeden devam eder."""
    try:
        c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {kind}")
    except sqlite3.OperationalError as e:
        if "duplicate column" not in str(e).lower():
            raise


def _rows(cur):
    return [dict(r) for r in cur.fetchall()]


# --- ayarlar ve profil -------------------------------------------------------

def get_setting(key, default=None):
    with connect() as c:
        r = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return json.loads(r["value"]) if r else default


def set_setting(key, value):
    with connect() as c:
        c.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, json.dumps(value)))


DEFAULT_PROFILE = {
    "name": "Ahmet", "sex": "male", "age": 22, "height_cm": 178, "weight_kg": 75,
    "goal": "kas",              # kilo_ver | kas | kondisyon | koru
    "target_weight_kg": None, "weeks_to_target": None,
    "training_days": 4, "session_minutes": 60, "preferred_hour": 18,
    "equipment": "salon",       # salon | dambil | ekipmansiz
    "activity": "orta",         # az | orta | cok
    "level": "duzenli",         # yeni | duzenli: yeni başlayana ayrı program yazılır
    "limitations": [],          # zorlanan bölgeler: diz, bel, omuz ... (catalog.AREAS)
}


def get_profile() -> dict:
    with connect() as c:
        rows = c.execute("SELECT key, value FROM profile").fetchall()
    p = dict(DEFAULT_PROFILE)
    p.update({r["key"]: json.loads(r["value"]) for r in rows})
    return p


def save_profile(values: dict):
    with connect() as c:
        for k, v in values.items():
            c.execute("INSERT OR REPLACE INTO profile VALUES (?,?)", (k, json.dumps(v)))


# --- kayıtlar ----------------------------------------------------------------

def add_workout(date, name, weight_kg=None, sets=None, reps=None, duration_min=None,
                distance_km=None, source="chat") -> int:
    with connect() as c:
        cur = c.execute(
            "INSERT INTO workouts (date,name,weight_kg,sets,reps,duration_min,distance_km,source,created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (date, name, weight_kg, sets, reps, duration_min, distance_km, source, now()))
        return cur.lastrowid


def workouts_between(start, end):
    with connect() as c:
        return _rows(c.execute("SELECT * FROM workouts WHERE date BETWEEN ? AND ? ORDER BY date",
                               (start, end)))


def last_performance(name):
    with connect() as c:
        r = c.execute("SELECT * FROM workouts WHERE lower(name)=lower(?) AND weight_kg IS NOT NULL "
                      "ORDER BY date DESC, id DESC LIMIT 1", (name,)).fetchone()
    return dict(r) if r else None


def add_meal(date, meal, name, amount=None, unit=None, kcal=None, protein_g=None, source="chat") -> int:
    with connect() as c:
        cur = c.execute(
            "INSERT INTO meals (date,meal,name,amount,unit,kcal,protein_g,source,created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (date, meal, name, amount, unit, kcal, protein_g, source, now()))
        return cur.lastrowid


def meals_between(start, end):
    with connect() as c:
        return _rows(c.execute("SELECT * FROM meals WHERE date BETWEEN ? AND ? ORDER BY date, id",
                               (start, end)))


def upsert_metrics(date, source="apple_health", **fields):
    """Bir günün ölçümlerini yazar; verilmeyen (None) alanlar olduğu gibi kalır. sleep_stages bir sözlüktür."""
    with connect() as c:
        c.execute("INSERT OR IGNORE INTO daily_metrics (date, source) VALUES (?,?)", (date, source))
        for k in METRIC_COLUMNS:
            v = fields.get(k)
            if v is not None:
                if k == "sleep_stages":
                    v = json.dumps(v)
                c.execute(f"UPDATE daily_metrics SET {k}=?, source=? WHERE date=?", (v, source, date))


def clear_metric(date, field):
    """Bir günün tek bir ölçümünü siler (örneğin telefondan yanlış gelmiş bir değer)."""
    if field not in METRIC_COLUMNS:
        raise ValueError(field)
    with connect() as c:
        c.execute(f"UPDATE daily_metrics SET {field}=NULL WHERE date=?", (date,))


def delete_metrics(date):
    with connect() as c:
        c.execute("DELETE FROM daily_metrics WHERE date=?", (date,))


def metrics_between(start, end):
    with connect() as c:
        rows = _rows(c.execute("SELECT * FROM daily_metrics WHERE date BETWEEN ? AND ? ORDER BY date",
                               (start, end)))
    for r in rows:
        r["sleep_stages"] = json.loads(r["sleep_stages"]) if r.get("sleep_stages") else None
    return rows


def demo_mode() -> bool:
    """Örnek veri modu açık mı? (Ayarlar > Sistem'den örnek veri yüklenince açılır.)"""
    return bool(get_setting("demo_today"))


def without_demo(rows: list[dict]) -> list[dict]:
    """Örnek veri modunda değilken örnek (uydurma) kayıtları gizler; gerçek veriyle karışmasınlar."""
    return rows if demo_mode() else [r for r in rows if r.get("source") != "demo"]


def save_checkin(date, soreness=None, stress=None, mood=None, note=""):
    with connect() as c:
        c.execute("INSERT OR REPLACE INTO checkins VALUES (?,?,?,?,?)", (date, soreness, stress, mood, note))


def get_checkin(date):
    with connect() as c:
        r = c.execute("SELECT * FROM checkins WHERE date=?", (date,)).fetchone()
    return dict(r) if r else None


def save_rating(date, rating, readiness=None):
    with connect() as c:
        c.execute("INSERT OR REPLACE INTO ratings VALUES (?,?,?)", (date, rating, readiness))


def ratings_all():
    with connect() as c:
        return _rows(c.execute("SELECT * FROM ratings ORDER BY date"))


# --- yerel takvim ve yapılacaklar listesi --------------------------------------

def add_event(ev: dict):
    with connect() as c:
        c.execute("INSERT OR REPLACE INTO events VALUES (?,?,?,?,?,?,?,?,?)",
                  (ev["id"], ev["title"], ev["start"], ev["end"], ev.get("kind", "other"),
                   ev.get("intensity"), int(ev.get("created_by_agent", 0)),
                   json.dumps(ev.get("details", {}), ensure_ascii=False), ev.get("external_id")))


def get_event(event_id):
    with connect() as c:
        r = c.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
    return _event(dict(r)) if r else None


def _event(d):
    d["created_by_agent"] = bool(d["created_by_agent"])
    d["details"] = json.loads(d["details"] or "{}")
    return d


def update_event(event_id, **fields):
    if "details" in fields:
        fields["details"] = json.dumps(fields["details"], ensure_ascii=False)
    with connect() as c:
        for k, v in fields.items():
            c.execute(f"UPDATE events SET {k}=? WHERE id=?", (v, event_id))


def delete_event(event_id):
    with connect() as c:
        c.execute("DELETE FROM events WHERE id=?", (event_id,))


def events_between(start, end):
    """start ve end dahil, 'YYYY-AA-GG' ya da tam saat olabilir."""
    end = end if "T" in end else end + "T23:59"
    with connect() as c:
        rows = _rows(c.execute("SELECT * FROM events WHERE start < ? AND end > ? ORDER BY start",
                               (end, start)))
    return [_event(r) for r in rows]


def add_task_items(list_title, items, batch_id):
    with connect() as c:
        for it in items:
            c.execute("INSERT INTO task_items (list_title,title,notes,batch_id) VALUES (?,?,?,?)",
                      (list_title, it["title"], it.get("notes", ""), batch_id))


def task_items(list_title=None):
    with connect() as c:
        if list_title:
            return _rows(c.execute("SELECT * FROM task_items WHERE list_title=? ORDER BY id", (list_title,)))
        return _rows(c.execute("SELECT * FROM task_items ORDER BY id"))


def set_task_done(item_id: int, done: bool) -> bool:
    """Alışveriş listesindeki bir maddeyi işaretler ya da işareti kaldırır. Madde yoksa False döner."""
    with connect() as c:
        return c.execute("UPDATE task_items SET done=? WHERE id=?", (int(done), item_id)).rowcount > 0


def delete_task_batch(batch_id):
    with connect() as c:
        c.execute("DELETE FROM task_items WHERE batch_id=?", (batch_id,))


# --- eylem kaydı, geri bildirim, bellek --------------------------------------

def log_action(routine, agent, action_type, summary, reason, payload) -> int:
    with connect() as c:
        cur = c.execute(
            "INSERT INTO actions (ts,routine,agent,action_type,summary,reason,payload) VALUES (?,?,?,?,?,?,?)",
            (clock.now().isoformat(), routine, agent, action_type, summary, reason,
             json.dumps(payload, ensure_ascii=False)))
        return cur.lastrowid


def _action(d):
    d["payload"] = json.loads(d["payload"] or "{}")
    return d


def get_action(action_id):
    with connect() as c:
        r = c.execute("SELECT * FROM actions WHERE id=?", (action_id,)).fetchone()
    return _action(dict(r)) if r else None


def list_actions(limit=100):
    with connect() as c:
        rows = _rows(c.execute("SELECT * FROM actions ORDER BY id DESC LIMIT ?", (limit,)))
    return [_action(r) for r in rows]


def actions_between(start, end):
    with connect() as c:
        rows = _rows(c.execute("SELECT * FROM actions WHERE ts BETWEEN ? AND ? ORDER BY id",
                               (start, end + "T23:59:59")))
    return [_action(r) for r in rows]


def update_action_payload(action_id, payload: dict):
    with connect() as c:
        c.execute("UPDATE actions SET payload=? WHERE id=?", (json.dumps(payload, ensure_ascii=False), action_id))


def mark_undone(action_id, reason_code, reason_text=""):
    with connect() as c:
        c.execute("UPDATE actions SET status='undone', undo_reason_code=?, undo_reason_text=?, undone_at=?"
                  " WHERE id=?", (reason_code, reason_text, now(), action_id))


def add_feedback(action_id, reason_code, context: dict):
    with connect() as c:
        c.execute("INSERT INTO feedback (ts,action_id,reason_code,context) VALUES (?,?,?,?)",
                  (now(), action_id, reason_code, json.dumps(context, ensure_ascii=False)))


def feedback_by_code(reason_code):
    with connect() as c:
        rows = _rows(c.execute("SELECT * FROM feedback WHERE reason_code=? ORDER BY id", (reason_code,)))
    for r in rows:
        r["context"] = json.loads(r["context"] or "{}")
    return rows


# --- ajan günlüğü -------------------------------------------------------------

LOG_DAYS = 30


def translations(texts: list[str]) -> dict[str, str]:
    """Saklanan çeviriler: {Türkçe metin: İngilizcesi} (web/i18n.py)."""
    with connect() as c:
        rows = c.execute(f"SELECT tr, en FROM translations WHERE tr IN ({','.join('?' * len(texts))})", texts)
        return {r["tr"]: r["en"] for r in rows}


def save_translations(pairs: dict[str, str]):
    with connect() as c:
        c.executemany("INSERT OR REPLACE INTO translations VALUES (?,?)", pairs.items())


def add_log(run_id, graph, title, node, lines: list[str], ms):
    """Bir iş akışı adımını yazar (adımın birden çok satırı olabilir). 30 günden eski kayıtlar silinir."""
    with connect() as c:
        c.executemany("INSERT INTO agent_log (run_id,ts,graph,title,node,text,ms) VALUES (?,?,?,?,?,?,?)",
                      [(run_id, clock.now().isoformat(), graph, title[:90], node, line, ms) for line in lines or [""]])
        c.execute("DELETE FROM agent_log WHERE ts < ?", ((clock.now() - timedelta(days=LOG_DAYS)).isoformat(),))


def list_log(limit=200, graph=None, day=None) -> list[dict]:
    """Günlük satırları, yeniden eskiye."""
    with connect() as c:
        return _rows(c.execute("SELECT * FROM agent_log WHERE graph LIKE ? AND ts LIKE ? ORDER BY id DESC LIMIT ?",
                               (graph or "%", f"{day or ''}%", limit)))


def last_run(graph, day=None) -> list[dict]:
    """Bir iş akışının (o günkü) son çalışmasının adımları, sırasıyla."""
    rows = list_log(200, graph, day)
    return [r for r in reversed(rows) if r["run_id"] == rows[0]["run_id"]] if rows else []


def save_plan(week_start, plan: dict):
    with connect() as c:
        c.execute("INSERT OR REPLACE INTO plans VALUES (?,?,?)",
                  (week_start, json.dumps(plan, ensure_ascii=False), now()))


def get_plan(week_start):
    with connect() as c:
        r = c.execute("SELECT plan FROM plans WHERE week_start=?", (week_start,)).fetchone()
    return json.loads(r["plan"]) if r else None


def add_notification(text, action_ids=()):
    with connect() as c:
        c.execute("INSERT INTO notifications (ts,text,action_ids) VALUES (?,?,?)",
                  (now(), text, json.dumps(list(action_ids))))


def list_notifications(limit=20):
    with connect() as c:
        rows = _rows(c.execute("SELECT * FROM notifications ORDER BY id DESC LIMIT ?", (limit,)))
    for r in rows:
        r["action_ids"] = json.loads(r["action_ids"] or "[]")
    return rows


# --- su (uygulamadaki bardak düğmesiyle girilir) ------------------------------------

def add_water(date, ml, source="app") -> int:
    with connect() as c:
        cur = c.execute("INSERT INTO water (date,ml,source,created_at) VALUES (?,?,?,?)", (date, ml, source, now()))
        return cur.lastrowid


def water_by_day(start, end) -> dict:
    """Günlük su toplamı (ml): {'2026-12-15': 750.0, ...}. Örnek veri modu kapalıyken örnek kayıtlar sayılmaz."""
    demo = "" if demo_mode() else " AND COALESCE(source,'') != 'demo'"
    with connect() as c:
        rows = c.execute(f"SELECT date, SUM(ml) AS ml FROM water WHERE date BETWEEN ? AND ?{demo} GROUP BY date",
                         (start, end)).fetchall()
    return {r["date"]: r["ml"] for r in rows}


def water_last(date) -> str | None:
    """O günün son su kaydının zamanı ('2026-12-15T09:40:00') ya da None."""
    demo = "" if demo_mode() else " AND COALESCE(source,'') != 'demo'"
    with connect() as c:
        r = c.execute(f"SELECT MAX(created_at) AS ts FROM water WHERE date=?{demo}", (date,)).fetchone()
    return r["ts"] if r else None


def add_chat(role, content):
    with connect() as c:
        c.execute("INSERT INTO chat (ts,role,content) VALUES (?,?,?)", (now(), role, content))


def chat_history(limit=50):
    with connect() as c:
        rows = _rows(c.execute("SELECT * FROM chat ORDER BY id DESC LIMIT ?", (limit,)))
    return list(reversed(rows))


def backup() -> Path:
    """Veritabanının o anki kopyasını data/yedek klasörüne alır (silme işlemlerinden önce)."""
    path = config.db_path()
    folder = path.parent / "yedek"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"wellcrew-{datetime.now():%Y%m%d-%H%M%S}.db"
    src, dst = sqlite3.connect(path), sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return target


def reset_all():
    """Bütün veriyi siler (Ayarlar'daki 'Tüm verimi sil' düğmesi)."""
    with connect() as c:
        tables = {r["name"] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for t in ["workouts", "meals", "daily_metrics", "checkins", "ratings", "events", "task_items", "actions",
                  "feedback", "store", "agent_log", "plans", "notifications", "chat", "profile", "water"]:
            if t in tables:                  # store: uzun süreli hafıza (memory.py), ilk hatırada oluşur
                c.execute(f"DELETE FROM {t}")
