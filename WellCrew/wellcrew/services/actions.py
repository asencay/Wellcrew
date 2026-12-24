"""Eylem kaydı ve geri alma.

Koçun yaptığı her iş eylem kaydına (actions tablosu) yazılır: takvim ve menü değişiklikleri, sohbette yazdığı
antrenman ve öğünler, aklında tuttukları. "Geri al" denince iş tersine çevrilir, eylem 'undone' olur ve seçilen
neden öğrenme mekanizmasına gider. Aynı şeyi (ör. aynı antrenmanı) sonradan değiştiren işler de birlikte geri
alınır; böylece takvim her zaman o işten önceki hâline döner.
"""
from .. import clock, db, memory
from ..clock import nice_time
from ..toolbox import ToolError, get_toolbox
from . import learning, plan_edits


def touched(action: dict) -> set:
    """Eylemin takvimde ve menüde değiştirdiği şeyler: etkinlik numaraları ya da (gün, öğün) çiftleri."""
    p, t = action["payload"], action["action_type"]
    if t == "create_event":
        return {p["event"]["id"]}
    if t == "move_event":
        return {p["event_id"]}
    if t == "change_events":
        return {ch["event_id"] for ch in p["changes"]}
    if t == "change_menu":
        return {(ch["day"], ch["slot"]) for ch in p["changes"]}
    return set()


def later(action: dict) -> list[dict]:
    """Aynı şeyi bu eylemden sonra değiştiren eylemler, yeniden eskiye."""
    mine = touched(action)
    return [a for a in db.list_actions(300) if a["id"] > action["id"] and a["status"] == "done" and touched(a) & mine]


# --- geri alma -------------------------------------------------------------------------------------------

def _reverse(action: dict, tb):
    p, t = action["payload"], action["action_type"]
    try:
        if t == "create_event":
            tb.call("calendar", "delete_event", event_id=p["event"]["id"])
        elif t == "move_event":
            tb.call("calendar", "move_event", event_id=p["event_id"], new_start=p["old_start"], new_end=p["old_end"])
        elif t == "change_events":
            for ch in p["changes"]:
                _restore_event(ch, tb)
        elif t == "create_tasks":
            tb.call("calendar", "delete_task_list", batch_id=p["batch_id"])
        elif t == "change_menu":
            plan_edits.restore_menu(p["changes"], tb)
        elif t == "log":
            db.delete_records(p["workouts"], p["meals"])
        elif t == "checkin":
            db.restore_checkin(p["day"], p["old"])
        elif t == "remember":
            for m in p["memories"]:
                memory.forget(m["id"])
        elif t == "forget":
            for m in p["memories"]:
                memory.put(m)
    except ToolError as e:
        if "bulunamadı" not in str(e):          # etkinlik zaten silinmişse sorun yok
            raise
    if p.get("limitation"):                     # "dizim ağrıyor" ya da "dizim iyileşti": bölge profilde eski hâline döner
        areas = set(db.get_profile()["limitations"] or [])
        areas = areas | {p["limitation"]} if p.get("healed") else areas - {p["limitation"]}
        db.save_profile({"limitations": sorted(areas)})


def _restore_event(change: dict, tb):
    old, event = dict(change["old"]), db.get_event(change["event_id"])
    if "details" in old and event and event["details"].get("note"):        # kullanıcının sonradan yazdığı not kalır
        old["details"] = {**old["details"], "note": event["details"]["note"]}
    tb.call("calendar", "update_event", event_id=change["event_id"], **old)


def undo(action_id: int, reason_code: str, reason_text: str = "", toolbox=None, llm=None, also=()) -> dict:
    """Eylemi geri alır; also: onunla birlikte geri alınacak eylemler. Dönen: {'ok', 'message', 'learned': [yeni kural
    açıklamaları]}."""
    action = db.get_action(action_id)
    if not action:
        return {"ok": False, "message": "Eylem bulunamadı.", "learned": []}
    if action["status"] == "undone":
        return {"ok": False, "message": "Bu eylem zaten geri alınmış.", "learned": []}
    tb = toolbox or get_toolbox()
    linked = [db.get_action(i) for i in [*action["payload"].get("linked", []), *also]]
    for other in [*later(action), *linked]:
        if other and db.get_action(other["id"])["status"] == "done":
            _reverse(other, tb)
            db.mark_undone(other["id"], "linked", "bağlı eylemle birlikte geri alındı")
    _reverse(action, tb)
    db.mark_undone(action_id, reason_code, reason_text)
    learned = [] if reason_code in learning.NOT_COUNTED else learning.learn(action, reason_code, reason_text, llm)
    message = f"Geri aldım: {action['summary']}."
    if learned:
        message += " Bundan sonra: " + "; ".join(learned) + "."
    return {"ok": True, "message": message, "learned": learned}


def link(action_ids: list[int]):
    """Eylemleri birbirine bağlar: biri geri alınınca diğerleri de geri alınır."""
    for aid in action_ids:
        a = db.get_action(aid)
        others = [x for x in action_ids if x != aid]
        db.update_action_payload(aid, {**a["payload"], "linked": others})


# --- eylemin bugünkü durumu ---------------------------------------------------------------------------------

def can_undo(action: dict) -> bool:
    """Geri almanın hâlâ bir anlamı var mı: değişen etkinlik takvimde duruyor ve zamanı geçmemiş."""
    p, t, now = action["payload"], action["action_type"], clock.now().isoformat()[:16]
    if action["status"] != "done" or t == "create_tasks":
        return False
    if t in ("create_event", "move_event", "change_events"):
        if t == "move_event" and p["old_start"] <= now:
            return False
        return any(e and e["end"] > now for e in map(db.get_event, touched(action)))
    if t == "change_menu":
        return any(ch["day"] >= now[:10] for ch in p["changes"])
    return t != "checkin" or p["day"] == now[:10]


def note(action: dict) -> str:
    """Eylemden sonra ne oldu: kullanıcı geri aldı, etkinliği sildi ya da saatini kendisi değiştirdi."""
    if action["status"] == "undone":
        return "birlikte geri alındı" if action["undo_reason_code"] == "linked" else "geri aldın"
    p, t = action["payload"], action["action_type"]
    if t not in ("create_event", "move_event", "change_events"):
        return ""
    events = [e for e in map(db.get_event, touched(action)) if e]
    if not events:
        return "sonra takvimden silindi"
    start = p["event"]["start"] if t == "create_event" else p.get("new_start")
    if start and events[0]["start"] != start and not later(action):
        return "saatini sonra sen değiştirdin"
    return ""


def current(action: dict) -> dict:
    """Taşıma eyleminin şimdiki hâli: kullanıcı antrenmanı sonra başka saate aldıysa metinde son saati yazar."""
    p = action["payload"]
    event = db.get_event(p["event_id"]) if action["action_type"] == "move_event" else None
    if not event:
        return action
    return {**action, "payload": {**p, "new_start": event["start"], "new_end": event["end"]},
            "summary": action["summary"].replace(nice_time(p["new_start"]), nice_time(event["start"]))}
