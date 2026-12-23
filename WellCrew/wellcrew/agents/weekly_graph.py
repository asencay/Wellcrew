"""Pazar planı grafı: gelecek haftanın antrenmanları, menüsü ve alışveriş listesi.

look_back -> plan_training -> plan_nutrition -> safety_review -> schedule -> shopping -> summary_text
                  ^                                    |
                  +---------- plan reddedildi ---------+
Yansıtma (reflection): Güvenlik denetçisi planı beğenmezse düzeltilmesi için geri gönderir.
"""
import operator
from datetime import date, timedelta
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph

from .. import clock, config, db
from ..clock import nice_date, nice_time
from ..services import actions, learning
from . import nutrition, recovery, safety, training
from .calendar_agent import CalendarAgent
from .checks import say


class WeekState(TypedDict, total=False):
    today: str
    week_start: str
    cons: dict
    profile: dict
    review: dict
    deload: bool
    fixes: dict
    tries: int
    training: dict
    nutrition: dict
    issues: list
    warnings: list
    unplaced: list
    action_ids: Annotated[list, operator.add]
    trace: Annotated[list, operator.add]
    summary: str


MAX_REVISIONS = 3


def build(tb, llm):
    def cons_of(s):
        return {k: set(v) if isinstance(v, list) else v for k, v in s["cons"].items()}

    def history(s):
        today = date.fromisoformat(s["today"])
        summary = tb.call("health", "weekly_summary", end_date=s["today"])
        metrics = tb.call("health", "get_metrics", start=(today - timedelta(days=40)).isoformat(),
                          end=s["today"])["items"]
        cons = learning.constraints()
        low_days = sum(recovery.compute(today - timedelta(days=i), metrics, None, cons["readiness_offset"])["low"]
                       for i in range(7))
        rates = learning.undo_rate_by_week()
        review = {"summary": summary, "who": safety.who_check(summary), "low_days": low_days,
                  "undo_rate": rates[-1] if rates else None}
        cons_json = {k: sorted(v) if isinstance(v, set) else v for k, v in cons.items()}
        profile = tb.call("health", "get_profile")
        passed = max(0, (today - date.fromisoformat(s["week_start"])).days)      # hafta ortasında başlayan kullanıcı
        profile["training_days"] = min(profile["training_days"], 7 - passed)
        return {"review": review, "deload": low_days >= config.LOW_STREAK_FOR_DELOAD, "cons": cons_json,
                "profile": profile, "fixes": {}, "tries": 0,
                "trace": [f"Baş Koç: geçen haftaya baktı ({summary['strength_days']} kuvvet günü, "
                          f"{summary['cardio_minutes']} dk kardiyo, {low_days} düşük hazırlık günü)."]}

    def plan_training(s):
        last = s["review"]["summary"]
        plan = training.plan_week(s["profile"], cons_of(s), tb, s["deload"], s["fixes"],
                                  last_week=max(last["cardio_minutes"], last["exercise_minutes"]))
        n = len([x for x in plan["sessions"] if x["kind"] == "training"])
        return {"training": plan, "trace": [f"Antrenman ajanı: {n} kuvvet antrenmanı ve {plan['aerobic_minutes']} "
                                            f"dk aerobik planladı{' (hafif hafta)' if s['deload'] else ''}."]}

    def plan_nutrition(s):
        tg = nutrition.targets(s["profile"], s["fixes"])
        week_no = date.fromisoformat(s["week_start"]).isocalendar()[1]
        menu = nutrition.weekly_menu(tg, cons_of(s), s["week_start"], offset=week_no)
        return {"nutrition": {"targets": tg, "menu": menu, "shopping": nutrition.shopping_list(menu)},
                "trace": [f"Beslenme ajanı: günlük {tg['kcal']} kcal ve {tg['protein_g']} g protein hedefiyle "
                          "7 günlük menü ve alışveriş listesi hazırladı."]}

    def review(s):
        issues = safety.review_week_plan(s["training"], s["nutrition"], s["profile"])
        blocks = [i for i in issues if i["severity"] == "block"]
        fixes = dict(s["fixes"])
        for i in blocks:
            fixes.update(i["fix"])
        if blocks and s["tries"] < MAX_REVISIONS:
            msg = "planı geri gönderdi: " + " ".join(i["message"] for i in blocks)
        else:
            msg = "planı onayladı." if not blocks else "düzeltme hakkı bitti; sorunları özete yazdı."
        return {"issues": issues, "fixes": fixes, "tries": s["tries"] + (1 if blocks else 0),
                "warnings": [i["message"] for i in issues if i["severity"] in ("warn", "info")],
                "trace": [f"Güvenlik denetçisi {msg}"]}

    def schedule(s):
        week_start = date.fromisoformat(s["week_start"])
        today = date.fromisoformat(s["today"])
        old = db.get_plan(s["week_start"])
        trace = []
        if old:                                    # aynı hafta yeniden planlanıyorsa eskisini kaldır
            for aid in old.get("action_ids", []):
                a = db.get_action(aid)
                if a and a["status"] == "done":
                    actions.undo(aid, "replan", "hafta yeniden planlandı", tb, llm)
            trace.append("Takvim ajanı: bu haftanın eski planını kaldırdı.")
        cal = CalendarAgent(tb, "pazar", s["week_start"])
        cons = cons_of(s)
        plan = s["training"]
        placed, ids, unplaced = cal.schedule_week(week_start, plan, cons, int(s["profile"].get("preferred_hour", 18)),
                                                  today)
        prep_day = week_start - timedelta(days=1) if week_start - timedelta(days=1) >= today else week_start
        prep = cal.find_slot(prep_day, 90, cons, 15)
        if prep:
            aid, _ = cal.create("Haftalık yemek hazırlığı", prep, 90, "mealprep", None,
                                {"menu_week": s["week_start"]},
                                f"Yemek hazırlığını {nice_time(prep)} saatine koydum",
                                "Haftanın menüsünü önceden hazırlamak plana uymayı kolaylaştırır.")
            ids.append(aid)
        warnings = [f"{x['title']} için uygun gün ve saat bulamadım." for x in unplaced]
        return {"training": plan, "action_ids": ids, "unplaced": [x["title"] for x in unplaced],
                "warnings": warnings,
                "trace": trace + [f"Takvim ajanı: {len(placed)} antrenmanı takvime yerleştirdi"
                                  f"{', ' + str(len(unplaced)) + ' tanesine yer bulamadı' if unplaced else ''}."]}

    def shopping(s):
        cal = CalendarAgent(tb, "pazar", s["week_start"])
        items = s["nutrition"]["shopping"]
        title = f"WellCrew alışveriş ({nice_date(s['week_start'])} haftası)"
        aid = cal.create_tasks(title, items, f"Alışveriş listesine {len(items)} madde ekledim",
                               "Haftalık menünün malzemeleri.")
        return {"action_ids": [aid], "trace": [f"Takvim ajanı: {len(items)} maddelik alışveriş listesini yazdı."]}

    def summarize(s):
        tg = s["nutrition"]["targets"]
        sessions = [x for x in s["training"]["sessions"] if x.get("start")]
        lines = [f"{nice_time(x['start'])}: {x['title']}" for x in sorted(sessions, key=lambda x: x["start"])]
        notes = []
        if s["deload"]:
            notes.append("Geçen hafta hazırlığın çok gün düşük olduğu için bu hafta hafif hafta.")
        if s["tries"]:
            notes.append("Güvenlik denetçisi ilk planı düzeltti.")
        notes += s.get("warnings", [])
        notes.append("Beğenmediğin bir şeyi 'Koçun yaptıkları' listesinden geri alabilirsin.")
        fallback = (f"{nice_date(s['week_start'])} haftasının planı hazır. Günlük hedef {tg['kcal']} kcal ve "
                    f"{tg['protein_g']} g protein.\n\nAntrenmanlar:\n" + "\n".join(f"- {x}" for x in lines)
                    + "\n\n" + " ".join(notes))
        fixed = [i["message"] for i in s["issues"] if i["severity"] == "block"]
        facts = {"geçen_hafta": s["review"]["summary"], "bu_hafta_hafif_hafta_mı": s["deload"],
                 "güvenlik_denetçisi_planı_kaç_kez_düzeltti": s["tries"], "kalan_sorunlar": fixed}
        intro = say(llm, "Geçen haftaya bakarak gelecek hafta için en fazla 2 kısa cümlelik bir giriş yaz. "
                          "Sadece verilen bilgileri kullan.", facts, "", num_predict=150, max_sentences=2,
                     # hafif hafta değilse "hafif" ya da "dinlen" diyen giriş yanıltıcıdır; o zaman hazır metin kalır
                     forbid=None if s["deload"] else r"hafif|dinlen")
        text = (intro + "\n\n" if intro else "") + fallback
        plan = {"week_start": s["week_start"], "created_for": s["today"], "training": s["training"],
                "nutrition": s["nutrition"], "issues": s["issues"], "warnings": s.get("warnings", []),
                "review": s["review"], "revisions": s["tries"], "action_ids": s["action_ids"], "summary": text}
        db.save_plan(s["week_start"], plan)
        db.add_notification(text, s["action_ids"])
        # Sohbete kısa hali gider; antrenmanlar ve menü Takvim sayfasında gün gün duruyor.
        kcal = f"{tg['kcal']:,}".replace(",", ".")       # 2970 -> 2.970
        db.add_chat("assistant", (intro + " " if intro else "")
                    + f"{nice_date(s['week_start'])} haftasının planı hazır: {len(lines)} antrenman ve günlük "
                    f"{kcal} kcal'lik bir menü. Hepsini Takvim'de görebilirsin.")
        db.set_setting("last_weekly", s["today"])
        return {"summary": text, "trace": ["Baş Koç: haftalık özeti yazdı ve planı kaydetti."]}

    g = StateGraph(WeekState)
    for name, fn in [("look_back", history), ("plan_training", plan_training), ("plan_nutrition", plan_nutrition),
                     ("safety_review", review), ("schedule", schedule), ("shopping", shopping), ("summary_text", summarize)]:
        g.add_node(name, fn)
    g.add_edge(START, "look_back")
    g.add_edge("look_back", "plan_training")
    g.add_edge("plan_training", "plan_nutrition")
    g.add_edge("plan_nutrition", "safety_review")
    g.add_conditional_edges("safety_review", after_review, ["plan_training", "schedule"])
    g.add_edge("schedule", "shopping")
    g.add_edge("shopping", "summary_text")
    g.add_edge("summary_text", END)
    return g.compile()


def after_review(s) -> str:
    """Engelleyici sorun varsa (ve düzeltme hakkı bitmediyse) planı yeniden yapmaya gönder (yansıtma)."""
    blocked = any(i["severity"] == "block" for i in s["issues"])
    return "plan_training" if blocked and s["tries"] <= MAX_REVISIONS else "schedule"
