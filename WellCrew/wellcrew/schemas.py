"""Dil modelinin doldurduğu formlar (şemalar).

Modelden serbest metin yerine bu formlara uyan JSON isteriz (llm.py: response_format).
Böylece cevabı program güvenle okuyabilir.
"""
from typing import Literal

from pydantic import BaseModel, Field


# --- Kayıt ajanı: cümleyi antrenman ya da öğün kaydına çevirir ---
class Exercise(BaseModel):
    name: str
    weight_kg: float | None
    sets: int | None
    reps: int | None
    duration_min: float | None
    distance_km: float | None


class Food(BaseModel):
    name: str
    amount: float | None
    unit: str | None


class Entry(BaseModel):
    type: Literal["workout", "meal", "other"]
    day_offset: int
    meal: Literal["breakfast", "lunch", "dinner", "snack"] | None
    exercises: list[Exercise]
    foods: list[Food]


# --- Baş Koç: mesajın ne istediğine karar verir (hangi uzmana gidecek) ---
class Intent(BaseModel):
    intent: Literal["action", "log", "checkin", "question", "data", "plan", "other"]
    topic: Literal["training", "nutrition", "recovery", "general"]


# --- Toparlanma ajanı: "bacaklarım ağrıyor, stresliyim" -> 1-5 arası puanlar ---
class CheckinParse(BaseModel):
    soreness: int | None = Field(None, ge=1, le=5)   # kas ağrısı, 5 = çok ağrılı
    stress: int | None = Field(None, ge=1, le=5)     # stres, 5 = çok stresli
    mood: int | None = Field(None, ge=1, le=5)       # ruh hâli ve enerji, 5 = çok iyi


# --- Öğrenme: "Diğer" seçilip yazılan geri alma sebebini bir kurala çevirir ---
class FeedbackRule(BaseModel):
    rule_type: Literal["earliest_hour", "latest_start_hour", "avoid_weekday", "avoid_slot",
                       "exclude_food", "exclude_exercise", "none"]
    value: str | None
    weekday: int | None            # avoid_slot yalnız bir gün içinse: 0 pazartesi ... 6 pazar


# --- Güvenlik denetçisi: mesajda acil durum işareti var mı? ---
class SafetyReview(BaseModel):
    red_flag: bool
    reason: str | None
