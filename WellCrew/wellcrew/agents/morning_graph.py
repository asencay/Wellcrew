"""Sabah kontrolü grafı: ajanlar kullanıcı bir şey demeden çalışır ve takvimi kendileri değiştirir.

measure (Toparlanma ajanı) -> decide (Baş Koç) -> act (Takvim ajanı) -> check (Güvenlik denetçisi) -> notify (Baş Koç)

Adımlar bir zincir (chaining), ajanlar ortak durum (state) üzerinden birlikte çalışır (coordination).
Yapılan her değişiklik eylem kaydına yazılır ve tek tıkla geri alınır (services/actions.py).
"""
import operator
from datetime import date, datetime, timedelta
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph

from .. import clock, config, db
from ..clock import nice_date, nice_time
from ..services import actions, learning
from . import recovery, training
from .calendar_agent import CalendarAgent
from .checks import capitalize, direction_slip, say


class MorningState(TypedDict, total=False):
    day: str
    cons: dict
    readiness: dict
    streak: int
    ops: list
    action_ids: Annotated[list, operator.add]
    done: Annotated[list, operator.add]
    tips: Annotated[list, operator.add]       # Takvim ajanı kapalıyken yapılmayıp önerilen değişiklikler
    warnings: Annotated[list, operator.add]
    trace: Annotated[list, operator.add]
    notification: str


# Kullanıcının Ayarlar > Ajanlar'da kapatabildiği ajanlar. Diğerleri hep açık (onlarsız uygulama çalışmaz).
# Toparlanma ajanı kapalıyken plan hazırlık skoruna göre değişmez; Takvim ajanı kapalıyken sabah kontrolü
# takvime dokunmaz, yapacağı değişikliği öneri olarak yazar (kullanıcı kendisi karar verir).
TOPARLANMA, TAKVIM = "Toparlanma ajanı", "Takvim ajanı"
SWITCHABLE = (TOPARLANMA, TAKVIM)
TIPS_NOTE = "Takvim ajanı kapalı olduğu için takvimine dokunmadım."


def agent_on(name: str) -> bool:
    return name not in (db.get_setting("agents_off") or [])


def set_agent(name: str, on: bool):
    if name not in SWITCHABLE:
        raise ValueError(f"{name} kapatılamaz.")
    off = [n for n in (db.get_setting("agents_off") or []) if n != name]
    db.set_setting("agents_off", off if on else off + [name])


def minutes_of(ev) -> int:
    """Etkinliğin süresi (dakika)."""
    return int((datetime.fromisoformat(ev["end"]) - datetime.fromisoformat(ev["start"])).total_seconds() // 60)


def _heavy(ev) -> bool:
    return ev["kind"] == "training" and ev["intensity"] == "normal" and ev["details"].get("heavy", False)


def build(tb, llm):
    def data(s):
        day = date.fromisoformat(s["day"])
        cons = learning.constraints()
        r = recovery.readiness(day, tb, cons["readiness_offset"])
        streak = recovery.low_streak(day, tb, cons["readiness_offset"]) if r["low"] else 0
        cons_json = {k: sorted(v) if isinstance(v, set) else v for k, v in cons.items()}
        off = "" if agent_on(TOPARLANMA) else " Ajan kapalı: skor plana etki etmez."
        return {"cons": cons_json, "readiness": r, "streak": streak,
                "trace": [f"Toparlanma ajanı: hazırlık skoru {r['score']} (eşik {r['threshold']}), "
                          f"üst üste düşük gün: {streak}.{off}"]}

    def decide(s):
        day = date.fromisoformat(s["day"])
        r, ops = s["readiness"], []
        week_start = clock.monday_of(day)
        cal = CalendarAgent(tb, "sabah", s["day"])
        deloaded = db.get_setting("deload_week") == week_start.isoformat()
        heavy_today = [e for e in cal.training_events(s["day"], s["day"]) if _heavy(e)]
        low = r["low"] and agent_on(TOPARLANMA)     # Toparlanma ajanı kapalıysa düşük skor planı değiştirmez
        if low and s["streak"] >= config.LOW_STREAK_FOR_DELOAD and not deloaded:
            ops.append({"op": "deload"})
        elif low:
            ops += [{"op": "move_heavy", "event": e} for e in heavy_today]
        yesterday = day - timedelta(days=1)
        if yesterday >= week_start:
            done = tb.call("health", "get_workouts", start=yesterday.isoformat(), end=yesterday.isoformat())["items"]
            missed = [e for e in cal.training_events(yesterday.isoformat(), yesterday.isoformat())
                      if e["kind"] == "training" and not done]
            ops += [{"op": "reschedule_missed", "event": e} for e in missed]
        names = {"deload": "haftayı hafiflet", "move_heavy": "ağır antrenmanı taşı",
                 "reschedule_missed": "kaçırılan antrenmanı yeniden koy"}
        text = ", ".join(names[o["op"]] for o in ops) or "değişiklik gerekmiyor"
        return {"ops": ops, "trace": [f"Baş Koç: karar: {text}."]}

    def act(s):
        day = date.fromisoformat(s["day"])
        cons = {k: set(v) if isinstance(v, list) else v for k, v in s["cons"].items()}
        cal = CalendarAgent(tb, "sabah", s["day"])
        profile = tb.call("health", "get_profile")
        pref = int(profile.get("preferred_hour", 18))
        week_end = clock.monday_of(day) + timedelta(days=6)
        why = " ".join(s["readiness"]["explain"])
        ids, done, tips, warnings = [], [], [], []
        auto = agent_on(TAKVIM)        # kapalıysa takvime dokunmaz; yapacağı değişikliği öneri olarak yazar

        def free_day(start_day, minutes=60):
            """Kuvvet antrenmanı olmayan ilk gün ve o günün boş saati (yürüyüş olan gün de olur)."""
            d = start_day
            while d <= week_end:
                if not [e for e in cal.training_events(d.isoformat(), d.isoformat()) if e["kind"] == "training"]:
                    slot = cal.find_slot(d, minutes, cons, pref)
                    if slot:
                        return slot
                d += timedelta(days=1)
            return None

        def remembered(target):
            """Öğrenilmiş kural yüzünden atlanan günler: "Cumartesi istemediğini hatırladım." """
            between = (date.fromisoformat(target[:10]) - day).days
            days = [clock.WEEKDAYS[(day.weekday() + i) % 7] for i in range(1, between)
                    if (day.weekday() + i) % 7 in cons["avoid_weekdays"]]
            return f"{' ve '.join(days)} istemediğini hatırladım." if days else ""

        for op in s["ops"]:
            if op["op"] == "deload":
                evs = [e for e in cal.training_events(s["day"], week_end.isoformat()) if e["kind"] == "training"
                       and e["intensity"] == "normal"]
                changes = [(e, {"intensity": "hafif", "title": e["title"] + " (hafif)",
                                "details": training.deload_details(e["details"])}) for e in evs]
                if not auto:
                    if changes:
                        tips.append(f"haftanın kalan {len(changes)} antrenmanını hafif yapmanı öneririm")
                    continue
                if changes:
                    ids.append(cal.change_many(changes, f"Haftanın kalan {len(changes)} antrenmanını hafif haftaya "
                                               "çevirdim (set 3'ten 2'ye, ağırlık %10 az)",
                                               f"Üst üste {s['streak']} gün hazırlık düşük. {why}"))
                    done.append(f"haftanın kalan {len(changes)} antrenmanını hafifleştirdim")
                db.set_setting("deload_week", clock.monday_of(day).isoformat())
            elif op["op"] == "move_heavy":
                ev = op["event"]
                target = free_day(day + timedelta(days=1), minutes_of(ev))
                title = ev["title"].replace("WellCrew · ", "")
                if not auto:
                    tips.append(f"{title} antrenmanını {nice_time(target)} saatine taşımanı öneririm" if target
                                else f"{title} antrenmanını bugün hafif yapmanı öneririm")
                    continue
                if target:
                    memory_note = remembered(target)
                    move_id = cal.move(ev, target, f"{title} antrenmanını {nice_time(target)} saatine taşıdım",
                                       f"Hazırlık skorun düşük ({s['readiness']['score']}/100). {why} {memory_note}".strip(),
                                       {"memory_note": memory_note})
                    ids.append(move_id)
                    done.append(f"{title} antrenmanını {nice_time(target)} saatine taşıdım")
                    light = cal.find_slot(day, config.LIGHT_SESSION_MINUTES, cons, pref) or None
                    if light:
                        light_id, _ = cal.create("Hafif seans: yürüyüş ve esneme", light,
                                                 config.LIGHT_SESSION_MINUTES, "light", "hafif",
                                                 {"exercises": [{"name": "yürüyüş ve esneme", "sets": None,
                                                                 "reps": None, "unit": "dakika", "weight_kg": None,
                                                                 "note": "Rahat tempoda, nefes nefese kalmadan."}]},
                                                 f"Bugün {light[11:16]} için 30 dakikalık hafif seans ekledim",
                                                 "Düşük hazırlık gününde tamamen oturmak yerine hafif hareket "
                                                 "toparlanmaya yardımcı olur.")
                        ids.append(light_id)
                        actions.link([move_id, light_id])
                        done.append(f"bugün {light[11:16]} için hafif bir seans ekledim")
                else:
                    ids.append(cal.change_many([(ev, {"intensity": "hafif", "title": ev["title"] + " (hafif)",
                                                      "details": training.deload_details(ev["details"])})],
                                               f"{title} antrenmanını bugün hafif yapacak şekilde değiştirdim",
                                               f"Bu hafta taşıyacak boş gün yok. Hazırlık düşük. {why}"))
                    done.append(f"{title} antrenmanını bugün için hafifleştirdim (taşıyacak boş gün yoktu)")
            elif op["op"] == "reschedule_missed":
                ev = op["event"]
                start_from = day + timedelta(days=1) if s["readiness"]["low"] else day
                target = free_day(start_from, minutes_of(ev))
                title = ev["title"].replace("WellCrew · ", "")
                if target and not auto:
                    tips.append(f"dün kaçırdığın {title} antrenmanını {nice_time(target)} saatine koymanı öneririm")
                elif target:
                    ids.append(cal.move(ev, target, f"Dün kaçırdığın {title} antrenmanını {nice_time(target)} "
                                        "saatine taşıdım", "Dün antrenman kaydı yok; haftanın boş bir gününe koydum."))
                    done.append(f"dün kaçırdığın {title} antrenmanını {nice_time(target)} saatine taşıdım")
                else:
                    warnings.append(f"Dün kaçırdığın {title} antrenmanı için bu hafta boş gün bulamadım.")
        line = (f"Takvim ajanı: {len(ids)} değişiklik yaptı (MCP takvim araçlarıyla)." if auto else
                f"Takvim ajanı kapalı: takvime dokunmadı, {len(tips)} öneri yazdı.")
        return {"action_ids": ids, "done": done, "tips": tips, "warnings": warnings, "trace": [line]}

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
        if r["score"] is None:
            text = "Günaydın! Bugün için sağlık ölçümü bulamadım, planını değiştirmedim."
        else:
            state = "düşük" if r["low"] else "iyi"
            # Dil modeli sadece skorun nedenini 1-2 cümleyle anlatır; skor ve yapılan değişiklikler
            # hesaplanan değerlerden olduğu gibi yazılır (model sayıları bozamaz). Model bir ölçümün yönünü
            # ters söylerse (HRV düşükken "yüksek" gibi) hazır metin kullanılır.
            fallback = " ".join(r["explain"][:2])
            why = say(llm, "Aşağıdaki ölçümlere bakarak bugünkü hazırlık durumunun nedenini en fazla 2 kısa cümleyle "
                            "anlat. Yapılan değişikliklerden ve öneriden bahsetme. Parantez içindeki durumları "
                            "(normalin altında, yüksek, normal) değiştirmeden kullan: HRV'nin düşük, dinlenik nabzın "
                            "yüksek olması yorgunluk işaretidir. Örnek: 'HRV'n ortalamanın altında ve uykun kısa "
                            "kalmış; vücudun bugün yorgun görünüyor.'",
                       {"hazırlık_skoru": r["score"], "düşük_mü": r["low"], "ölçümler": r["explain"]},
                       fallback, num_predict=150, max_sentences=2)
            if direction_slip(why, r["explain"]):
                why = fallback
            text = f"Günaydın! Hazırlık skorun {r['score']}/100 ({state}). {why}"
            # Sohbete kısa hali gider: kararın nedeni ve geri alma düğmesi zaten Bugün sayfasındaki koç kartında.
            chat = f"Günaydın! Hazırlık skorun {r['score']}/100 ({state})."
            if s["done"]:
                text += "\n\nYaptıklarım:\n" + "\n".join(f"- {capitalize(d)}" for d in s["done"])
                text += "\n\nBeğenmezsen 'Koçun yaptıkları' listesinden geri alabilirsin."
                chat += " " + " ".join(f"{capitalize(d)}." for d in s["done"])
            if s.get("tips"):                 # Takvim ajanı kapalı: değişiklik yapılmadı, öneri olarak yazıldı
                text += ("\n\nÖnerilerim:\n" + "\n".join(f"- {capitalize(t)}" for t in s["tips"])
                         + "\n\n" + TIPS_NOTE)
                chat += " " + " ".join(f"{capitalize(t)}." for t in s["tips"]) + " " + TIPS_NOTE
            elif not s["done"]:
                same = (" Toparlanma ajanı kapalı olduğu için planını değiştirmedim."
                        if r["low"] and not agent_on(TOPARLANMA) else " Planın aynı kalıyor.")
                text += same
                chat += same
        if s["warnings"]:
            text += "\n\n" + " ".join(s["warnings"])
        db.add_notification(text, s.get("action_ids", []))
        if r["score"] is not None:
            db.add_chat("assistant", " ".join([chat] + s["warnings"]))   # koçun mesajı sohbette de görünsün
        db.set_setting("last_morning", s["day"])
        db.set_setting("morning_tips", s["tips"])          # Takvim ajanı kapalıysa ana sayfa önerileri gösterir
        return {"notification": text, "trace": ["Baş Koç: bildirimi yazdı."]}

    g = StateGraph(MorningState)
    for name, fn in [("measure", data), ("decide", decide), ("act", act), ("check", check), ("notify", notify)]:
        g.add_node(name, fn)
    g.add_edge(START, "measure")
    g.add_edge("measure", "decide")
    g.add_edge("decide", "act")
    g.add_edge("act", "check")
    g.add_edge("check", "notify")
    g.add_edge("notify", END)
    return g.compile()

