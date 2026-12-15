"""Kullanıcının haftalık plandan bir yemeği ya da hareketi reddetmesi.

"Bu yemeği istemiyorum" / "Bu hareketi yapamıyorum" düğmeleri buraya gelir. Ajan yerine bir
alternatif koyar ve öğrenme mekanizmasına haber verir (yemek ve hareket kuralları hemen oluşur).
"""
from datetime import date, timedelta

from .. import db
from ..agents import nutrition, training
from ..agents.calendar_agent import CalendarAgent
from ..clock import nice_date
from ..toolbox import get_toolbox
from . import actions, learning


def _pseudo_action(kind: str, week_start: str, **payload) -> dict:
    return {"id": None, "action_type": kind, "routine": "kullanici", "payload": {"week_of": week_start, **payload}}


def resync_shopping(week_start: str, plan: dict, toolbox=None):
    """Menü değişince alışveriş listesini yeniler (eski listeyi kaldırıp yenisini yazar)."""
    tb = toolbox or get_toolbox()
    plan["nutrition"]["shopping"] = nutrition.shopping_list(plan["nutrition"]["menu"])
    kept = []
    for aid in plan.get("action_ids", []):
        a = db.get_action(aid)
        if a and a["action_type"] == "create_tasks" and a["status"] == "done":
            actions.undo(aid, "replan", "menü değişti", tb)
        else:
            kept.append(aid)
    cal = CalendarAgent(tb, "pazar", week_start)
    new_id = cal.create_tasks(f"WellCrew alışveriş ({nice_date(week_start)} haftası)", plan["nutrition"]["shopping"],
                              "Alışveriş listesini menüdeki değişikliğe göre yeniledim", "Menü değişti.")
    plan["action_ids"] = kept + [new_id]


def swap_meal(week_start: str, day_index: int, slot: str, reason_code="yemegi_sevmiyorum", reason_text="",
              toolbox=None, resync=True) -> dict:
    plan = db.get_plan(week_start)
    old = plan["nutrition"]["menu"][day_index]["meals"][slot]["dish"]
    learned = learning.learn(_pseudo_action("swap_meal", week_start, dish=old), reason_code, reason_text)
    new = nutrition.swap_dish(plan["nutrition"]["menu"], day_index, slot, learning.constraints())
    if resync:
        resync_shopping(week_start, plan, toolbox)
    db.save_plan(week_start, plan)
    return {"old": old, "new": new, "learned": learned}


def swap_exercise(week_start: str, session_seq: int, ex_index: int, reason_code="hareketi_yapamiyorum",
                  reason_text="", toolbox=None) -> dict:
    tb = toolbox or get_toolbox()
    plan = db.get_plan(week_start)
    session = next(s for s in plan["training"]["sessions"] if s["seq"] == session_seq)
    old = session["exercises"][ex_index]["name"]
    learned = learning.learn(_pseudo_action("swap_exercise", week_start, exercise=old), reason_code, reason_text)
    equipment = db.get_profile().get("equipment", "salon")
    new = training.swap_exercise(session, ex_index, learning.constraints(), equipment)
    if session.get("event_id"):
        # Etkinlik planlandığı günde olmayabilir: koç onu başka bir güne taşımış olabilir (sabah kontrolü). Bu
        # yüzden planın haftası ve sonraki hafta aranır.
        first = date.fromisoformat(week_start)
        ev = tb.call("calendar", "list_events", start=week_start,
                     end=(first + timedelta(days=13)).isoformat())["events"]
        ev = next((e for e in ev if e["id"] == session["event_id"]), None)
        if ev:
            details = dict(ev["details"])
            details["exercises"] = session["exercises"]
            tb.call("calendar", "update_event", event_id=ev["id"], details=details)
    db.save_plan(week_start, plan)
    return {"old": old, "new": new, "learned": learned}
