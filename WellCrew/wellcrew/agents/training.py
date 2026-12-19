"""Antrenman ajanı: haftalık antrenman programı, ilerleme (progressive overload) ve hafif hafta.

Kurallar: ACSM 2009 (ağırlık artışı %2-10), DSÖ 2020 (haftada 150 dk aerobik, 2 gün kas güçlendirme).
Ekipmana ve öğrenilmiş kurallara (yapamadığın hareketler) göre hareket seçer.
"""
import math

from .. import catalog

DAY_PATTERNS = {1: [2], 2: [0, 3], 3: [0, 2, 4], 4: [0, 1, 3, 4], 5: [0, 1, 2, 4, 5], 6: [0, 1, 2, 3, 4, 5]}
CARDIO_TITLE = "Tempolu yürüyüş ya da hafif koşu"


def round_to(x, step=1.25):
    return round(round(x / step) * step, 2)


def allowed(name: str, equipment: str, excluded: set) -> bool:
    info = catalog.EXERCISES[name]
    return (catalog.EQUIPMENT_LEVEL[info["equipment"]] <= catalog.EQUIPMENT_LEVEL[equipment]
            and name not in excluded)


def pick(options, equipment, excluded, used):
    for name in options:
        if allowed(name, equipment, excluded) and name not in used:
            return name
    group = catalog.EXERCISES[options[0]]["group"]
    for name, info in catalog.EXERCISES.items():          # yedeklerin hepsi elendiyse aynı kas grubundan biri
        if info["group"] == group and allowed(name, equipment, excluded) and name not in used:
            return name
    return None


def progression(last: dict | None, target_reps: int):
    """Son kayda göre bu haftanın ağırlığı ve açıklaması."""
    if not last or not last.get("weight_kg"):
        return None, "İlk kez: 2-3 tekrar yedekte kalacak bir ağırlık seç."
    w, reps = last["weight_kg"], last.get("reps") or 0
    if reps >= target_reps:
        new = w + max(1.25, round_to(w * 0.05, 2.5))
        return new, f"Son kayıt {w:g} kg x {reps}: hedefe ulaştın, ağırlığı {new:g} kg yaptım (%2-10 kuralı)."
    return w, f"Son kayıt {w:g} kg x {reps}: hedef tekrara ulaşınca artıracağım."


def plan_week(profile: dict, cons: dict, toolbox, deload=False, fixes: dict | None = None) -> dict:
    fixes = fixes or {}
    n = min(6, max(1, int(profile.get("training_days", 3))))
    equipment = profile.get("equipment", "salon")
    excluded = set(cons["exclude_exercises"])
    sessions = []
    for i, key in enumerate(catalog.SPLITS[n]):
        tpl = catalog.SESSIONS[key]
        exercises, used = [], set()
        for options in tpl["slots"]:
            name = pick(options, equipment, excluded, used)
            if not name:
                continue
            used.add(name)
            info = catalog.EXERCISES[name]
            sets, reps = info["sets"], info["reps"]
            last = toolbox.call("health", "last_performance", exercise=name)["last"]
            weight, note = progression(last, reps)
            if deload:
                sets = max(2, sets - 1)
                weight = round_to(weight * 0.9) if weight else None
                note = "Hafif hafta: set sayısı ve ağırlık azaltıldı."
            alternatives = [o for o in options if o != name and allowed(o, equipment, excluded)]
            exercises.append({"name": name, "sets": sets, "reps": reps, "unit": info.get("unit", "tekrar"),
                              "weight_kg": weight, "note": note, "alternatives": alternatives})
        sessions.append({"kind": "training", "key": key, "seq": i, "title": tpl["title"] + (" (hafif)" if deload else ""),
                         "heavy": tpl["heavy"] and not deload, "minutes": int(profile.get("session_minutes", 60)),
                         "exercises": exercises})
    # DSÖ: haftada en az 150 dakika orta şiddette aerobik
    total = max(150, fixes.get("cardio_minutes", 150))
    count = min(5, max(2, 7 - n))
    per = int(math.ceil(total / count / 5) * 5)
    for j in range(count):
        sessions.append({"kind": "cardio", "key": "cardio", "seq": n + j, "title": CARDIO_TITLE, "heavy": False,
                         "minutes": per, "exercises": [{"name": "tempolu yürüyüş", "sets": None, "reps": None,
                                                        "unit": "dakika", "weight_kg": None, "alternatives": [],
                                                        "note": "Konuşabilirsin ama şarkı söyleyemezsin (orta şiddet)."}]})
    return {"deload": deload, "training_days": n, "sessions": sessions,
            "aerobic_minutes": per * count, "strength_days": n}


def swap_exercise(session: dict, ex_index: int, cons: dict, equipment: str) -> str | None:
    """Bir hareketi aynı kas grubundan izin verilen başka bir hareketle değiştirir."""
    ex = session["exercises"][ex_index]
    used = {e["name"] for e in session["exercises"]}
    options = ex.get("alternatives", []) + [ex["name"]]
    new = pick(options, equipment, set(cons["exclude_exercises"]) | {ex["name"]}, used)
    if not new:
        return None
    info = catalog.EXERCISES[new]
    session["exercises"][ex_index] = {"name": new, "sets": info["sets"], "reps": info["reps"],
                                      "unit": info.get("unit", "tekrar"), "weight_kg": None,
                                      "note": "Değiştirilen hareket: rahat bir ağırlıkla başla.",
                                      "alternatives": [o for o in ex.get("alternatives", []) if o != new]}
    return new


def deload_details(details: dict) -> dict:
    """Takvimdeki bir antrenmanın ayrıntılarını hafif haftaya çevirir: set 3 -> 2, ağırlık -%10."""
    out = dict(details)
    out["exercises"] = []
    for e in details.get("exercises", []):
        e = dict(e)
        if e.get("sets"):
            e["sets"] = max(2, e["sets"] - 1)
        if e.get("weight_kg"):
            e["weight_kg"] = round_to(e["weight_kg"] * 0.9)
        e["note"] = "Hafif hafta: set ve ağırlık azaltıldı."
        out["exercises"].append(e)
    out["deload"] = True
    return out
