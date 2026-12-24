"""Takvim > Antrenmanlarım ve takvime elle ekleme (Canlı arayüz).

Antrenmanlarım: yapılan antrenmanların kaydı (workouts tablosu): hareket, set, tekrar, kg; koşu ve yürüyüş
gibi kardiyoda süre ve mesafe. Kayıtlar üç yoldan gelir: kullanıcı buradan ekler, koça yazar ("bench 60 kg 3x8
yaptım") ya da Apple Sağlık'tan antrenman olarak gelir. Koç bu kayıtların hepsini okur (agents/insight.py).

Takvime elle ekleme ve düzenleme: kullanıcı kendi etkinliğini (ders, randevu, antrenman) ekler; takvimdeki her
etkinliğin gününü, saatini ve notunu değiştirebilir. Kendi etkinliklerini koçun ajanları taşıyamaz ve silemez (takvim
MCP sunucusunun kuralı). Google Takvim bağlıysa her değişiklik oraya da yazılır.
"""
import re
from datetime import date, datetime, timedelta

from fastapi import HTTPException
from pydantic import BaseModel, Field

from .. import catalog, clock, db
from ..agents import clashes
from ..agents.calendar_agent import CalendarAgent
from ..clock import MONTHS, WEEKDAYS
from ..metrics import fmt
from ..rule_parser import fold
from ..services import calendar

DAYS = 28                 # listede görünen geçmiş
PROGRESS_DAYS = 90        # gelişim kartlarının baktığı geçmiş
SOURCES = {"elle": "Sen ekledin", "chat": "Koça yazdın", "apple_health": "Apple Sağlık"}
CARDIO = list(catalog.CARDIO)


def _long(d: str) -> str:
    x = date.fromisoformat(d)
    return f"{x.day} {MONTHS[x.month - 1]} {WEEKDAYS[x.weekday()]}"


def _num(v, decimals=1) -> str:
    return fmt(v, decimals if v % 1 else 0)


def dose(w: dict) -> str:
    """'3×8 · 60 kg' ya da '30 dk · 5,2 km'"""
    parts = []
    if w.get("sets") and w.get("reps"):
        parts.append(f"{w['sets']}×{w['reps']}")
    elif w.get("sets"):
        parts.append(f"{w['sets']} set")
    if w.get("weight_kg"):
        parts.append(f"{_num(w['weight_kg'])} kg")
    if w.get("duration_min"):
        parts.append(f"{_num(w['duration_min'], 0)} dk")
    if w.get("distance_km"):
        parts.append(f"{_num(w['distance_km'])} km")
    return " · ".join(parts)


def cap(name: str) -> str:
    return name[:1].upper() + name[1:] if name else name


def canonical(name: str) -> str:
    """Yazılan hareketin standart adı: 'Bench' -> 'bench press', 'koştum' -> 'koşu'; bilinmiyorsa yazıldığı gibi."""
    t = name.strip().lower()
    found = catalog.find_exercise(t)
    if found:
        return found
    f = fold(t)
    for n, info in catalog.EXERCISES.items():
        if f in (fold(n), *(fold(a) for a in info["aliases"])):
            return n
    for n, words in catalog.CARDIO.items():
        if f in (fold(n), *(fold(w) for w in words)):
            return n
    return re.sub(r"\s+", " ", t)


def view(today: date | None = None) -> dict:
    """Son 4 haftanın antrenmanları (güne göre) ve hareketlerin gelişimi (son 90 gün)."""
    today = today or clock.today()
    start = (today - timedelta(days=PROGRESS_DAYS - 1)).isoformat()
    items = db.workouts_between(start, today.isoformat())
    if not db.demo_mode():
        items = db.without_demo(items)
    recent = [w for w in items if w["date"] >= (today - timedelta(days=DAYS - 1)).isoformat()]
    days = {}
    for w in sorted(recent, key=lambda x: (x["date"], x["id"]), reverse=True):
        days.setdefault(w["date"], []).append({
            "id": w["id"], "name": cap(w["name"]), "dose": dose(w), "src": SOURCES.get(w["source"], ""),
            "cardio": w["name"] in CARDIO or (not w.get("sets") and bool(w.get("duration_min")))})
    groups = []
    for d, rows in days.items():
        srcs = {r["src"] for r in rows}
        same = srcs.pop() if len(srcs) == 1 else ""
        if same:
            for r in rows:
                r["src"] = ""
        groups.append({"date": d, "src": same, "rows": rows,
                       "label": ("Bugün" if d == today.isoformat() else
                                 "Dün" if d == (today - timedelta(days=1)).isoformat() else _long(d))})
    progress = []
    for name in dict.fromkeys(w["name"] for w in reversed(items)):
        rows = [w for w in items if w["name"] == name and w.get("weight_kg")]
        if len(rows) < 2:
            continue
        first, last = rows[0], rows[-1]
        change = last["weight_kg"] - first["weight_kg"]
        progress.append({"name": cap(name), "last": f"{_num(last['weight_kg'])} kg",
                         "change": ("aynı" if not change else f"{'+' if change > 0 else '−'}{_num(abs(change))} kg"),
                         "up": change > 0, "since": f"{first['date'][8:].lstrip('0')} {MONTHS[int(first['date'][5:7]) - 1]}"
                         " kaydından beri", "n": len(rows),
                         "pts": [round(w["weight_kg"], 1) for w in rows][-8:]})
    weeks = []
    monday = clock.monday_of(today)
    for i in range(3, -1, -1):
        s = monday - timedelta(days=7 * i)
        n = len({w["date"] for w in items if s.isoformat() <= w["date"] <= (s + timedelta(days=6)).isoformat()})
        weeks.append({"label": "Bu hafta" if i == 0 else "Geçen hafta" if i == 1 else f"{i} hafta önce", "n": n})
    total = len({w["date"] for w in recent})
    return {"days": groups, "progress": progress[:6], "weeks": weeks,
            "sub": (f"Son 4 haftada {total} gün antrenman kaydın var." if total
                    else "Son 4 haftada antrenman kaydın yok. Yaptığını buradan ekle ya da koça yaz."),
            "names": [cap(n) for n in catalog.EXERCISES] + [cap(n) for n in CARDIO],
            "cardioNames": [cap(n) for n in CARDIO], "today": today.isoformat()}


class WorkoutIn(BaseModel):
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    name: str = Field(min_length=1, max_length=60)
    sets: int | None = Field(default=None, ge=1, le=30)
    reps: int | None = Field(default=None, ge=1, le=200)
    weight_kg: float | None = Field(default=None, gt=0, le=500)
    duration_min: float | None = Field(default=None, gt=0, le=600)
    distance_km: float | None = Field(default=None, gt=0, le=300)


def add_workout(body: WorkoutIn) -> dict:
    today = clock.today()
    try:
        d = date.fromisoformat(body.date)
    except ValueError:
        raise HTTPException(422, "Tarih anlaşılmadı.")
    if d > today:
        raise HTTPException(422, "Henüz yapılmamış bir antrenman kaydedilmez. İleri bir tarih için takvime ekle.")
    if d < today - timedelta(days=365):
        raise HTTPException(422, "Bir yıldan eski antrenman eklenmez.")
    if not any([body.sets, body.reps, body.weight_kg, body.duration_min, body.distance_km]):
        raise HTTPException(422, "Set ve tekrar ya da süre gir.")
    name = canonical(body.name)
    db.add_workout(d.isoformat(), name, body.weight_kg, body.sets, body.reps if body.sets else None,
                   body.duration_min, body.distance_km, source="elle")
    return view(today)


def delete_workout(workout_id: int) -> dict:
    with db.connect() as c:
        n = c.execute("DELETE FROM workouts WHERE id=?", (workout_id,)).rowcount
    if not n:
        raise HTTPException(404, "Kayıt bulunamadı.")
    return view()


# --- takvime elle ekleme ve düzenleme --------------------------------------------------------------------

class EventIn(BaseModel):
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    time: str = Field(pattern=r"^\d{2}:\d{2}$")
    minutes: int = Field(ge=5, le=1440)
    title: str = Field(min_length=1, max_length=200)
    note: str = Field(default="", max_length=5000)
    training: bool = False

    def times(self) -> dict:
        try:
            start = datetime.fromisoformat(f"{self.date}T{self.time}")
        except ValueError:
            raise HTTPException(422, "Gün ya da saat anlaşılmadı.")
        if not clock.today() - timedelta(days=60) <= start.date() <= clock.today() + timedelta(days=365):
            raise HTTPException(422, "Bu tarih çok uzak.")
        return {"start": f"{start:%Y-%m-%dT%H:%M}", "end": f"{start + timedelta(minutes=self.minutes):%Y-%m-%dT%H:%M}"}

    def clean_title(self) -> str:
        return re.sub(r"\s+", " ", self.title).strip()


def _change(job, *args, **fields):
    """Takvimde bir iş yapar. Google Takvim bağlıysa ve ulaşılamazsa hiçbir şey değişmez, kullanıcıya söylenir."""
    try:
        return job(*args, **fields)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, "Google Takvim'e şu an ulaşılamadı. Biraz sonra tekrar dene.") from e


def add_event(body: EventIn) -> str:
    """Kullanıcının kendi etkinliği; dönen değer etkinliğin günü."""
    _change(calendar.get_calendar().create_event, {
        "id": calendar.new_id(), "title": body.clean_title(), **body.times(), "intensity": "normal",
        "kind": "training" if body.training else "user", "created_by_agent": False,
        "details": {"manual": True, "note": body.note.strip()}})
    return body.date


def _find(event_id: str) -> tuple:
    cal = calendar.get_calendar()
    ev = _change(cal.get_event, event_id)
    if not ev:
        raise HTTPException(404, "Bu etkinlik artık takvimde yok.")
    return cal, ev


def edit_event(event_id: str, body: EventIn) -> tuple[str, bool]:
    """Kullanıcı etkinliğin gününü, saatini, süresini, notunu ve (koçun etkinliği değilse) adını değiştirir. Dönen:
    (etkinliğin günü, kullanıcının kendi etkinliği mi)."""
    cal, ev = _find(event_id)
    fields = {k: v for k, v in body.times().items() if v != ev[k]}
    if not ev["created_by_agent"] and body.clean_title() != ev["title"]:
        fields["title"] = body.clean_title()
    if body.note.strip() != ev["details"].get("note", ""):
        fields["details"] = {**ev["details"], "note": body.note.strip()}
    if fields:
        _change(cal.update_event, event_id, **fields)
    return body.date, not ev["created_by_agent"]


def accept_move(tb, event_id: str) -> tuple[str, str]:
    """Çakışan antrenmanı önerilen boş saate taşır. Dönen: (yeni başlangıç, yapılan iş)."""
    agent = CalendarAgent(tb, "takvim", clock.today().isoformat())
    day = _find(event_id)[1]["start"][:10]
    workout = next((w for w in clashes.find(agent.events(day, day)) if w["id"] == event_id), None)
    start = workout and clashes.better(agent, workout)
    if not start:
        raise HTTPException(409, "Bu antrenman için artık boş saat yok ya da çakışma kalmadı.")
    return start, clashes.move(agent, workout, start)[1]


def deletable(ev: dict) -> bool:
    """Yalnız Google Takvim'de duran etkinlikler buradan silinmez."""
    return ev["created_by_agent"] or calendar.manual(ev) or not ev["external_id"]


def delete_event(event_id: str):
    cal, ev = _find(event_id)
    if not deletable(ev):
        raise HTTPException(403, "Bu etkinlik Google Takvim'inden geliyor. Onu Google Takvim'den silebilirsin.")
    _change(cal.delete_event, event_id)


def week_of(day: str) -> int:
    """Etkinliğin günü bu haftadaysa 0, gelecek haftadaysa 1; değilse 0."""
    diff = (clock.monday_of(date.fromisoformat(day)) - clock.monday_of(clock.today())).days // 7
    return diff if diff in (0, 1) else 0
