"""Ana sayfanın yan kartları. Geniş ekranda çekirdeğin soluna ve sağına, dar ekranda altına dizilir.

start  "Başlarken": yeni kullanıcıya sırayla ne yapacağını gösterir (hedef, veri, ilk hafta, ilk antrenman)
next   sıradaki antrenman: günü, saati ve hareketleri
week   bu hafta: yapılan ve kalan kuvvet ve kardiyo günleri, antrenman ve hareket hedefi
menu   bugünün menüsü
done   koçun son yaptıkları (kendi kararıyla, sohbette ya da pazar planında)
knows  koçun kullanıcı hakkında bildikleri (uzun süreli hafıza)
"""
from datetime import date, timedelta

from .. import catalog, clock, db, memory
from ..agents import limits, training
from ..dashboard import DAY_NAMES, cap, relative
from ..services import actions, learning
from . import takvim

# ikonlar: 24x24, çizgi
ICON = {
    "pen": "M5 19l1.2-4.3 9.4-9.4a1.9 1.9 0 0 1 2.7 0l.4.4a1.9 1.9 0 0 1 0 2.7l-9.4 9.4zM13.6 7.2l3.2 3.2",
    "gauge": "M4.5 16.5a7.5 7.5 0 1 1 15 0M12 16.5l3.2-4.2",
    "cal": "M6.5 5.5h11a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2h-11a2 2 0 0 1-2-2v-10a2 2 0 0 1 2-2zM4.5 10h15M9 3.5v4M15 3.5v4",
    "dumb": "M7 7v10M17 7v10M4 9.5v5M20 9.5v5M7 12h10",
    "shield": "M12 3.5l7 2.8v5c0 4.3-2.9 7.6-7 9.2-4.1-1.6-7-4.9-7-9.2v-5zM9.2 12l2 2 3.8-4",
    "clock": "M12 7.5V12l3 2M12 20.5a8.5 8.5 0 1 1 0-17 8.5 8.5 0 0 1 0 17z",
    "bowl": "M4 11.5h16a8 8 0 0 1-16 0zM9.5 8c0-1.4 1-1.9 1-3.3M13.5 8c0-1.4 1-1.9 1-3.3",
}

START_DAYS = 5        # koç "normalini" bilmek için en az bu kadar günlük veri ister
DONE_ROWS = 30         # kartta ilk 5'i görünür, "Tümünü göster" hepsini açar
KIND_ICON = {"change_events": "dumb", "create_tasks": "bowl", "change_menu": "bowl", "log": "pen", "remember": "pen",
             "forget": "pen", "checkin": "gauge", "limitation": "shield"}         # diğerleri takvim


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
    """Haftanın yedi günü ve iki hedef. Günün halkası doluysa antrenman yapıldı, boşsa planlandı; rengi türünü
    gösterir (w kuvvet, k kardiyo). Yapılanlar antrenman kayıtlarından, planlananlar takvimden gelir."""
    monday = clock.monday_of(today)
    did, plan = {"w": set(), "k": set()}, {"w": {}, "k": {}}
    for w in db.workouts_between(monday.isoformat(), today.isoformat()):
        did["w" if w.get("sets") else "k"].add(w["date"])
    for e in events:
        if e["start"][:10] < (monday + timedelta(days=7)).isoformat() and e.get("intensity") != "iptal":
            kind = takvim.kind_of(e)
            if kind in plan:
                if not e["created_by_agent"]:                    # kullanıcının eklediği: türünü adından anlar
                    kind = "w" if training.template_of(e["title"]) else "k"
                plan[kind].setdefault(e["start"][:10], takvim.label(e["title"]))

    days, left, missed = [], [], []
    for i in range(7):
        d = monday + timedelta(days=i)
        iso, kind, state, tip = d.isoformat(), "", "", "Dinlenme günü"
        for k, word in (("w", "Kuvvet"), ("k", "Kardiyo")):
            if state:
                break
            if iso in did[k]:
                kind, state, tip = k, "done", f"{word} yapıldı"
            elif iso in plan[k] and d >= today:
                kind, state, tip = k, "plan", f"Planlanan: {plan[k][iso]}"
        if iso in plan["w"] and iso not in did["w"]:
            name = f"{plan['w'][iso]} ({'bugün' if d == today else clock.WEEKDAYS[i].lower()})"
            (left if d >= today else missed).append(name)
        days.append({"wd": DAY_NAMES[i], "n": d.day, "today": d == today, "k": kind, "state": state, "tip": tip})

    missed = missed[len(did["w"] - set(plan["w"])):]            # başka bir günde yapılan antrenman eksiği kapatır
    bars, before = [], active_minutes(monday - timedelta(days=7), monday - timedelta(days=1))
    if plan["w"]:
        sub = [f"Kalan: {', '.join(left)}"] if left else ["Bu haftanın kuvvet antrenmanları bitti"]
        sub += [f"Yapılmadı: {', '.join(missed)}"] if missed else []
        bars.append({"label": "Kuvvet antrenmanı", "now": len(did["w"]), "unit": "", "sub": ". ".join(sub),
                     "goal": len(did["w"]) + len(left) + len(missed)})
    now, goal = active_minutes(monday, today), training.aerobic_goal(db.get_profile(), before)
    bars.append({"label": "Haftalık hareket", "now": now, "goal": goal, "unit": "dk",
                 "sub": f"Hedefe {goal - now} dk kaldı" if now < goal else "Hedefe ulaştın"})
    return {"days": days, "bars": bars}


def active_minutes(first: date, last: date) -> int:
    """Saatin ölçtüğü egzersiz dakikası; saat yoksa yazılan antrenmanların süresi."""
    first, last = first.isoformat(), last.isoformat()
    measured = sum(m.get("exercise_min") or 0 for m in db.metrics_between(first, last))
    return round(measured or sum(w.get("duration_min") or 0 for w in db.workouts_between(first, last)))


# --- koçun yaptıkları ve bildikleri ---------------------------------------------------------------------

def coach_did(today: date) -> list[dict]:
    """Koçun yaptığı her iş, yeniden eskiye: takvim ve menü değişiklikleri, yazdığı kayıtlar, aklında tuttukları.
    Pazar planının onlarca adımı tek satırdır; ondan yalnız kullanıcının geri aldıkları ayrıca görünür."""
    rows, planned = [], set()
    for a in db.list_actions(300):
        undone, week = a["status"] == "undone", a["payload"].get("week_of")
        if a["undo_reason_code"] == "replan" or (a["undo_reason_code"] == "linked" and a["routine"] == "pazar"):
            continue
        row = {"id": a["id"], "text": cap(relative(a["summary"], today)), "undone": undone, "note": actions.note(a),
               "canUndo": actions.can_undo(a), "icon": ICON[KIND_ICON.get(a["action_type"], "cal")],
               "when": cap(takvim.day_phrase(a["ts"], today))}
        if a["routine"] == "pazar" and not undone:
            if week in planned:
                continue
            planned.add(week)
            row.update(text="Haftanı planladım: antrenman, menü ve alışveriş listesi", icon=ICON["cal"], note="",
                       canUndo=False)
        rows.append(row)
        if len(rows) == DONE_ROWS:
            break
    return rows


SLOT_WORD = {"morning": "Sabah", "afternoon": "Öğleden sonra", "evening": "Akşam"}
RULE_ICON = {"earliest_hour": "clock", "latest_start_hour": "clock", "avoid_slot": "clock", "avoid_weekday": "cal",
             "exclude_food": "bowl", "exclude_exercise": "dumb", "readiness_offset": "gauge"}


def rule_label(r: dict) -> str:
    """Kuralın kısa adı ("Brokoli yok", "Akşam antrenman yok"); uzun açıklaması r['text']."""
    p, kind = r["params"], r["rule_type"]
    if kind == "avoid_slot":
        slot = SLOT_WORD[p["slot"]]
        return f"{slot if p.get('weekday') is None else clock.WEEKDAYS[p['weekday']] + ' ' + slot.lower()} antrenman yok"
    if kind == "avoid_weekday":
        return f"{clock.WEEKDAYS[p['weekday']]} antrenman yok"
    if kind == "earliest_hour":
        return f"En erken saat {p['hour']:02d}:00"
    if kind == "latest_start_hour":
        return f"En geç başlama {p['hour']:02d}:00"
    if kind == "exclude_food":
        return f"{cap(p['food'])} yok"
    if kind == "exclude_exercise":
        return f"{cap(p['exercise'])} yok"
    if kind == "readiness_offset":
        return f"Hazırlık eşiği {abs(p['delta'])} puan düşük"
    return r["text"]


def knows() -> list[dict]:
    """Koçun kullanıcı hakkında bildikleri: zorlanan bölgeler, geri almalardan öğrendiği kurallar ve kullanıcının
    sohbette söyledikleri. Kartta her birinin yanında "unut" düğmesi vardır (forget)."""
    areas = [{"id": f"bolge:{a}", "label": f"{catalog.AREAS[a]} bölgeni zorlamaz", "icon": ICON["shield"]}
             for a in db.get_profile()["limitations"] or []]
    rules = [{"id": r["id"], "label": rule_label(r), "icon": ICON[RULE_ICON.get(r["rule_type"], "clock")]}
             for r in learning.rules()]
    facts = [{"id": m["id"], "label": m["text"].rstrip("."), "icon": ICON["pen"]} for m in memory.recall("bilgi")]
    return areas + rules + facts


def forget(key: str) -> bool:
    """Karttaki "unut" düğmesi: zorlanan bölgeyi profilden, diğerlerini uzun süreli hafızadan siler."""
    if not key.startswith("bolge:"):
        return memory.forget(key)
    area, areas = key.removeprefix("bolge:"), db.get_profile()["limitations"] or []
    if area not in areas:
        return False
    limits.healed(area)
    return True
