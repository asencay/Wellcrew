"""Ana sayfanın yan kartları. Geniş ekranda çekirdeğin soluna ve sağına, dar ekranda altına dizilir.

start  "Başlarken": yeni kullanıcıya sırayla ne yapacağını gösterir (hedef, veri, ilk hafta, ilk antrenman)
next   sıradaki antrenman: günü, saati ve hareketleri
week   bu hafta: yapılan ve planlanan günler, antrenman ve hareket hedefi
menu   bugünün menüsü
done   koçun son yaptıkları (kendi kararıyla, sohbette ya da pazar planında)
knows  koçun kullanıcı hakkında bildikleri (uzun süreli hafıza)
"""
from datetime import date, timedelta

from .. import catalog, clock, db
from ..agents import training
from ..dashboard import DAY_NAMES, cap, relative
from . import ayarlar, takvim

START_DAYS = 5        # koç "normalini" bilmek için en az bu kadar günlük veri ister
DONE_ROWS = 4
KIND_ICON = {"move_event": "cal", "change_events": "dumb", "create_event": "cal", "create_tasks": "bowl"}


def view(tb) -> dict:
    today, now = clock.today(), clock.now().isoformat()[:16]
    monday = clock.monday_of(today)
    events = tb.call("calendar", "list_events", start=monday.isoformat(),
                     end=(monday + timedelta(days=13)).isoformat())["events"]
    plan = db.get_plan(monday.isoformat())
    return {"start": start(today, bool(plan or db.get_plan((monday + timedelta(days=7)).isoformat()))),
            "next": next_workout(events, plan, today, now), "week": week(events, today),
            "menu": takvim.day_menu(plan, today.isoformat()), "done": coach_did(today), "knows": knows()}


# --- yeni kullanıcı ------------------------------------------------------------------------------------

def start(today: date, planned: bool) -> dict | None:
    """Sıradaki adımlar. Hepsi bitince ya da koç kullanıcıyı tanıyınca kart kaybolur."""
    if db.demo_mode():
        return None
    first = (today - timedelta(days=13)).isoformat()
    measured = {m["date"] for m in db.metrics_between(first, today.isoformat())}
    told = {(today - timedelta(days=i)).isoformat() for i in range(14)
            if db.get_checkin((today - timedelta(days=i)).isoformat())}
    known = len(measured | told)
    if known >= START_DAYS and planned:
        return None
    trained = bool(db.workouts_between((today - timedelta(days=90)).isoformat(), today.isoformat()))
    steps = [
        {"title": "Hedefini gir", "sub": "Boyun, kilon, isteğin", "href": "/hedef",
         "done": bool(db.get_setting("profile_confirmed"))},
        {"title": "Telefonunu bağla", "sub": "Saatin yoksa geç", "href": "/ayarlar#hesap",
         "done": bool(measured)},
        {"title": "İlk haftanı planla", "sub": "Antrenman ve menü", "do": "plan",
         "done": planned},
        {"title": "İlk antrenmanını yaz", "sub": "\"30 dk yürüdüm\" yaz", "do": "log",
         "done": trained},
        {"title": "Koç seni tanısın", "sub": "Her sabah hâlini yaz",
         "count": f"{min(known, START_DAYS)}/{START_DAYS}", "done": known >= START_DAYS},
    ]
    return {"steps": steps, "left": sum(not s["done"] for s in steps)}


# --- plan ------------------------------------------------------------------------------------------------

def next_workout(events: list[dict], plan: dict | None, today: date, now: str) -> dict | None:
    """Bugünden sonraki ilk antrenman (koçun koyduğu ya da kullanıcının eklediği)."""
    coming = sorted((e for e in events if e["end"][:16] > now and takvim.kind_of(e) in ("w", "k")
                     and e.get("intensity") != "iptal"), key=lambda e: e["start"])
    if not coming:
        return None
    ev = coming[0]
    sessions = {s.get("event_id"): s for s in ((plan or {}).get("training") or {}).get("sessions", [])}
    rows = takvim.exercises(ev, sessions)
    minutes = takvim.minutes(ev["end"]) - takvim.minutes(ev["start"])
    return {"title": takvim.label(ev["title"]), "when": cap(takvim.day_phrase(ev["start"], today)),
            "minutes": minutes, "kind": takvim.kind_of(ev), "ex": rows[:5], "more": max(0, len(rows) - 5)}


def week(events: list[dict], today: date) -> dict:
    """Haftanın yedi günü ve iki hedef: antrenman günü sayısı ile hareket dakikası."""
    monday = clock.monday_of(today)
    sunday = (monday + timedelta(days=6)).isoformat()
    workouts = db.workouts_between(monday.isoformat(), today.isoformat())
    trained = {w["date"] for w in workouts}
    planned = {e["start"][:10] for e in events if takvim.kind_of(e) in ("w", "k") and e.get("intensity") != "iptal"}
    days = []
    for i in range(7):
        d = monday + timedelta(days=i)
        iso = d.isoformat()
        state = "done" if iso in trained else "plan" if iso in planned and d >= today else ""
        days.append({"wd": DAY_NAMES[i], "n": d.day, "today": d == today, "state": state})
    strength = {e["start"][:10] for e in events if takvim.kind_of(e) == "w" and e["start"][:10] <= sunday}
    lifted = {w["date"] for w in workouts if w.get("sets")}

    before = active_minutes(monday - timedelta(days=7), monday - timedelta(days=1))
    bars = [{"label": "Hareket", "now": active_minutes(monday, today), "unit": "dk",
             "goal": training.aerobic_goal(db.get_profile(), before)}]
    if strength:
        bars.insert(0, {"label": "Kuvvet antrenmanı", "now": len(lifted), "goal": len(strength | lifted), "unit": ""})
    return {"days": days, "bars": bars}


def active_minutes(first: date, last: date) -> int:
    """Saatin ölçtüğü egzersiz dakikası; saat yoksa yazılan antrenmanların süresi."""
    first, last = first.isoformat(), last.isoformat()
    measured = sum(m.get("exercise_min") or 0 for m in db.metrics_between(first, last))
    return round(measured or sum(w.get("duration_min") or 0 for w in db.workouts_between(first, last)))


# --- koçun yaptıkları ve bildikleri ---------------------------------------------------------------------

def coach_did(today: date) -> list[dict]:
    """Koçun son değişiklikleri, yeniden eskiye. Pazar planının onlarca adımı tek satırda özetlenir."""
    rows, planned = [], set()
    for a in db.list_actions(120):
        if a["routine"] == "pazar":
            if a["payload"].get("week_of") in planned:
                continue
            planned.add(a["payload"].get("week_of"))
            text, icon = "Haftanı planladım: antrenman, menü ve alışveriş listesi", "cal"
        elif a["status"] == "undone" and a.get("undo_reason_code") == "linked":
            continue
        else:
            text, icon = cap(relative(a["summary"], today)), KIND_ICON.get(a["action_type"], "cal")
        rows.append({"id": a["id"], "text": text, "icon": ayarlar.ICON[icon], "undone": a["status"] == "undone",
                     "when": cap(takvim.day_phrase(a["ts"], today))})
        if len(rows) == DONE_ROWS:
            break
    return rows


def knows() -> list[dict]:
    """Zorlanan bölgeler ve uzun süreli hafızadakiler."""
    out = [{"label": f"{catalog.AREAS[a]} bölgeni zorlamaz", "icon": ayarlar.ICON["shield"]}
           for a in db.get_profile()["limitations"] or []]
    return (out + [{"label": r["label"], "icon": r["icon"]} for r in ayarlar.learned()])[-6:]
