"""Örnek veri dosyasını yazar: python scripts/make_sample.py ornek-veri.json

Verinin tamamı UYDURMADIR (rastgele sayı üreteci). Hikâyesi: haftada 4 gün ağırlık çalışan bir öğrenci. 4 ve 11
Aralık cuma günleri yorgun kalkar; koç antrenmanı cumartesiye taşır, o "gün uymuyor" deyip geri alır. Sunum günü
(25 Aralık cuma) yine yorgundur: koç bu kez öğrendiği kurala uyup pazara taşımalıdır.
"""
import json
import random
import sys
from datetime import date, timedelta

START, SHOW_DAY, END = date(2026, 9, 27), date(2026, 12, 25), date(2027, 1, 17)
TIRED = [date(2026, 11, 17), date(2026, 12, 4), date(2026, 12, 11), SHOW_DAY]
NOT_TRAINED = [date(2026, 10, 22), date(2026, 12, 14)]
WEEK = [[0, "09:30", "12:20", "Ders"], [1, "13:30", "16:20", "Ders"], [2, "09:30", "12:20", "Ders"],
        [2, "19:00", "20:30", "Halı saha maçı"], [3, "13:30", "15:20", "Ders"], [4, "09:30", "12:20", "Ders"],
        [5, "12:00", "14:00", "Arkadaş buluşması"]]
START_WEIGHTS = {"bench press": 45, "dambıl bench press": 16, "barbell row": 40, "lat pulldown": 40, "squat": 55,
                 "deadlift": 70, "romanian deadlift": 50, "leg press": 90, "leg curl": 25, "overhead press": 22.5,
                 "lateral raise": 5, "biceps curl": 9, "triceps pushdown": 17.5, "face pull": 12.5}
MEALS = {"breakfast": ["Menemen ve tam buğday ekmeği", "Peynirli yumurtalı kahvaltı", "Sütlü yulaf, muz ve ceviz"],
         "lunch": ["Tavuklu bulgur pilavı ve salata", "Mercimek çorbası, ekmek ve yoğurt", "Nohutlu pilav ve yoğurt"],
         "dinner": ["Izgara köfte, fırın patates ve salata", "Kuru fasulye, pilav ve yoğurt", "Tavuk sote ve bulgur"]}

rnd = random.Random(25)


def sleep_stages(hours: float) -> dict:
    deep, rem = hours * rnd.uniform(0.13, 0.18), hours * rnd.uniform(0.20, 0.25)
    return {"derin": round(deep, 2), "rem": round(rem, 2), "cekirdek": round(hours - deep - rem, 2),
            "uyanik": round(rnd.uniform(0.15, 0.45), 2)}


def day_of(day: date) -> dict:
    t = (day - START).days / (END - START).days                      # 0 -> 1: üç ayda form yavaşça artar
    if day in TIRED:
        hrv, pulse, sleep = rnd.uniform(39, 42), rnd.uniform(63, 65), rnd.uniform(5.2, 5.7)
    else:
        hrv, pulse = rnd.gauss(52 + 6 * t, 3.5), rnd.gauss(60 - 4 * t, 1.1)
        sleep = min(8.8, max(6.3, rnd.gauss(7.4, 0.45)))
    lifts = day.weekday() in (0, 1, 3, 4)
    steps, exercise = max(3500, rnd.gauss(8600, 1900)), max(8, rnd.gauss(68 if lifts else 38, 9))
    morning = {"sleep_hours": round(sleep, 1), "sleep_stages": sleep_stages(sleep), "hrv_ms": round(hrv),
               "resting_hr": round(pulse), "resp_rate": round(rnd.gauss(14.6, 0.4), 1), "steps": round(steps * 0.3),
               "active_kcal": round(steps * 0.012), "exercise_min": round(exercise * 0.15)}
    evening = {"steps": round(steps), "active_kcal": round(steps * 0.035 + exercise * 4), "exercise_min": round(exercise),
               "distance_km": round(steps * 0.00073, 2), "walking_hr": round(rnd.gauss(101 - 5 * t, 2)),
               "flights": max(1, round(rnd.gauss(9, 3))), "stand_min": round(rnd.gauss(130, 20))}
    if day.weekday() in (0, 3):
        morning |= {"weight_kg": round(73.4 + 1.8 * t + rnd.uniform(-0.25, 0.25), 1),
                    "body_fat": round(17.5 - 1.2 * t + rnd.uniform(-0.2, 0.2), 1)}
    if day.weekday() == 6:
        evening |= {"vo2max": round(41 + 2.5 * t + rnd.uniform(-0.2, 0.2), 1), "cardio_recovery": round(rnd.gauss(31 + 4 * t, 1.5))}
    training = None if day in NOT_TRAINED else rnd.choice(["all_reps", "fewer_reps"])
    return {"morning": morning, "evening": evening, "training": training, "water_ml": rnd.choice([1750, 2000, 2250, 2500]),
            "meals": {slot: rnd.choice(names) for slot, names in MEALS.items()}}


days = [START + timedelta(days=i) for i in range((END - START).days + 1)]
sample = {
    "note": "ÖRNEK VERİ: bütün sayılar uydurmadır, gerçek bir kişiye ait değildir.",
    "show_day": SHOW_DAY.isoformat(),
    "profile": {"sex": "male", "age": 22, "height_cm": 178, "weight_kg": 75, "goal": "kas", "training_days": 4,
                "session_minutes": 60, "preferred_hour": 18, "equipment": "salon", "activity": "orta",
                "level": "duzenli", "limitations": []},
    "week": WEEK,
    "start_weights": START_WEIGHTS,
    "told_coach": ["Çarşamba akşamları halı saha maçı var"],
    "undo": {"2026-12-04": "gun_uymuyor", "2026-12-11": "gun_uymuyor"},
    "days": {d.isoformat(): day_of(d) for d in days},
}
if __name__ == "__main__":
    lines = [json.dumps(k) + ": " + json.dumps(v, ensure_ascii=False) for k, v in sample.items() if k != "days"]
    rows = [json.dumps(d) + ": " + json.dumps(v, ensure_ascii=False) for d, v in sample["days"].items()]
    with open(sys.argv[1], "w", encoding="utf-8") as f:                 # her gün bir satır: dosya gözle okunabilsin
        f.write("{" + ",\n".join(lines) + ',\n"days": {\n' + ",\n".join(rows) + "\n}}\n")
