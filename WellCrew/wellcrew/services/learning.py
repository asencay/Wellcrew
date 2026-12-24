"""Öğrenme mekanizması: geri almalardan kural çıkarır.

Kullanıcı bir eylemi geri alırken bir sebep seçer. Sebep ve eylemin bağlamı (gün, saat,
yemek, hareket) 'feedback' tablosuna yazılır. Aynı sebep aynı bağlamda LEARN_THRESHOLD kez
tekrarlanınca bir kural öğrenilir ve uzun süreli hafızaya yazılır (memory.py). Ajanlar sonraki
kararlarında constraints() ile bu kuralları okur. Başarı ölçüsü: haftalık geri alma oranının düşmesi.
"""
from collections import Counter
from datetime import date, datetime

from .. import config, db, memory
from ..clock import WEEKDAYS, monday_of
from .calendar import slot_of

REASONS = {
    "saat_uymuyor": "Saat uymuyor",
    "gun_uymuyor": "Gün uymuyor",
    "iyi_hissediyorum": "Kendimi iyi hissediyorum",
    "yemegi_sevmiyorum": "Bu yemeği sevmiyorum",
    "hareketi_yapamiyorum": "Bu hareketi yapamıyorum",
    "gerek_yok": "Gerek yoktu",
    "diger": "Diğer (kendim yazacağım)",
}
NOT_COUNTED = {"replan"}          # yeniden planlamada sistemin kendi geri aldıkları oranı etkilemez
# Planı değiştiren işler; sohbette yazılan kayıtlar ve hatıralar geri alma oranına girmez
PLAN_ACTIONS = {"create_event", "move_event", "change_events", "create_tasks", "change_menu"}

SLOTS = {"morning": "sabah", "afternoon": "öğleden sonra", "evening": "akşam"}
OFFSET_STEP = -5                  # "iyi hissediyorum" her seferinde eşiği 5 puan düşürür
OFFSET_MIN = -15


def memory_enabled() -> bool:
    return db.get_setting("memory_enabled", True)


def context_of(action: dict) -> dict:
    """Eylemden öğrenmede kullanılacak bağlam: hangi gün, hangi saat, hangi yemek ya da hareket."""
    p = action["payload"]
    ts = p.get("new_start") or (p.get("event") or {}).get("start")
    ctx = {"action_type": action["action_type"], "routine": action["routine"]}
    if ts:
        dt = datetime.fromisoformat(ts)
        ctx.update(weekday=dt.weekday(), hour=dt.hour, slot=slot_of(dt.hour))
    for key in ("dish", "exercise"):
        if p.get(key):
            ctx[key] = p[key]
    return ctx


def rules(rule_type: str | None = None) -> list[dict]:
    """Öğrenilmiş kurallar: [{'id', 'text', 'rule_type', 'params'}], eskiden yeniye."""
    return [r for r in memory.recall("kural") if rule_type in (None, r["rule_type"])]


def _has_rule(rule_type, key, value):
    return any(r["params"].get(key) == value for r in rules(rule_type))


def _add(rule_type, params, text):
    """Kuralı hafızaya yazar. Aynı kural ikinci kez yazılmaz; yalnız hazırlık eşiği her seferinde 5 puan daha iner."""
    if rule_type == "readiness_offset" or text not in [r["text"] for r in rules(rule_type)]:
        memory.add("kural", text, rule_type=rule_type, params=params)
    return text


def learn(action: dict, reason_code: str, reason_text: str = "", llm=None) -> list[str]:
    """Geri almayı kaydeder; yeni kural oluştuysa kuralların Türkçe açıklamalarını döndürür."""
    ctx = context_of(action)
    db.add_feedback(action["id"], reason_code, ctx)
    learned = []

    if reason_code == "saat_uymuyor" and "slot" in ctx:
        same = [f for f in db.feedback_by_code(reason_code) if f["context"].get("slot") == ctx["slot"]]
        avoided = {r["params"]["slot"] for r in rules("avoid_slot") if r["params"].get("weekday") is None}
        if (len(same) >= config.LEARN_THRESHOLD and ctx["slot"] not in avoided
                and len(avoided) < len(SLOTS) - 1):
            learned.append(_add("avoid_slot", {"slot": ctx["slot"]},
                                f"{SLOTS[ctx['slot']].capitalize()} saatlerine antrenman koyma"))

    elif reason_code == "gun_uymuyor" and "weekday" in ctx:
        same = [f for f in db.feedback_by_code(reason_code) if f["context"].get("weekday") == ctx["weekday"]]
        avoided = {r["params"]["weekday"] for r in rules("avoid_weekday")}
        if len(same) >= config.LEARN_THRESHOLD and ctx["weekday"] not in avoided and len(avoided) < 3:
            learned.append(_add("avoid_weekday", {"weekday": ctx["weekday"]},
                                f"{WEEKDAYS[ctx['weekday']]} günlerine antrenman koyma"))

    elif reason_code == "iyi_hissediyorum":
        if readiness_offset() > OFFSET_MIN:
            learned.append(_add("readiness_offset", {"delta": OFFSET_STEP},
                                "Hazırlık eşiğini 5 puan düşür (kendini iyi hissettiğini söyledin)"))

    elif reason_code == "yemegi_sevmiyorum" and ctx.get("dish"):
        if not _has_rule("exclude_food", "food", ctx["dish"]):
            learned.append(_add("exclude_food", {"food": ctx["dish"]}, f"'{ctx['dish']}' yemeğini menüye koyma"))

    elif reason_code == "hareketi_yapamiyorum" and ctx.get("exercise"):
        if not _has_rule("exclude_exercise", "exercise", ctx["exercise"]):
            learned.append(_add("exclude_exercise", {"exercise": ctx["exercise"]},
                                f"'{ctx['exercise']}' hareketini programa koyma"))

    elif reason_code == "diger" and reason_text.strip():
        rule = rule_from_text(reason_text, llm)
        if rule:
            learned.append(rule)
    return learned


def rule_from_text(text: str, llm=None):
    """Serbest yazılmış sebebi dil modeliyle bir kurala çevirir (ör. "9'dan önce olmasın")."""
    from ..llm import get_llm
    from ..schemas import FeedbackRule
    llm = llm or get_llm()
    messages = [
        {"role": "system", "content":
            "The user of a fitness coach app wrote, in Turkish, why they undid an action or what they want the "
            "coach to remember. Turn it into ONE scheduling or menu rule. rule_type options: earliest_hour (no workouts before "
            "this hour, value = hour 0-23), latest_start_hour (no workouts starting after this hour), "
            "avoid_weekday (value = 0 Monday ... 6 Sunday), avoid_slot (value = morning, afternoon or evening), "
            "exclude_food (value = food name in Turkish), exclude_exercise (value = exercise name), "
            "none (no clear rule). weekday: 0 Monday ... 6 Sunday if the avoid_slot rule is only for that day, else null. "
            "A regular activity blocks its own time only: 'Pazartesi akşamları futbol oynuyorum' = avoid_slot, evening, "
            "weekday 0. Liking one time is not a rule against the others: 'Akşamları tercih ederim' = none. "
            "Never invent a rule the text does not state."},
        {"role": "user", "content": text},
    ]
    try:
        r = llm.structured(messages, FeedbackRule)
    except Exception:
        return None
    v = (r.value or "").strip()
    if r.rule_type == "none" or not v:
        return None
    try:
        if r.rule_type in ("earliest_hour", "latest_start_hour"):
            hour = int(float(v))
            if not 0 <= hour <= 23:
                return None
            word = "önce" if r.rule_type == "earliest_hour" else "sonra"
            return _add(r.rule_type, {"hour": hour}, f"Saat {hour}:00'dan {word} antrenman koyma")
        if r.rule_type == "avoid_weekday":
            day = int(float(v))
            return _add("avoid_weekday", {"weekday": day}, f"{WEEKDAYS[day]} günlerine antrenman koyma")
        if r.rule_type == "avoid_slot" and v in SLOTS:
            slot = SLOTS[v].capitalize() if r.weekday is None else f"{WEEKDAYS[r.weekday]} {SLOTS[v]}"
            return _add("avoid_slot", {"slot": v, "weekday": r.weekday}, f"{slot} saatlerine antrenman koyma")
        if r.rule_type == "exclude_food":
            return _add("exclude_food", {"food": v.lower()}, f"'{v}' içeren yemekleri menüye koyma")
        if r.rule_type == "exclude_exercise":
            return _add("exclude_exercise", {"exercise": v.lower()}, f"'{v}' hareketini programa koyma")
    except (ValueError, IndexError):
        return None
    return None


def readiness_offset() -> int:
    total = sum(r["params"]["delta"] for r in rules("readiness_offset"))
    return max(OFFSET_MIN, total)


def constraints(learned: bool = True) -> dict:
    """Ajanların uyması gereken öğrenilmiş kurallar. Bellek kapalıysa ya da learned=False ise varsayılanlar döner."""
    c = {"earliest_hour": config.DAY_START_HOUR, "latest_start_hour": config.DAY_END_HOUR - 1,
         "avoid_weekdays": set(), "avoid_slots": set(), "avoid_day_slots": set(), "readiness_offset": 0,
         "exclude_foods": set(), "exclude_exercises": set()}
    if not learned or not memory_enabled():
        return c
    for r in rules():
        p = r["params"]
        if r["rule_type"] == "earliest_hour":
            c["earliest_hour"] = max(c["earliest_hour"], p["hour"])
        elif r["rule_type"] == "latest_start_hour":
            c["latest_start_hour"] = min(c["latest_start_hour"], p["hour"])
        elif r["rule_type"] == "avoid_weekday":
            c["avoid_weekdays"].add(p["weekday"])
        elif r["rule_type"] == "avoid_slot" and p.get("weekday") is None:
            c["avoid_slots"].add(p["slot"])
        elif r["rule_type"] == "avoid_slot":                      # yalnız bir gün: (0, "evening") = pazartesi akşamı
            c["avoid_day_slots"].add((p["weekday"], p["slot"]))
        elif r["rule_type"] == "exclude_food":
            c["exclude_foods"].add(p["food"])
        elif r["rule_type"] == "exclude_exercise":
            c["exclude_exercises"].add(p["exercise"])
    c["readiness_offset"] = readiness_offset()
    return c


def undo_rate_by_week(actions=None) -> list[dict]:
    """Her hafta için: kaç eylem yapıldı, kaçı geri alındı, oran."""
    actions = db.list_actions(limit=100000) if actions is None else actions
    weeks = Counter()
    undone = Counter()
    for a in actions:
        if a["undo_reason_code"] in NOT_COUNTED or a["action_type"] not in PLAN_ACTIONS:
            continue
        week = monday_of(date.fromisoformat(a["payload"].get("week_of") or a["ts"][:10])).isoformat()
        weeks[week] += 1
        if a["status"] == "undone":
            undone[week] += 1
    return [{"week": w, "actions": weeks[w], "undone": undone[w],
             "rate": round(undone[w] / weeks[w], 3) if weeks[w] else 0.0} for w in sorted(weeks)]
