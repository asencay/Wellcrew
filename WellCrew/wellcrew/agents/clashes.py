"""Çakışmalar: kullanıcının dersi ya da randevusu, koçun o saate koyduğu antrenmanın üstüne gelirse ne olur?

find     hangi antrenmanlar kullanıcının bir etkinliğiyle çakışıyor
better   o antrenman için yeni saat: aynı günde tercih edilen saate en yakın boşluk, gün doluysa haftanın başka günü
move     antrenmanı oraya taşır; "Koçun yaptıkları"nda görünür ve geri alınabilir

Takvim sayfası (kullanıcı etkinlik ekleyince), sabah kontrolü (Google Takvim'den gelenler) ve sohbet ("dersimle çakışan
antrenmanım var mı?") bunları kullanır. Kullanıcı "kendiliğinden değiştirsin" ayarını kapattıysa ya da taşımayı geri
aldıysa koç bir daha kendisi taşımaz; takvim çakışmayı gösterir ve yeni saati önerir.
"""
from datetime import date, timedelta

from .. import clock, db
from ..clock import nice_time
from ..services import learning
from .calendar_agent import CalendarAgent, acts_alone, is_workout, minutes_of, name_of

AHEAD_DAYS = 13            # sohbette sorulunca bugünden kaç gün sonrasına kadar bakılır


def find(events: list[dict]) -> list[dict]:
    """Henüz başlamamış çakışan antrenmanlar; "clash" alanında çakıştığı etkinliğin adı yazar."""
    now = f"{clock.now():%Y-%m-%dT%H:%M}"
    theirs = [e for e in events if not e["created_by_agent"] and e["kind"] != "allday" and e["intensity"] != "iptal"]
    out = []
    for w in events:
        other = next((e for e in theirs if e["start"] < w["end"] and w["start"] < e["end"]), None)
        if other and is_workout(w) and w["start"] > now:
            out.append({**w, "clash": other["title"]})
    return out


def better(calendar: CalendarAgent, workout: dict) -> str | None:
    """Antrenmanın yeni başlangıç saati. Başka güne giderse o günde kuvvet antrenmanı olmaz; yanındaki günler de boşsa
    önce o gün seçilir (kaslar dinlensin). Bu hafta uygun saat yoksa None."""
    rules, hour = learning.constraints(), int(db.get_profile()["preferred_hour"])
    day, minutes = date.fromisoformat(workout["start"][:10]), minutes_of(workout)
    today_ok = {**rules, "avoid_weekdays": rules["avoid_weekdays"] - {day.weekday()}}       # o güne zaten konmuştu
    slot = calendar.find_slot(day, minutes, today_ok, hour, skip=workout["id"])
    if slot:
        return slot
    week = [clock.monday_of(day) + timedelta(days=i) for i in range(7)]
    strength = {date.fromisoformat(e["start"][:10]) for e in calendar.training_events(str(week[0]), str(week[-1]))
                if e["kind"] == "training" and e["id"] != workout["id"]} if workout["kind"] == "training" else set()
    days = [d for d in week if d != day and d >= clock.today() and d not in strength]
    days.sort(key=lambda d: (len({d - timedelta(days=1), d + timedelta(days=1)} & strength), abs((d - day).days)))
    return next(filter(None, (calendar.find_slot(d, minutes, rules, hour) for d in days)), None)


def move(calendar: CalendarAgent, workout: dict, start: str) -> tuple[int, str]:
    """Antrenmanı taşır. Dönen: (eylem numarası, yaptığı iş)."""
    summary = f"{name_of(workout)} antrenmanını {nice_time(start)} saatine taşıdım"
    why = f"Takvimindeki \"{workout['clash']}\" ile çakışıyordu."
    return calendar.move(workout, start, summary, why, {"clash": workout["clash"], "memory_note": why}), summary


def refused(event_id: str) -> bool:
    """Kullanıcı bu antrenmanın çakışma yüzünden taşınmasını geri aldı mı?"""
    return any(a["status"] == "undone" and a["payload"].get("clash") and a["payload"]["event_id"] == event_id
               for a in db.list_actions(300))


def solve(tb, day: str) -> list[str]:
    """Kullanıcı o güne etkinlik ekledi ya da etkinliğini değiştirdi: çakışan antrenmanları taşır, yaptıklarını döner."""
    calendar, done = CalendarAgent(tb, "takvim", clock.today().isoformat()), []
    if acts_alone():
        for workout in find(calendar.events(day, day)):
            start = None if refused(workout["id"]) else better(calendar, workout)
            if start:
                done.append(move(calendar, workout, start)[1])
    return done


def answer(tb, today: date) -> str:
    """Sohbette "derslerimle çakışan antrenmanım var mı?" sorusunun cevabı."""
    calendar = CalendarAgent(tb, "sohbet", today.isoformat())
    lines = []
    for w in find(calendar.events(str(today), str(today + timedelta(days=AHEAD_DAYS)))):
        start = better(calendar, w)
        lines.append(f"- {nice_time(w['start'])}: {name_of(w)}, \"{w['clash']}\" ile çakışıyor. "
                     + (f"{nice_time(start)} boş." if start else "Bu hafta başka boş saat yok."))
    if not lines:
        return "Hayır, önümüzdeki iki haftada antrenmanlarınla çakışan bir etkinliğin yok."
    return "\n".join(["Evet, çakışma var:", *lines, "Boş saate taşımamı ister misin?"])
