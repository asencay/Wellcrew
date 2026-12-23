"""Eylemleri geri alma.

Ajanların her değişikliği eylem kaydına (actions) yazılır. Kullanıcı "Geri al" deyip bir sebep
seçince değişiklik takvimde tersine çevrilir, eylem 'undone' olur ve öğrenme mekanizmasına
haber verilir. Birbirine bağlı eylemler (ör. ağır antrenmanı taşıma + bugüne hafif seans) birlikte
geri alınır.
"""
from .. import db
from ..clock import nice_time
from ..toolbox import ToolError, get_toolbox
from . import learning


def _reverse(action: dict, tb):
    p, t = action["payload"], action["action_type"]
    try:
        if t == "create_event":
            tb.call("calendar", "delete_event", event_id=p["event"]["id"])
        elif t == "move_event":
            tb.call("calendar", "move_event", event_id=p["event_id"], new_start=p["old_start"], new_end=p["old_end"])
        elif t == "change_events":
            for ch in p["changes"]:
                tb.call("calendar", "update_event", event_id=ch["event_id"], **ch["old"])
            if p.get("limitation"):             # "dizim ağrıyor" diye yapılan değişiklik: bölgeyi profilden de çıkar
                left = [a for a in db.get_profile()["limitations"] or [] if a != p["limitation"]]
                db.save_profile({"limitations": left})
        elif t == "create_tasks":
            tb.call("calendar", "delete_task_list", batch_id=p["batch_id"])
    except ToolError as e:
        if "bulunamadı" not in str(e):          # etkinlik zaten silinmişse sorun yok
            raise


def undo(action_id: int, reason_code: str, reason_text: str = "", toolbox=None, llm=None) -> dict:
    """Eylemi geri alır. Dönen: {'ok', 'message', 'learned': [yeni kural açıklamaları]}."""
    action = db.get_action(action_id)
    if not action:
        return {"ok": False, "message": "Eylem bulunamadı.", "learned": []}
    if action["status"] == "undone":
        return {"ok": False, "message": "Bu eylem zaten geri alınmış.", "learned": []}
    tb = toolbox or get_toolbox()
    _reverse(action, tb)
    db.mark_undone(action_id, reason_code, reason_text)
    for linked_id in action["payload"].get("linked", []):
        linked = db.get_action(linked_id)
        if linked and linked["status"] == "done":
            _reverse(linked, tb)
            db.mark_undone(linked_id, "linked", "bağlı eylemle birlikte geri alındı")
    learned = [] if reason_code in learning.NOT_COUNTED else learning.learn(action, reason_code, reason_text, llm)
    message = f"Geri aldım: {action['summary']}."
    if learned:
        message += " Bundan sonra: " + "; ".join(learned) + "."
    return {"ok": True, "message": message, "learned": learned}


def current(action: dict) -> dict:
    """Taşıma eyleminin şimdiki hâli: kullanıcı antrenmanı sonra başka saate aldıysa metinde son saati yazar."""
    p = action["payload"]
    event = db.get_event(p["event_id"]) if action["action_type"] == "move_event" else None
    if not event:
        return action
    return {**action, "payload": {**p, "new_start": event["start"], "new_end": event["end"]},
            "summary": action["summary"].replace(nice_time(p["new_start"]), nice_time(event["start"]))}


def link(action_ids: list[int]):
    """Eylemleri birbirine bağlar: biri geri alınınca diğerleri de geri alınır."""
    for aid in action_ids:
        a = db.get_action(aid)
        others = [x for x in action_ids if x != aid]
        db.update_action_payload(aid, {**a["payload"], "linked": others})
