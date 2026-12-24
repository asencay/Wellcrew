"""Takvim sayfasının verisi (Canlı arayüz): haftanın saatli takvimi, seçilen günün programı ve menüsü, koçun bu hafta
yaptığı değişiklikler (taşıma, hafifletme, ekleme).

Çizim yapmaz: konumlar (piksel), kısa Türkçe metinler ve renk türleri JSON olarak tarayıcıya gider; çizimi ve
hareketleri static/takvim.js yapar. Takvim, takvim aracından (MCP) okunur: Google Takvim'e bağlıysa oradan gelir.

Takvimdeki renk türleri: w antrenman, k yürüyüş ve hafif seans, c kullanıcının kendi etkinliği (ders, randevu),
a koçun işi (ör. yemek hazırlığı), g koçun taşıdığı antrenmanın eski yeri (kesikli).
"""
from datetime import date, datetime, timedelta

from .. import clock, db
from ..catalog import HOW, MEAL_SLOTS
from ..clock import MONTHS, WEEKDAYS
from ..metrics import fmt
from .. import dashboard as dash
from ..dashboard import cap
from ..agents import clashes
from ..agents.calendar_agent import CalendarAgent
from ..services import actions
from ..services.calendar import manual
from . import antrenman, views

PX = 0.8                    # dakika başına piksel: 1 saat 48 piksel
DAY_FROM, DAY_TO = 8, 22    # takvim en az 08:00-22:00 arasını gösterir; daha erken ya da geç etkinlik varsa genişler
KIND = {"training": "w", "cardio": "k", "light": "k", "mealprep": "a"}
LEGEND = {"w": "Antrenman", "k": "Yürüyüş ve hafif seans", "c": "Senin etkinliğin", "a": "Koçun işi",
          "g": "Taşınan antrenmanın eski saati"}
SLOTS = ["breakfast", "lunch", "snack", "dinner"]           # günün sırasıyla
DAY_SHORT = dash.DAY_NAMES                                  # Pzt, Sal, ...


# --- küçük yardımcılar ----------------------------------------------------------------------------

def minutes(ts: str) -> int:
    """'2026-12-15T18:30' -> 1110 (gece yarısından beri dakika)"""
    return int(ts[11:13]) * 60 + int(ts[14:16])


def length(ev: dict) -> int:
    """Etkinliğin süresi (dakika)."""
    return round((datetime.fromisoformat(ev["end"]) - datetime.fromisoformat(ev["start"])).total_seconds() / 60)


def full_title(title: str) -> str:
    """'WellCrew · Hafif seans: yürüyüş ve esneme' -> 'Hafif seans: yürüyüş ve esneme'"""
    return title.split("WellCrew ·", 1)[-1].strip()


def label(title: str) -> str:
    """Takvim kutusundaki kısa ad: 'Hafif seans', 'Tempolu yürüyüş' (dar kutuda uzun ad okunmuyor)."""
    return full_title(title).split(":", 1)[0].split(" ya da ")[0].strip()


def kind_of(ev: dict) -> str:
    if ev["created_by_agent"]:
        return KIND.get(ev["kind"], "a")
    return "w" if manual(ev) and ev["kind"] == "training" else "c"


def week_title(monday: date) -> str:
    """'14–20 Aralık' ya da ay değişiyorsa '28 Aralık – 3 Ocak'"""
    sunday = monday + timedelta(days=6)
    if monday.month == sunday.month:
        return f"{monday.day}–{sunday.day} {MONTHS[sunday.month - 1]}"
    return f"{monday.day} {MONTHS[monday.month - 1]} – {sunday.day} {MONTHS[sunday.month - 1]}"


def day_phrase(ts: str, today: date) -> str:
    """'2026-12-16T16:30' -> 'yarın 16:30', 'dün 18:00', 'Perşembe 18:00' ya da '22 Aralık 18:00'"""
    d = date.fromisoformat(ts[:10])
    diff = (d - today).days
    word = ({0: "bugün", 1: "yarın", -1: "dün"}.get(diff)
            or (WEEKDAYS[d.weekday()] if clock.monday_of(d) == clock.monday_of(today) else views.long_date(d)))
    return f"{word} {ts[11:16]}"


def de_phrase(ts: str, today: date) -> str:
    """day_phrase'in bulunma ekli hâli: "yarın 16:30'da" """
    word, hhmm = day_phrase(ts, today).rsplit(" ", 1)
    return f"{word} {views.de(hhmm)}"


def first_sentence(text: str) -> str:
    """Koçun gerekçesinin ilk cümlesi: 'Hazırlık skorun düşük (27/100).'"""
    text = (text or "").strip()
    for i, ch in enumerate(text):
        if ch in ".!?" and (i + 1 == len(text) or text[i + 1] == " ") and not text[max(0, i - 1)].isdigit():
            return text[:i + 1]
    return text


# --- koçun bu haftaki değişiklikleri ----------------------------------------------------------------

def week_changes(monday: date) -> tuple[list[dict], dict[str, str], int]:
    """Bu haftaya dokunan değişiklikler: (taşımalar, {etkinlik kimliği: "Koç" rozeti nedeni}, hafifletilen sayısı).
    Taşımalarda her etkinliğin en yeni kaydı alınır (geri alınmış olabilir). Pazar planının eklediği etkinlikler
    rozet almaz: onlar haftanın normal planı. Sabah kontrolünün, sohbetin ya da güvenlik denetçisinin yaptığı
    değişiklikler "Koç" rozetiyle görünür."""
    first, last = monday.isoformat(), (monday + timedelta(days=6)).isoformat()
    moves, seen, badge, lightened = [], set(), {}, 0
    for a in db.list_actions(300):                       # en yeniden eskiye
        p, kind = a["payload"], a["action_type"]
        if kind == "move_event" and "old_start" in p:
            if p["event_id"] in seen:
                continue
            a = actions.current(a) if a["status"] == "done" else a       # kullanıcı sonra saatini değiştirmiş olabilir
            p = a["payload"]
            if first <= p["old_start"][:10] <= last or first <= p["new_start"][:10] <= last:
                seen.add(p["event_id"])
                if a["status"] == "done" and p["old_start"] == p["new_start"]:       # kullanıcı eski saatine geri almış
                    continue
                moves.append(a)
                if a["status"] == "done":
                    badge[p["event_id"]] = "moved"
        elif a["status"] != "done" or a["routine"] == "pazar":
            continue
        elif kind == "create_event" and first <= p["event"]["start"][:10] <= last:
            badge.setdefault(p["event"]["id"], "added")
        elif kind == "change_events":
            for c in p.get("changes", []):
                badge.setdefault(c["event_id"], "changed")
                if c.get("new", {}).get("intensity") == "hafif":
                    lightened += 1
    return moves, badge, lightened


def move_card(a: dict, today: date, days: list[date]) -> dict:
    """Yan karttaki taşıma kartı: neyin nereye taşındığı, kısa gerekçe ve 'Geri al'."""
    p = a["payload"]
    col = {d.isoformat(): i for i, d in enumerate(days)}
    name = label(p["title"])
    return {"actionId": a["id"], "eventId": p["event_id"], "state": a["status"],
            "from": col.get(p["old_start"][:10]), "to": col.get(p["new_start"][:10]),
            "title": f"{name} {de_phrase(p['new_start'], today)}",
            "sub": f"Eski saati {day_phrase(p['old_start'], today)}. {first_sentence(a['reason'])}".strip(),
            "undoneTitle": f"{name} yine {de_phrase(p['old_start'], today)}",
            "undoneSub": "Sen geri aldın; koç bunu not etti."}


def clash_card(w: dict, tb, today: date) -> dict:
    """Yan karttaki çakışma kartı: hangi antrenman neyle çakışıyor ve koçun önerdiği boş saat."""
    start = clashes.better(CalendarAgent(tb, "takvim", today.isoformat()), w)
    return {"id": w["id"], "title": f"{label(w['title'])}, \"{w['clash']}\" ile çakışıyor", "free": bool(start),
            "sub": f"{cap(day_phrase(start, today))} boş." if start else "Bu hafta başka boş saat yok."}


# --- günün listesi ------------------------------------------------------------------------------------

def exercises(ev: dict, sessions: dict) -> list[dict]:
    """Antrenmanın hareketleri: '3×8', 'Squat', '80 kg' (koçun notu üstüne gelince görünür). Yeni başlayana
    hareketin tek cümlelik tarifi de gider."""
    beginner = db.get_profile()["level"] == "yeni"
    xs = (ev.get("details") or {}).get("exercises") or (sessions.get(ev["id"]) or {}).get("exercises") or []
    out = []
    for x in xs:
        if x.get("sets"):
            dose = f"{x['sets']}×{x['reps']}" + (" sn" if x.get("unit") == "saniye" else "")
        else:
            dose = ""
        kg = f"{x['weight_kg']:g}".replace(".", ",") + " kg" if x.get("weight_kg") else ""
        out.append({"dose": dose, "name": cap(x["name"]), "kg": kg, "note": x.get("note", ""),
                    "how": HOW.get(x["name"], "") if beginner else ""})
    return out


def day_menu(plan: dict | None, day: str) -> dict | None:
    """Planın o günkü menüsü: öğünler günün sırasıyla ve günün toplamı."""
    menu = next((m for m in ((plan or {}).get("nutrition") or {}).get("menu", []) if m["date"] == day), None)
    if not menu:
        return None
    meals = [{"slot": MEAL_SLOTS[s], "dish": menu["meals"][s]["dish"]} for s in SLOTS if s in menu["meals"]]
    return {"total": f"{fmt(menu['kcal'])} kcal · {fmt(menu['protein_g'])} g protein", "meals": meals}


# --- sayfanın bütünü -----------------------------------------------------------------------------------

def takvim(tb, week: int = 0) -> dict:
    """week: 0 bu hafta, 1 gelecek hafta."""
    today = clock.today()
    monday = clock.monday_of(today) + timedelta(days=7 * week)
    days = [monday + timedelta(days=i) for i in range(7)]
    isos = [d.isoformat() for d in days]
    events = [e for e in tb.call("calendar", "list_events", start=isos[0], end=isos[-1])["events"]
              if e["start"][:10] in isos]
    plan = db.get_plan(monday.isoformat())
    sessions = {s.get("event_id"): s for s in ((plan or {}).get("training") or {}).get("sessions", [])}
    moves, badge, lightened = week_changes(monday)
    in_week = {e["id"] for e in events}
    live = [a for a in moves if a["status"] == "done" and a["payload"]["event_id"] in in_week]
    ghosts = [a["payload"] for a in live if a["payload"]["old_start"][:10] in isos]
    clash = {w["id"]: w for w in clashes.find(events)}

    # Görünen saat aralığı: en az 08-22; daha erken ya da geç bir etkinlik varsa genişler
    spans = [(minutes(e["start"]), minutes(e["end"]) if e["end"][:10] == e["start"][:10] else 1440) for e in events]
    spans += [(minutes(g["old_start"]), minutes(g["old_end"])) for g in ghosts]
    h0 = min([DAY_FROM] + [s // 60 for s, _ in spans])
    h1 = max([DAY_TO] + [-(-e // 60) for _, e in spans])
    height = (h1 - h0) * 60 * PX
    labels = [{"t": f"{h:02d}", "top": round((h - h0) * 60 * PX - (6 if h == h1 else 0), 1)}
              for h in range(h0, h1 + 1)]

    def top(m):
        return round((m - h0 * 60) * PX, 1)

    cards = [move_card(a, today, days) for a in moves if a["payload"]["event_id"] in in_week]
    out_days = []
    for i, d in enumerate(days):
        iso = isos[i]
        todays = sorted((e for e in events if e["start"][:10] == iso), key=lambda e: e["start"])
        day_spans = [(minutes(e["start"]), minutes(e["end"]) if e["end"][:10] == iso else 1440) for e in todays]
        blocks, rows = [], []
        for e, (s, t), (lane, n) in zip(todays, day_spans, dash.lanes([(a / 60, b / 60) for a, b in day_spans])):
            k, dur = kind_of(e), t - s
            mv = next((a["payload"] for a in live if a["payload"]["event_id"] == e["id"]), None)
            frm = None
            if mv and mv["old_start"][:10] in isos:
                frm = {"col": isos.index(mv["old_start"][:10]), "top": top(minutes(mv["old_start"]))}
            cancelled = e.get("intensity") == "iptal"
            blocks.append({"id": e["id"], "k": k, "full": full_title(e["title"]),
                           "title": label(e["title"]) if e["created_by_agent"] else e["title"],
                           "time": f"{e['start'][11:16]}–{e['end'][11:16]}" if k == "c"
                           else f"{e['start'][11:16]}, {dur} dk",
                           "top": top(s), "h": max(round(dur * PX, 1), 16), "lane": lane, "n": n, "sm": dur < 45,
                           "badge": e["id"] in badge, "move": frm, "x": cancelled, "clash": e["id"] in clash})
            rows.append({"id": e["id"], "time": e["start"][11:16], "k": k,
                         "title": full_title(e["title"]) + ("" if k == "c" else f", {dur} dk"),
                         "tag": "Çakışıyor" if e["id"] in clash else "Koç" if e["id"] in badge else "", "x": cancelled,
                         "clash": e["id"] in clash,
                         "edit": {"date": iso, "time": e["start"][11:16], "min": length(e),
                                  "title": full_title(e["title"]), "note": (e.get("details") or {}).get("note", ""),
                                  "own": not e["created_by_agent"], "del": antrenman.deletable(e)},
                         "ex": exercises(e, sessions) if k in ("w", "k") and e["created_by_agent"] else []})
        gh = []
        for g in ghosts:
            if g["old_start"][:10] != iso:
                continue
            s, t = minutes(g["old_start"]), minutes(g["old_end"])
            covered = any(a < s + 20 and b > s for a, b in day_spans)      # eski yerin başında başka bir etkinlik var
            gh.append({"id": "g-" + g["event_id"], "title": label(g["title"]), "top": top(s),
                       "h": max(round((t - s) * PX, 1), 16), "low": covered})
        out_days.append({"date": iso, "wd": DAY_SHORT[i], "n": d.day, "full": f"{WEEKDAYS[i]}, {d.day} {MONTHS[d.month - 1]}",
                         "today": d == today, "past": d < today, "ev": blocks, "ghosts": gh, "rows": rows,
                         "menu": day_menu(plan, iso),
                         "clash": [clash_card(clash[e["id"]], tb, today) for e in todays if e["id"] in clash],
                         "cards": [j for j, c in enumerate(cards) if i in (c["from"], c["to"])]})

    now = None
    if week == 0:
        n_min = clock.now().hour * 60 + clock.now().minute
        if h0 * 60 <= n_min <= h1 * 60:
            now = {"col": today.weekday(), "top": top(n_min)}

    n_moved = len(live)
    parts = ([f"{n_moved} antrenmanı taşıdı"] if n_moved else []) + ([f"{lightened} antrenmanı hafifletti"]
                                                                       if lightened else [])
    coach_kinds = [b["k"] for d in out_days for b in d["ev"] if b["k"] in ("w", "k")]
    if parts:
        sub = "Koç bu hafta " + " ve ".join(parts) + "."
    elif plan:
        n_w, n_k = coach_kinds.count("w"), coach_kinds.count("k")
        sub = (f"{n_w} antrenman ve {n_k} yürüyüş planlı; değişiklik yok." if n_k
               else f"{n_w} antrenman planlı; değişiklik yok.")
    elif week == 1:
        sub = "Koç gelecek haftayı pazar akşamı planlar."
    else:
        sub = "Bu hafta için koçun planı yok."
    if clash:
        sub += f" Etkinliklerinle çakışan antrenman: {len(clash)}."
    kinds = {b["k"] for d in out_days for b in d["ev"]} | ({"g"} if ghosts else set())
    return {"today": today.isoformat(), "week": week, "title": week_title(monday),
            "sub": sub, "height": round(height, 1), "from": h0 * 60, "px": PX, "labels": labels, "days": out_days,
            "now": now, "cards": cards,
            "legend": [{"k": k, "label": LEGEND[k]} for k in LEGEND if k in kinds],
            "plan": bool(plan), "canPlan": week == 1 and not plan,
            "reasons": [{"code": c, "label": lab} for c, lab in views.UNDO_REASONS],
            "sport": antrenman.view(today) if week == 0 else None}
