"""Haftalık plandaki yemekleri ve hareketleri değiştirme.

change_menu  sohbette istenen yemek değişikliği ("bugünün menüsünü sevmedim, değiştir"). Eylem kaydına yazılır,
             geri alınabilir; alışveriş listesi de yeni menüye göre güncellenir.
swap_meal, swap_exercise  öğrenme deneyindeki sanal kullanıcıların "bunu istemiyorum" demesi
             (evaluation/learning_experiment.py).
"""
from datetime import date, timedelta

from .. import catalog, clock, db
from ..agents import nutrition, training
from ..clock import nice_date
from ..toolbox import ToolError, get_toolbox
from . import learning

AGENT = "Beslenme ajanı"


# --- menü --------------------------------------------------------------------------------------------------

def menu_of(day: str) -> tuple[str, dict | None, int]:
    """O günün planı: (haftanın pazartesisi, plan, menüdeki sırası). Plan ya da menü yoksa plan None."""
    monday = clock.monday_of(date.fromisoformat(day)).isoformat()
    plan = db.get_plan(monday)
    menu = ((plan or {}).get("nutrition") or {}).get("menu", [])
    index = next((i for i, d in enumerate(menu) if d["date"] == day), None)
    return monday, plan if index is not None else None, index or 0


def change_menu(day: str, slots: list[str], dish: str, tb) -> tuple[int, str]:
    """Bir günün öğünlerini değiştirir. dish: kullanıcının istediği yemek; boşsa yemeği koç seçer.
    Dönen: (eylem numarası, yapılan işin cümlesi). Yapılamazsa ValueError."""
    monday, plan, i = menu_of(day)
    if not plan:
        raise ValueError(f"There is no menu for {day}. The weekly plan makes the menu.")
    menu, foods = plan["nutrition"]["menu"], learning.constraints()["exclude_foods"]
    rejected = {ch["old"]["dish"] for a in db.list_actions(100) if a["action_type"] == "change_menu"
                for ch in a["payload"]["changes"] if ch["day"] == day}
    changes = []
    for slot in [s for s in slots if s in menu[i]["meals"]]:
        old = menu[i]["meals"][slot]
        new = nutrition.find_dish(dish, slot) if dish else nutrition.other_dish(menu, i, slot, foods, rejected)
        if not new:
            known = [n for n in nutrition.dishes(slot, foods) if n != old["dish"]]
            raise ValueError(f"No such dish for this meal. Dishes you can offer for {slot}: {', '.join(known)}")
        nutrition.set_meal(menu[i], slot, nutrition.meal(new, old["kcal"]))
        changes.append({"day": day, "slot": slot, "old": old, "new": menu[i]["meals"][slot]})
    if not changes:
        raise ValueError("The menu of this day has no such meal.")
    names = "; ".join(f"{catalog.MEAL_SLOTS[c['slot']].lower()} {c['new']['dish']}" for c in changes)
    summary = f"{nice_date(day)} için menüyü değiştirdim: {names}"
    return _save(monday, plan, changes, summary, "Sohbette sen istedin.", tb), summary


def drop_foods(tb) -> tuple[int, str] | None:
    """Kullanıcı bir yiyeceği sevmediğini söyleyince: planın kalan günlerinde o yiyeceğin olduğu yemekler değişir."""
    today, foods = clock.today().isoformat(), learning.constraints()["exclude_foods"]
    monday, plan, first = menu_of(today)
    if not plan:
        return None
    menu, changes = plan["nutrition"]["menu"], []
    for i, d in enumerate(menu[first:], first):
        for slot, old in list(d["meals"].items()):
            new = None if nutrition.dish_allowed(old["dish"], foods) else nutrition.other_dish(menu, i, slot, foods)
            if new:
                nutrition.set_meal(d, slot, nutrition.meal(new, old["kcal"]))
                changes.append({"day": d["date"], "slot": slot, "old": old, "new": d["meals"][slot]})
    if not changes:
        return None
    names = "; ".join(f"{nice_date(c['day'])} {catalog.MEAL_SLOTS[c['slot']].lower()} {c['new']['dish']}" for c in changes)
    summary = f"Sevmediğin yemeklerin yerine bunları koydum: {names}"
    return _save(monday, plan, changes, summary, "Sevmediğini söyledin.", tb), summary


def restore_menu(changes: list[dict], tb):
    """Geri alma: hâlâ koçun koyduğu yemek duran öğünlere eski yemeği koyar."""
    monday, plan, _ = menu_of(changes[0]["day"])
    if not plan:
        return
    by_day = {d["date"]: d for d in plan["nutrition"]["menu"]}
    for ch in changes:
        if by_day[ch["day"]]["meals"].get(ch["slot"], {}).get("dish") == ch["new"]["dish"]:
            nutrition.set_meal(by_day[ch["day"]], ch["slot"], ch["old"])
    _sync_shopping(plan, tb)
    db.save_plan(monday, plan)


def _save(monday: str, plan: dict, changes: list[dict], summary: str, reason: str, tb) -> int:
    _sync_shopping(plan, tb)
    db.save_plan(monday, plan)
    return db.log_action("sohbet", AGENT, "change_menu", summary, reason,
                         {"changes": changes, "dish": changes[0]["new"]["dish"], "week_of": monday})


def _sync_shopping(plan: dict, tb):
    """Pazar günü yazılan alışveriş listesini yeni menüye göre günceller."""
    plan["nutrition"]["shopping"] = nutrition.shopping_list(plan["nutrition"]["menu"])
    for a in map(db.get_action, plan.get("action_ids", [])):
        if a and a["action_type"] == "create_tasks" and a["status"] == "done":
            try:
                tb.call("calendar", "create_task_list", list_title=a["payload"]["list_title"],
                        items=plan["nutrition"]["shopping"], batch_id=a["payload"]["batch_id"])
            except ToolError:                  # Google'a ulaşılamadı: menü yine değişir, liste eski kalır
                pass


# --- öğrenme deneyi ------------------------------------------------------------------------------------------

def _learn(kind: str, week_start: str, reason_code: str, **payload) -> list[str]:
    action = {"id": None, "action_type": kind, "routine": "kullanici", "payload": {"week_of": week_start, **payload}}
    return learning.learn(action, reason_code)


def swap_meal(week_start: str, day_index: int, slot: str) -> dict:
    plan = db.get_plan(week_start)
    day = plan["nutrition"]["menu"][day_index]
    old = day["meals"][slot]
    learned = _learn("swap_meal", week_start, "yemegi_sevmiyorum", dish=old["dish"])
    new = nutrition.other_dish(plan["nutrition"]["menu"], day_index, slot, learning.constraints()["exclude_foods"])
    if new:
        nutrition.set_meal(day, slot, nutrition.meal(new, old["kcal"]))
        db.save_plan(week_start, plan)
    return {"old": old["dish"], "new": new, "learned": learned}


def swap_exercise(week_start: str, session_seq: int, ex_index: int, toolbox=None) -> dict:
    tb = toolbox or get_toolbox()
    plan = db.get_plan(week_start)
    session = next(s for s in plan["training"]["sessions"] if s["seq"] == session_seq)
    old = session["exercises"][ex_index]["name"]
    learned = _learn("swap_exercise", week_start, "hareketi_yapamiyorum", exercise=old)
    new = training.swap_exercise(session["exercises"], ex_index, db.get_profile(), learning.constraints())
    if session.get("event_id"):
        # Etkinlik planlandığı günde olmayabilir: koç onu başka bir güne taşımış olabilir (sabah kontrolü). Bu
        # yüzden planın haftası ve sonraki hafta aranır.
        end = (date.fromisoformat(week_start) + timedelta(days=13)).isoformat()
        events = tb.call("calendar", "list_events", start=week_start, end=end)["events"]
        ev = next((e for e in events if e["id"] == session["event_id"]), None)
        if ev:
            tb.call("calendar", "update_event", event_id=ev["id"],
                    details={**ev["details"], "exercises": session["exercises"]})
    db.save_plan(week_start, plan)
    return {"old": old, "new": new, "learned": learned}
