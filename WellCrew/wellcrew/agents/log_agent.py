"""Kayıt ajanı: "bench press 60 kg 3x8 yaptım" gibi Türkçe cümleleri antrenman ya da öğün kaydına çevirir.

1. algıla: kullanıcının cümlesi
2. düşün: dil modeli cümleyi forma (Entry şeması) döker; birkaç çözülmüş örnek (few-shot) görür
3. karar ver: eksik bilgi var mı? Varsa sorar.
4. yap: Sağlık verisi MCP sunucusuyla kaydeder; yiyeceklerin yaklaşık kalorisini ekler.
Colab'daki ilk sürümden (Sprint 1) taşındı.
"""
from datetime import date, timedelta

from .. import db
from ..catalog import MEAL_SLOTS
from ..clock import nice_date
from ..schemas import Entry, Exercise, Food
from . import nutrition

SYSTEM_PROMPT = """You are the logging agent of WellCrew, a personal fitness and nutrition coach.
The user writes short messages in Turkish about workouts and meals.
Turn each message into JSON that follows the schema. Rules:
1. type: "workout" if the user did physical exercise, "meal" if they ate or drank something, "other" for anything else (feelings, pain, questions, future plans).
2. day_offset: 0 for today or when no day is given, -1 for "dün", -2 for "önceki gün" or "evvelsi gün".
3. meal: "breakfast" (kahvaltı, sabah), "lunch" (öğle), "dinner" (akşam yemeği), "snack" (ara öğün, atıştırmalık); null if no meal time is given or the message is not a meal.
4. exercises: one item per exercise. name: a short lowercase noun as the user wrote it, e.g. "koşu", "yüzme", "bench press". weight_kg: load in kilograms. sets and reps: "3x8", "3 set 8 tekrar" and "8'li 3 set" all mean sets=3, reps=8. duration_min: minutes ("yarım saat" = 30, "1 saat" = 60). distance_km: kilometres ("5 km" = 5, "3000 metre" = 3).
5. foods: one item per food or drink. name: a short lowercase Turkish name, e.g. "mercimek çorbası". amount and unit only when the user gives a quantity: "4 dilim karpuz" gives amount 4, unit "dilim"; "150 gram tavuk" gives amount 150, unit "g"; "bir bardak süt" gives amount 1, unit "bardak"; "5 ceviz" gives amount 5, unit "adet".
6. Use null for every value the user did not say. Never guess or invent numbers.
7. If the message is not about a workout or a meal, use type "other" and empty lists."""


def _ex(name, weight_kg=None, sets=None, reps=None, duration_min=None, distance_km=None):
    return Exercise(name=name, weight_kg=weight_kg, sets=sets, reps=reps, duration_min=duration_min,
                    distance_km=distance_km)


def _food(name, amount=None, unit=None):
    return Food(name=name, amount=amount, unit=unit)


def _entry(type, day_offset=0, meal=None, exercises=(), foods=()):
    return Entry(type=type, day_offset=day_offset, meal=meal, exercises=list(exercises), foods=list(foods))


# Modele gösterilen çözülmüş örnekler. Test setinde OLMAMALI (yoksa ölçüm hileli olur).
FEW_SHOT = [
    ("Dün akşam 20 dakika bisiklet sürdüm, sonra 12'li 3 set 30 kiloyla leg curl yaptım",
     _entry("workout", day_offset=-1, exercises=[_ex("bisiklet", duration_min=20),
                                                _ex("leg curl", weight_kg=30, sets=3, reps=12)])),
    ("Kahvaltıda 2 haşlanmış yumurta, bir dilim peynir ve çay",
     _entry("meal", meal="breakfast", foods=[_food("haşlanmış yumurta", 2, "adet"), _food("peynir", 1, "dilim"),
                                              _food("çay")])),
    ("Bugün deadlift çalıştım", _entry("workout", exercises=[_ex("deadlift")])),
    ("Yarın spora gitmeyi düşünüyorum", _entry("other")),
]


def build_messages(sentence, few_shot=True):
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    if few_shot:
        for example, answer in FEW_SHOT:
            messages.append({"role": "user", "content": example})
            messages.append({"role": "assistant", "content": answer.model_dump_json()})
    messages.append({"role": "user", "content": sentence})
    return messages


def parse(sentence: str, llm, few_shot=True) -> Entry:
    return llm.structured(build_messages(sentence, few_shot), Entry, num_predict=512)


def find_missing(e: Entry):
    """Kayıt için eksik bilgi varsa sorulacak soruyu, yoksa None döndürür."""
    if e.type == "workout":
        if not e.exercises:
            return "Hangi hareketi yaptın?"
        for x in e.exercises:
            has_sets = x.sets is not None and x.reps is not None
            has_cardio = x.duration_min is not None or x.distance_km is not None
            if not (has_sets or has_cardio):
                return (f"{x.name}: kaç set ve kaç tekrar yaptın? Ağırlık kullandıysan kaç kilo? "
                        "(Koşu gibi bir hareketse süreyi ya da mesafeyi yaz.)")
    if e.type == "meal" and not e.foods:
        return "Ne yedin ya da içtin?"
    return None


def save(e: Entry, toolbox, today: date) -> tuple[list[str], int]:
    """Kayıtları yazar. Dönen: (yazılanlar, eylem numarası). Eylem kaydı sayesinde kayıt geri alınabilir."""
    day = (today + timedelta(days=e.day_offset)).isoformat()
    lines, workouts, meals = [], [], []
    for x in e.exercises:
        r = toolbox.call("health", "log_workout", date=day, name=x.name, weight_kg=x.weight_kg, sets=x.sets,
                         reps=x.reps, duration_min=x.duration_min, distance_km=x.distance_km)
        workouts.append(r["id"])
        parts = [f"{x.weight_kg:g} kg" if x.weight_kg else "", f"{x.sets}x{x.reps}" if x.sets and x.reps else "",
                 f"{x.duration_min:g} dk" if x.duration_min else "", f"{x.distance_km:g} km" if x.distance_km else ""]
        lines.append(f"{x.name} " + " ".join(p for p in parts if p))
    for f in e.foods:
        info = nutrition.lookup_food(f.name, f.amount, f.unit)
        r = toolbox.call("health", "log_meal", date=day, name=f.name, meal=e.meal, amount=f.amount, unit=f.unit,
                         kcal=info["kcal"] if info else None, protein_g=info["protein_g"] if info else None)
        meals.append(r["id"])
        qty = f"{f.amount:g} {f.unit or ''} ".strip() + " " if f.amount else ""
        lines.append(f"{qty}{f.name}" + (f" (~{info['kcal']} kcal, {info['protein_g']:g} g protein)" if info else ""))
    what = "Antrenmanını" if workouts else "Yediklerini"
    summary = (f"{what} kaydettim: {'; '.join(lines)}" + (f" ({nice_date(day)})" if e.day_offset else ""))
    action = db.log_action("sohbet", "Kayıt ajanı", "log", summary, "Sohbette sen yazdın.",
                           {"workouts": workouts, "meals": meals, "week_of": today.isoformat()})
    return lines, action


def handle(sentence: str, toolbox, llm, today: date) -> dict:
    """Bir mesajı işler. Eksik bilgi varsa soruyu döndürür ve cümleyi bekletir; cevap gelince birleştirir.
    Kayıt yapıldıysa sonuçta 'action_ids' de olur."""
    pending = db.get_setting("pending_log")
    text = f"{pending}. {sentence}" if pending else sentence
    try:
        e = parse(text, llm)
    except Exception:
        db.set_setting("pending_log", None)
        return {"reply": "Bunu anlayamadım, başka türlü yazar mısın? Örnek: 'Bench press 60 kg 3x8 yaptım'.",
                "saved": False}
    question = find_missing(e)
    if question and not pending:
        db.set_setting("pending_log", sentence)
        return {"reply": question, "saved": False, "entry": e.model_dump()}
    db.set_setting("pending_log", None)
    if e.type == "other":
        return {"reply": "Bunu antrenman ya da öğün olarak anlamadım, kaydetmedim.", "saved": False}
    lines, action = save(e, toolbox, today)
    when = {0: "bugün", -1: "dün", -2: "önceki gün"}.get(e.day_offset, f"{-e.day_offset} gün önce")
    slot = f" ({MEAL_SLOTS[e.meal].lower()})" if e.meal else ""
    box = "Su" if all(f.name == "su" for f in e.foods) else "Yemek"
    reply = (f"Kaydettim, {when}{slot}:\n" + "\n".join(f"- {line}" for line in lines)
             + ("\n\nTakvim > Antrenmanlarım'da görebilirsin." if e.type == "workout"
                else f"\n\nAna sayfadaki {box} kutusunda görebilirsin."))
    return {"reply": reply, "saved": True, "entry": e.model_dump(), "action_ids": [action]}
