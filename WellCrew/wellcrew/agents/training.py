"""Antrenman ajanı: haftalık antrenman programı, ilerleme (progressive overload) ve hafif hafta.

Kurallar: ACSM 2009 (ağırlık artışı %2-10), DSÖ 2020 (haftada 150 dk aerobik, 2 gün kas güçlendirme).
Hareketi ekipmana, öğrenilmiş kurallara (yapamadığın hareketler) ve zorlanan bölgelere (diz, bel, omuz ...) göre seçer.
Yeni başlayanlara ayrı yol: haftada en çok 3 gün, kolay hareketler, 2 set, her hafta biraz artan kardiyo.
"""
import math
import re

from .. import catalog
from ..rule_parser import fold

DAY_PATTERNS = {1: [2], 2: [0, 3], 3: [0, 2, 4], 4: [0, 1, 3, 4], 5: [0, 1, 2, 4, 5], 6: [0, 1, 2, 3, 4, 5]}
CARDIO_TITLE = "Tempolu yürüyüş ya da hafif koşu"
LOW_IMPACT_TITLE = "Eklem dostu kardiyo: bisiklet, yüzme ya da düz yolda yürüyüş"
WHO_MINUTES = 150                          # DSÖ: haftada en az 150 dakika orta şiddette aerobik
BEGINNER_START, BEGINNER_STEP = 60, 20     # yeni başlayan 60 dakikayla başlar, her hafta 20 dakika artırır


def is_beginner(profile: dict) -> bool:
    return profile.get("level") == "yeni"


def aerobic_goal(profile: dict, last_week: float = 0) -> int:
    """Haftalık aerobik hedefi (dakika). Yeni başlayan, geçen hafta yaptığının biraz üstünü hedefler."""
    if not is_beginner(profile):
        return WHO_MINUTES
    return min(WHO_MINUTES, max(BEGINNER_START, 5 * round((last_week + BEGINNER_STEP) / 5)))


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


def not_allowed(profile: dict, cons: dict) -> set:
    """Programa girmeyecek hareketler: kullanıcının yapamadıkları ve zorlanan bölgelerine yük bindirenler."""
    return set(cons["exclude_exercises"]) | catalog.risky(profile.get("limitations"))


def template_of(name: str) -> str | None:
    """'göğüs antrenmanı' -> 'chest'. Yürüyüş ya da esneme gibi kuvvet olmayan seanslarda None."""
    text = fold(name).strip()
    if re.search(catalog.NOT_STRENGTH, text):
        return None
    return next((key for key, words in catalog.FOCUS.items() if re.search(words, text)), None)


def exercises_of(key: str, profile: dict, cons: dict, toolbox, deload=False) -> list[dict]:
    """Bir programın hareketleri: ekipmana ve sakatlığa uygun olanlar, son kayda göre set, tekrar ve ağırlıkla."""
    equipment, excluded = profile.get("equipment", "salon"), not_allowed(profile, cons)
    exercises, used = [], set()
    for options in catalog.SESSIONS[key]["slots"]:
        name = pick(options, equipment, excluded, used)
        if not name:
            continue
        used.add(name)
        info = catalog.EXERCISES[name]
        sets, reps = 2 if is_beginner(profile) else info["sets"], info["reps"]
        last = toolbox.call("health", "last_performance", exercise=name)["last"]
        weight, note = progression(last, reps)
        if deload:
            sets = max(2, sets - 1)
            weight = round_to(weight * 0.9) if weight else None
            note = "Hafif hafta: set sayısı ve ağırlık azaltıldı."
        alternatives = [o for o in options if o != name and allowed(o, equipment, excluded)]
        exercises.append({"name": name, "sets": sets, "reps": reps, "unit": info.get("unit", "tekrar"),
                          "weight_kg": weight, "note": note, "alternatives": alternatives})
    return exercises


def plan_week(profile: dict, cons: dict, toolbox, deload=False, fixes: dict | None = None, last_week=0) -> dict:
    """last_week: geçen haftanın aerobik dakikası (yeni başlayanın hedefi buna göre artar)."""
    fixes = fixes or {}
    beginner = is_beginner(profile)
    splits = catalog.BEGINNER_SPLITS if beginner else catalog.SPLITS
    n = min(max(splits), max(1, int(profile.get("training_days", 3))))
    sessions = []
    for i, key in enumerate(splits[n]):
        tpl = catalog.SESSIONS[key]
        sessions.append({"kind": "training", "key": key, "seq": i, "title": tpl["title"] + (" (hafif)" if deload else ""),
                         "heavy": tpl["heavy"] and not deload, "minutes": int(profile.get("session_minutes", 60)),
                         "exercises": exercises_of(key, profile, cons, toolbox, deload)})
    total = max(aerobic_goal(profile, last_week), fixes.get("cardio_minutes", 0))
    count = 3 if beginner else min(5, max(2, 7 - n))
    per = int(math.ceil(total / count / 5) * 5)
    joints = {"diz", "bel", "ayak_bilegi"} & set(profile.get("limitations") or [])
    title, move = (LOW_IMPACT_TITLE, "bisiklet ya da yürüyüş") if joints else (CARDIO_TITLE, "tempolu yürüyüş")
    for j in range(count):
        sessions.append({"kind": "cardio", "key": "cardio", "seq": n + j, "title": title, "heavy": False,
                         "minutes": per, "exercises": [{"name": move, "sets": None, "reps": None,
                                                        "unit": "dakika", "weight_kg": None, "alternatives": [],
                                                        "note": "Konuşabilirsin ama şarkı söyleyemezsin (orta şiddet)."}]})
    return {"deload": deload, "training_days": n, "sessions": sessions,
            "aerobic_minutes": per * count, "strength_days": n}


def swap_exercise(exercises: list[dict], index: int, profile: dict, cons: dict) -> str | None:
    """Listedeki bir hareketi aynı kas grubundan izin verilen başka bir hareketle değiştirir; yeni adını döndürür."""
    ex = exercises[index]
    used = {e["name"] for e in exercises}
    options = [ex["name"]] + (ex.get("alternatives") or [])
    new = pick(options, profile.get("equipment", "salon"), not_allowed(profile, cons) | {ex["name"]}, used)
    if not new:
        return None
    info = catalog.EXERCISES[new]
    exercises[index] = {"name": new, "sets": ex.get("sets") or info["sets"], "reps": info["reps"],
                        "unit": info.get("unit", "tekrar"), "weight_kg": None,
                        "note": "Değiştirilen hareket: rahat bir ağırlıkla başla.",
                        "alternatives": [o for o in ex.get("alternatives") or [] if o != new]}
    return new


def avoid_risky(exercises: list[dict], profile: dict, cons: dict) -> tuple[list[dict], list[tuple]]:
    """Zorlanan bölgelere yük bindiren hareketleri değiştirir. Dönen: (yeni liste, [(eski, yeni ya da None)])."""
    out, changes = [dict(e) for e in exercises], []
    risky = catalog.risky(profile.get("limitations"))
    for i, ex in enumerate(out):
        if ex["name"] in risky:
            changes.append((ex["name"], swap_exercise(out, i, profile, cons)))
    removed = {old for old, new in changes if new is None}         # yerine konacak hareket yoksa programdan çıkar
    return [e for e in out if e["name"] not in removed], changes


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
