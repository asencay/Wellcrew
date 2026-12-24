"""Sabah kontrolü grafı: ajanlar kullanıcı bir şey demeden çalışır ve takvimi kendileri değiştirir.

measure (Toparlanma ajanı) -> decide (Baş Koç) -> act (Takvim ajanı) -> check (Güvenlik denetçisi) -> notify (Baş Koç)

Adımlar bir zincir (chaining), ajanlar ortak durum (state) üzerinden birlikte çalışır (coordination).
Yapılan her değişiklik eylem kaydına yazılır ve tek tıkla geri alınır (services/actions.py).
"""
import operator
from datetime import date, timedelta
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph

from .. import clock, config, db
from ..clock import nice_date, nice_time
from ..scheduler import MORNING_HOUR
from ..services import actions, learning
from . import clashes, recovery, training
from .calendar_agent import CalendarAgent, acts_alone, minutes_of, name_of
from .checks import capitalize, direction_slip, say


class MorningState(TypedDict, total=False):
    day: str
    cons: dict
    readiness: dict
    streak: int
    ops: list
    action_ids: Annotated[list, operator.add]
    done: Annotated[list, operator.add]
    tips: Annotated[list, operator.add]       # yapılmayıp önerilen değişiklikler (acts_alone kapalıyken)
    warnings: Annotated[list, operator.add]
    trace: Annotated[list, operator.add]
    notification: str


TIPS_NOTE = "Kendiliğimden değiştirmemi kapattığın için takvimine dokunmadım."


def _heavy(ev) -> bool:
    return ev["kind"] == "training" and ev["intensity"] == "normal" and ev["details"].get("heavy", False)


class CalendarWork:
    """Takvim ajanının sabah yapabildiği dört iş: haftayı hafifletmek, ağır antrenmanı taşımak, kaçırılan antrenmanı
    yeniden koymak, dersle çakışan antrenmanı taşımak. acts_alone kapalıysa takvime dokunmaz; yapacağı değişikliği
    öneri olarak yazar."""

    def __init__(self, tb, state):
        self.day = date.fromisoformat(state["day"])
        self.week_end = clock.monday_of(self.day) + timedelta(days=6)
        self.readiness, self.streak = state["readiness"], state["streak"]
        self.why = " ".join(self.readiness["explain"])
        self.rules = {k: set(v) if isinstance(v, list) else v for k, v in state["cons"].items()}   # öğrenilen kurallar
        self.hour = int(tb.call("health", "get_profile").get("preferred_hour", 18))
        self.calendar = CalendarAgent(tb, "sabah", state["day"])
        self.on = acts_alone()
        self.ids, self.done, self.tips, self.warnings = [], [], [], []

    def workouts(self, first: date, last: date) -> list[dict]:
        return [e for e in self.calendar.training_events(first.isoformat(), last.isoformat()) if e["kind"] == "training"]

    def free_day(self, start: date, minutes: int) -> str | None:
        """Bu hafta kuvvet antrenmanı olmayan ilk günün boş saati (yürüyüş olan gün de olur)."""
        day = start
        while day <= self.week_end:
            slot = None if self.workouts(day, day) else self.calendar.find_slot(day, minutes, self.rules, self.hour)
            if slot:
                return slot
            day += timedelta(days=1)
        return None

    def remembered(self, target: str) -> str:
        """Öğrenilmiş kural yüzünden atlanan günler: "Cumartesi istemediğini hatırladım." """
        between = (self.day.weekday() + i for i in range(1, (date.fromisoformat(target[:10]) - self.day).days))
        days = [clock.WEEKDAYS[d % 7] for d in between if d % 7 in self.rules["avoid_weekdays"]]
        return f"{' ve '.join(days)} istemediğini hatırladım." if days else ""

    def deload(self, _event=None):
        """Üst üste düşük günler: haftanın kalan bütün antrenmanları hafifler."""
        events = [e for e in self.workouts(self.day, self.week_end) if e["intensity"] == "normal"]
        if events and not self.on:
            self.tips.append(f"haftanın kalan {len(events)} antrenmanını hafif yapmanı öneririm")
        elif events:
            self.ids.append(self.calendar.change_many(
                [(e, lighter(e)) for e in events],
                f"Haftanın kalan {len(events)} antrenmanını hafif haftaya çevirdim (set 3'ten 2'ye, ağırlık %10 az)",
                f"Üst üste {self.streak} gün hazırlık düşük. {self.why}"))
            self.done.append(f"haftanın kalan {len(events)} antrenmanını hafifleştirdim")
        if self.on:
            db.set_setting("deload_week", clock.monday_of(self.day).isoformat())

    def move_heavy(self, event):
        """Düşük hazırlık: bugünkü ağır antrenman haftanın boş bir gününe gider, bugüne hafif seans konur."""
        target = self.free_day(self.day + timedelta(days=1), minutes_of(event))
        title = name_of(event)
        if not self.on:
            self.tips.append(f"{title} antrenmanını {nice_time(target)} saatine taşımanı öneririm" if target
                             else f"{title} antrenmanını bugün hafif yapmanı öneririm")
        elif target:
            note = self.remembered(target)
            move_id = self.calendar.move(
                event, target, f"{title} antrenmanını {nice_time(target)} saatine taşıdım",
                f"Hazırlık skorun düşük ({self.readiness['score']}/100). {self.why} {note}".strip(), {"memory_note": note})
            self.ids.append(move_id)
            self.done.append(f"{title} antrenmanını {nice_time(target)} saatine taşıdım")
            self.light_session(move_id)
        else:
            self.ids.append(self.calendar.change_many(
                [(event, lighter(event))], f"{title} antrenmanını bugün hafif yapacak şekilde değiştirdim",
                f"Bu hafta taşıyacak boş gün yok. Hazırlık düşük. {self.why}"))
            self.done.append(f"{title} antrenmanını bugün için hafifleştirdim (taşıyacak boş gün yoktu)")

    def light_session(self, move_id: int):
        """Taşınan antrenmanın yerine bugüne 30 dakikalık yürüyüş ve esneme. İkisi birlikte geri alınır (link)."""
        slot = self.calendar.find_slot(self.day, config.LIGHT_SESSION_MINUTES, self.rules, self.hour)
        if not slot:
            return
        light_id, _ = self.calendar.create(
            "Hafif seans: yürüyüş ve esneme", slot, config.LIGHT_SESSION_MINUTES, "light", "hafif",
            {"exercises": [{"name": "yürüyüş ve esneme", "sets": None, "reps": None, "unit": "dakika",
                            "weight_kg": None, "note": "Rahat tempoda, nefes nefese kalmadan."}]},
            f"Bugün {slot[11:16]} için 30 dakikalık hafif seans ekledim",
            "Düşük hazırlık gününde tamamen oturmak yerine hafif hareket toparlanmaya yardımcı olur.")
        self.ids.append(light_id)
        actions.link([move_id, light_id])
        self.done.append(f"bugün {slot[11:16]} için hafif bir seans ekledim")

    def reschedule_missed(self, event):
        """Dün yapılmayan antrenman haftanın boş bir gününe gider."""
        first = self.day + timedelta(days=1) if self.readiness["low"] else self.day
        target = self.free_day(first, minutes_of(event))
        title = name_of(event)
        if not target:
            self.warnings.append(f"Dün kaçırdığın {title} antrenmanı için bu hafta boş gün bulamadım.")
        elif not self.on:
            self.tips.append(f"dün kaçırdığın {title} antrenmanını {nice_time(target)} saatine koymanı öneririm")
        else:
            self.ids.append(self.calendar.move(
                event, target, f"Dün kaçırdığın {title} antrenmanını {nice_time(target)} saatine taşıdım",
                "Dün antrenman kaydı yok; haftanın boş bir gününe koydum."))
            self.done.append(f"dün kaçırdığın {title} antrenmanını {nice_time(target)} saatine taşıdım")

    def move_clash(self, event):
        """Kullanıcının dersi ya da randevusuyla çakışan antrenman boş bir saate gider."""
        target, title, other = clashes.better(self.calendar, event), name_of(event), event["clash"]
        if not target:
            self.warnings.append(f"{title} antrenmanın \"{other}\" ile çakışıyor ama bu hafta boş saat bulamadım.")
        elif not self.on:
            self.tips.append(f"\"{other}\" ile çakışan {title} antrenmanını {nice_time(target)} saatine taşımanı öneririm")
        else:
            action_id, summary = clashes.move(self.calendar, event, target)
            self.ids.append(action_id)
            self.done.append(f"{summary} (\"{other}\" ile çakışıyordu)")


def lighter(event) -> dict:
    """Etkinliğin hafif hâli: adı, yoğunluğu ve hareketleri."""
    return {"intensity": "hafif", "title": event["title"] + " (hafif)",
            "details": training.deload_details(event["details"])}


def explain_score(llm, r: dict) -> str:
    """Skorun nedeni, 1-2 cümle. Dil modeli yalnız anlatır; skor ve yapılan değişiklikler hesaplanan değerlerden olduğu
    gibi yazılır. Model bir ölçümün yönünü ters söylerse (HRV düşükken "yüksek" gibi) hazır metin kullanılır."""
    fallback = " ".join(r["explain"][:2])
    why = say(llm, "Aşağıdaki ölçümlere bakarak bugünkü hazırlık durumunun nedenini en fazla 2 kısa cümleyle "
                   "anlat. Yapılan değişikliklerden ve öneriden bahsetme. Parantez içindeki durumları "
                   "(normalin altında, yüksek, normal) değiştirmeden kullan: HRV'nin düşük, dinlenik nabzın "
                   "yüksek olması yorgunluk işaretidir. Örnek: 'HRV'n ortalamanın altında ve uykun kısa "
                   "kalmış; vücudun bugün yorgun görünüyor.'",
              {"hazırlık_skoru": r["score"], "düşük_mü": r["low"], "ölçümler": r["explain"]},
              fallback, num_predict=150, max_sentences=2)
    return fallback if direction_slip(why, r["explain"]) else why


def too_early(readiness: dict) -> bool:
    """Gece yarısından sonra, ölçümler gelmeden elle yapılan kontrol mü? Dünün akşam kayıtları da eksik olabilir:
    kaçırılan antrenmana bakılmaz ve kontrol 07:00'de yeniden yapılır (scheduler.py)."""
    return readiness["score"] is None and clock.now().hour < MORNING_HOUR


def build(tb, llm):
    def measure(s):
        day = date.fromisoformat(s["day"])
        rules = learning.constraints()                   # hafızadaki kurallar
        r = recovery.readiness(day, tb, rules["readiness_offset"])
        streak = recovery.low_streak(day, tb, rules["readiness_offset"]) if r["low"] else 0
        return {"cons": {k: sorted(v) if isinstance(v, set) else v for k, v in rules.items()},
                "readiness": r, "streak": streak,
                "trace": [f"Toparlanma ajanı: hazırlık skoru {r['score']} (eşik {r['threshold']}), "
                          f"üst üste düşük gün: {streak}."]}

    def decide(s):
        day, ops = date.fromisoformat(s["day"]), []
        week_start, yesterday = clock.monday_of(day), day - timedelta(days=1)
        calendar = CalendarAgent(tb, "sabah", s["day"])
        low = s["readiness"]["low"]
        if low and s["streak"] >= config.LOW_STREAK_FOR_DELOAD and db.get_setting("deload_week") != str(week_start):
            ops.append({"op": "deload", "event": None})
        elif low:
            ops += [{"op": "move_heavy", "event": e} for e in calendar.training_events(s["day"], s["day"]) if _heavy(e)]
        done = tb.call("health", "get_workouts", start=str(yesterday), end=str(yesterday))["items"]
        if yesterday >= week_start and not done and not too_early(s["readiness"]):
            ops += [{"op": "reschedule_missed", "event": e}
                    for e in calendar.training_events(str(yesterday), str(yesterday)) if e["kind"] == "training"]
        taken = {o["event"]["id"] for o in ops if o["event"]}
        ops += [{"op": "clash", "event": e} for e in clashes.find(calendar.events(s["day"], str(week_start + timedelta(days=6))))
                if e["id"] not in taken and not clashes.refused(e["id"])]
        names = {"deload": "haftayı hafiflet", "move_heavy": "ağır antrenmanı taşı",
                 "reschedule_missed": "kaçırılan antrenmanı yeniden koy", "clash": "çakışan antrenmanı taşı"}
        text = ", ".join(names[o["op"]] for o in ops) or "değişiklik gerekmiyor"
        return {"ops": ops, "trace": [f"Baş Koç: karar: {text}."]}

    def act(s):
        work = CalendarWork(tb, s)
        jobs = {"deload": work.deload, "move_heavy": work.move_heavy, "reschedule_missed": work.reschedule_missed,
                "clash": work.move_clash}
        for op in s["ops"]:
            jobs[op["op"]](op["event"])
        line = (f"Takvim ajanı: {len(work.ids)} değişiklik yaptı (MCP takvim araçlarıyla)." if work.on else
                f"Takvim ajanı: takvime dokunmadı (kullanıcı kapatmış), {len(work.tips)} öneri yazdı.")
        return {"action_ids": work.ids, "done": work.done, "tips": work.tips, "warnings": work.warnings, "trace": [line]}

    def check(s):
        day = date.fromisoformat(s["day"])
        cal = CalendarAgent(tb, "sabah", s["day"])
        week_end = clock.monday_of(day) + timedelta(days=6)
        per_day = {}
        for e in cal.training_events(s["day"], week_end.isoformat()):
            if _heavy(e):
                per_day[e["start"][:10]] = per_day.get(e["start"][:10], 0) + 1
        warnings = [f"{nice_date(d)} günü iki ağır antrenman var; birini hafif yapmanı öneririm."
                    for d, n in per_day.items() if n > 1]
        return {"warnings": warnings,
                "trace": [f"Güvenlik denetçisi: sonucu kontrol etti, {len(warnings)} uyarı."]}

    def notify(s):
        r = s["readiness"]
        if r["score"] is None and not s["done"] and not s["tips"]:
            text = "Günaydın! Bugün için sağlık ölçümü bulamadım, planını değiştirmedim."
        else:
            if r["score"] is None:
                text = chat = "Günaydın! Bugün için sağlık ölçümü bulamadım."
            else:
                chat = f"Günaydın! Hazırlık skorun {r['score']}/100 ({'düşük' if r['low'] else 'iyi'})."
                text = f"{chat} {explain_score(llm, r)}"                 # sohbete kısa hali (chat) gider
            if s["done"]:
                text += "\n\nYaptıklarım:\n" + "\n".join(f"- {capitalize(d)}" for d in s["done"])
                text += "\n\nBeğenmezsen 'Koçun yaptıkları' listesinden geri alabilirsin."
                chat += " " + " ".join(f"{capitalize(d)}." for d in s["done"])
            if s["tips"]:                     # değişiklik yapılmadı, öneri olarak yazıldı
                text += "\n\nÖnerilerim:\n" + "\n".join(f"- {capitalize(t)}" for t in s["tips"]) + "\n\n" + TIPS_NOTE
                chat += " " + " ".join(f"{capitalize(t)}." for t in s["tips"]) + " " + TIPS_NOTE
            elif not s["done"]:
                text, chat = text + " Planın aynı kalıyor.", chat + " Planın aynı kalıyor."
            db.add_chat("assistant", " ".join([chat] + s["warnings"]))
        if s["warnings"]:
            text += "\n\n" + " ".join(s["warnings"])
        db.add_notification(text, s["action_ids"])
        db.set_setting("last_morning", s["day"])
        db.set_setting("night_check", too_early(r))
        db.set_setting("morning_tips", s["tips"])          # ana sayfa önerileri gösterir
        return {"notification": text, "trace": ["Baş Koç: bildirimi yazdı."]}

    g = StateGraph(MorningState)
    for name, fn in [("measure", measure), ("decide", decide), ("act", act), ("check", check), ("notify", notify)]:
        g.add_node(name, fn)
    g.add_edge(START, "measure")
    g.add_edge("measure", "decide")
    g.add_edge("decide", "act")
    g.add_edge("act", "check")
    g.add_edge("check", "notify")
    g.add_edge("notify", END)
    return g.compile()

