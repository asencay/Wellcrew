"""Sağlık verisi işlemleri. Sağlık verisi MCP sunucusu bu fonksiyonları araç olarak sunar.

Örnek veri modu kapalıyken örnek (demo) kayıtlar okunmaz: uydurma sayılar gerçek ölçüm gibi görünmesin ve
hazırlık skorunun ortalamasına karışmasın.
"""
from datetime import date, timedelta
from statistics import mean

from .. import db
from ..catalog import CARDIO

CARDIO_NAMES = set(CARDIO) | {"tempolu yürüyüş", "HIIT"}


def log_workout(date: str, name: str, weight_kg=None, sets=None, reps=None, duration_min=None,
                distance_km=None, source="chat") -> dict:
    wid = db.add_workout(date, name, weight_kg, sets, reps, duration_min, distance_km, source)
    return {"id": wid, "date": date, "name": name}


def log_meal(date: str, meal, name: str, amount=None, unit=None, kcal=None, protein_g=None,
             source="chat") -> dict:
    mid = db.add_meal(date, meal, name, amount, unit, kcal, protein_g, source)
    return {"id": mid, "date": date, "name": name}


def get_metrics(start: str, end: str) -> list:
    return db.without_demo(db.metrics_between(start, end))


def get_workouts(start: str, end: str) -> list:
    return db.without_demo(db.workouts_between(start, end))


def get_meals(start: str, end: str) -> list:
    return db.without_demo(db.meals_between(start, end))


def get_checkin(day: str):
    return db.get_checkin(day)


def save_checkin(day: str, soreness=None, stress=None, mood=None, note="") -> dict:
    db.save_checkin(day, soreness, stress, mood, note)
    return {"saved": True, "date": day}


def last_performance(exercise: str):
    return db.last_performance(exercise)


def get_profile() -> dict:
    return db.get_profile()


def _avg(values):
    values = [v for v in values if v is not None]
    return round(mean(values), 1) if values else None


def weekly_summary(end_date: str, days: int = 7) -> dict:
    """Son `days` günün özeti: antrenman, kardiyo dakikası, uyku, HRV, nabız, kalori, protein."""
    end = date.fromisoformat(end_date)
    start = (end - timedelta(days=days - 1)).isoformat()
    workouts = get_workouts(start, end_date)
    meals = get_meals(start, end_date)
    metrics = get_metrics(start, end_date)
    strength_days = {w["date"] for w in workouts if w["sets"] or "ağırlık" in w["name"]}
    cardio_min = sum(w["duration_min"] or 0 for w in workouts if not w["sets"] and w["name"] in CARDIO_NAMES)
    volume = sum((w["weight_kg"] or 0) * (w["sets"] or 0) * (w["reps"] or 0) for w in workouts)
    kcal_by_day = {}
    protein_by_day = {}
    for m in meals:
        if m["kcal"] is not None:
            kcal_by_day[m["date"]] = kcal_by_day.get(m["date"], 0) + m["kcal"]
        if m["protein_g"] is not None:
            protein_by_day[m["date"]] = protein_by_day.get(m["date"], 0) + m["protein_g"]
    return {
        "start": start, "end": end_date,
        # antrenman yapılan gün sayısı; her egzersiz ayrı kayıt olduğu için kayıt sayısı "21 antrenman" gibi
        # yanlış bir sayı veriyordu (23 Kasım 2026)
        "workout_days": len({w["date"] for w in workouts}),
        "strength_days": len(strength_days),
        "cardio_minutes": round(cardio_min),
        "volume_kg": round(volume),
        "avg_sleep_hours": _avg(m["sleep_hours"] for m in metrics),
        "avg_hrv_ms": _avg(m["hrv_ms"] for m in metrics),
        "avg_resting_hr": _avg(m["resting_hr"] for m in metrics),
        "steps_total": round(sum(m["steps"] or 0 for m in metrics)),
        "exercise_minutes": round(sum(m.get("exercise_min") or 0 for m in metrics)),
        "avg_kcal_logged": _avg(kcal_by_day.values()),
        "avg_protein_logged": _avg(protein_by_day.values()),
        "meal_entries": len(meals),
    }
