"""Takvim ajanı: antrenmanları takvime yerleştirir, taşır, hafif haftaya çevirir, alışveriş listesi yazar.

Takvimle sadece Takvim MCP sunucusunun araçları üzerinden konuşur. Yaptığı her değişikliği
eylem kaydına (actions tablosu) geri alınabilecek şekilde yazar.
Öğrenilmiş kurallara uyar: kaçınılan günler, kaçınılan saat dilimleri, en erken ve en geç saat.
"""
from datetime import date, datetime, timedelta

from .. import db
from ..clock import nice_date, nice_time
from .training import DAY_PATTERNS

AGENT = "Takvim ajanı"
PREFIX = "WellCrew · "


def _end(start: str, minutes: int) -> str:
    return (datetime.fromisoformat(start) + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M")


def minutes_of(ev) -> int:
    """Etkinliğin süresi (dakika)."""
    return int((datetime.fromisoformat(ev["end"]) - datetime.fromisoformat(ev["start"])).total_seconds() // 60)


def name_of(ev) -> str:
    """Antrenmanın cümlede geçen adı: "WellCrew · Kuvvet antrenmanı" -> "Kuvvet" ("... antrenmanını taşıdım")."""
    return ev["title"].replace(PREFIX, "").removesuffix(" antrenmanı")


def is_workout(ev) -> bool:
    """Koçun takvime koyduğu, iptal edilmemiş antrenman ya da yürüyüş mü? Ajanlar yalnız bunları değiştirir."""
    return ev["created_by_agent"] and ev["kind"] in ("training", "cardio", "light") and ev["intensity"] != "iptal"


def acts_alone() -> bool:
    """Koç takvimi kendiliğinden değiştirebilir mi? Kullanıcı Ayarlar > Profil'den kapatırsa koç yalnız önerir."""
    return db.get_setting("acts_alone", True)


class CalendarAgent:
    def __init__(self, toolbox, routine: str, week_of: str):
        self.tb = toolbox
        self.routine = routine
        self.week_of = week_of          # eylemin ait olduğu gün (haftalık geri alma oranı için)

    # --- bakma ---
    def events(self, start: str, end: str) -> list[dict]:
        return self.tb.call("calendar", "list_events", start=start, end=end)["events"]

    def training_events(self, start: str, end: str) -> list[dict]:
        return [e for e in self.events(start, end) if is_workout(e)]

    def free_slots(self, day: date, minutes: int, cons: dict, preferred_hour: int | None, skip: str = "") -> list[str]:
        """O günün boş başlangıç saatleri, tercih edilen saate yakın olan önce. Öğrenilmiş kurallara uyar.
        skip: yeri boş sayılacak etkinlik (saati değişecek antrenmanın kendisi)."""
        if day.weekday() in cons["avoid_weekdays"]:
            return []
        avoid = cons["avoid_slots"] | {slot for weekday, slot in cons["avoid_day_slots"] if weekday == day.weekday()}
        return self.tb.call("calendar", "free_slots", day=day.isoformat(), minutes=minutes,
                            earliest_hour=cons["earliest_hour"], latest_start_hour=cons["latest_start_hour"],
                            avoid_slots=sorted(avoid), preferred_hour=preferred_hour, skip_event=skip)["slots"]

    def find_slot(self, day: date, minutes: int, cons: dict, preferred_hour: int | None, skip: str = "") -> str | None:
        return next(iter(self.free_slots(day, minutes, cons, preferred_hour, skip)), None)

    # --- değiştirme (her biri bir eylem kaydı) ---
    def create(self, title, start, minutes, kind, intensity, details, summary, reason, extra=None):
        ev = self.tb.call("calendar", "create_event", title=PREFIX + title, start=start, end=_end(start, minutes),
                          kind=kind, intensity=intensity, details=details)["event"]
        aid = db.log_action(self.routine, AGENT, "create_event", summary, reason,
                            {"event": ev, "week_of": self.week_of, **(extra or {})})
        return aid, ev

    def move(self, ev, new_start, summary, reason, extra=None):
        new_end = _end(new_start, minutes_of(ev))
        self.tb.call("calendar", "move_event", event_id=ev["id"], new_start=new_start, new_end=new_end)
        return db.log_action(self.routine, AGENT, "move_event", summary, reason,
                             {"event_id": ev["id"], "title": ev["title"], "old_start": ev["start"], "old_end": ev["end"],
                              "new_start": new_start, "new_end": new_end, "week_of": self.week_of, **(extra or {})})

    def change_many(self, changes: list[tuple[dict, dict]], summary, reason, **extra):
        """changes: [(etkinlik, yeni alanlar)]. Hepsi tek eylem olarak kaydedilir (tek tıkla geri alınır)."""
        log = []
        for ev, fields in changes:
            old = {k: ev[k] for k in fields}
            self.tb.call("calendar", "update_event", event_id=ev["id"], **fields)
            log.append({"event_id": ev["id"], "old": old, "new": fields})
        return db.log_action(self.routine, AGENT, "change_events", summary, reason,
                             {"changes": log, "week_of": self.week_of, **extra})

    def create_tasks(self, list_title, items, summary, reason):
        r = self.tb.call("calendar", "create_task_list", list_title=list_title, items=items)
        return db.log_action(self.routine, AGENT, "create_tasks", summary, reason,
                             {"batch_id": r["batch_id"], "list_title": list_title, "count": r["count"],
                              "week_of": self.week_of})

    # --- haftayı yerleştirme ---
    def schedule_week(self, week_start: date, plan: dict, cons: dict, preferred_hour: int, today: date):
        """Antrenmanları güne ve saate yerleştirir. Dönen: (yerleşenler, eylem id'leri, yerleşemeyenler)."""
        strength = [s for s in plan["sessions"] if s["kind"] == "training"]
        cardio = [s for s in plan["sessions"] if s["kind"] == "cardio"]
        days = [week_start + timedelta(days=i) for i in range(7)]
        usable = [i for i in range(7) if i not in cons["avoid_weekdays"] and days[i] >= today]
        pattern = DAY_PATTERNS[len(strength)] if strength else []
        placed, action_ids, unplaced, used_days = [], [], [], set()

        def candidates(wanted):
            free = [i for i in usable if i not in used_days]
            return sorted(free, key=lambda i: (abs(i - wanted), i))

        for session, wanted in zip(strength, pattern):
            for i in candidates(wanted):
                start = self.find_slot(days[i], session["minutes"], cons, preferred_hour)
                if start:
                    used_days.add(i)
                    reason = (f"{session['title']} için {nice_date(days[i])} günü uygun boş saat "
                              f"{start[11:16]}; tercih ettiğin saat {preferred_hour}:00.")
                    aid, ev = self.create(session["title"], start, session["minutes"], "training",
                                          "normal", {"exercises": session["exercises"], "heavy": session["heavy"],
                                                     "key": session["key"]},
                                          f"{session['title']} antrenmanını {nice_time(start)} saatine koydum", reason)
                    session["day_index"], session["start"], session["event_id"] = i, start, ev["id"]
                    placed.append(session)
                    action_ids.append(aid)
                    break
            else:
                unplaced.append(session)

        cardio_used = set()
        for session in cardio:
            # önce antrenmansız günler, sonra antrenman günleri (aynı gün farklı saat)
            order = ([i for i in usable if i not in used_days and i not in cardio_used]
                     + [i for i in usable if i in used_days and i not in cardio_used])
            for i in order:
                start = self.find_slot(days[i], session["minutes"], cons, preferred_hour)
                if start:
                    cardio_used.add(i)
                    session["day_index"], session["start"] = i, start
                    aid, ev = self.create(session["title"], start, session["minutes"], "cardio", "orta",
                                          {"exercises": session["exercises"]},
                                          f"{session['minutes']} dakikalık yürüyüşü {nice_time(start)} saatine koydum",
                                          "DSÖ haftada en az 150 dakika orta şiddette aerobik aktivite öneriyor.")
                    session["event_id"] = ev["id"]
                    placed.append(session)
                    action_ids.append(aid)
                    break
            else:
                unplaced.append(session)
        return placed, action_ids, unplaced
