"""Toparlanma ajanı: her sabah 0-100 arası hazırlık skoru (readiness) hesaplar.

Bugünkü HRV ve dinlenik nabız, kişinin son 30 günlük ortalamasıyla karşılaştırılır (z-skoru:
ortalamadan kaç standart sapma uzakta). Uyku süresi ve kısa durum bildirimi (check-in) eklenir.
Skor kurallıdır ve her adımı açıklanır; dil modeli sadece check-in cümlesini puana çevirir.
"""
from datetime import date, timedelta
from statistics import mean, pstdev

from .. import config
from ..metrics import fmt_hours
from ..schemas import CheckinParse

WEIGHTS = {"hrv": 0.35, "rhr": 0.20, "sleep": 0.25, "checkin": 0.20}
LABELS = {"hrv": "HRV", "rhr": "Dinlenik nabız", "sleep": "Uyku", "checkin": "Durum bildirimi"}
MIN_HISTORY = 5          # taban çizgisi için en az kaç günlük geçmiş gerekir
HRV_SD_FLOOR = 5.0       # ms; çok düzenli günlerde küçük farklar abartılmasın
RHR_SD_FLOOR = 2.0       # atım/dk


def clamp(x, lo=0.0, hi=100.0):
    return max(lo, min(hi, x))


def checkin_score(c: dict) -> float | None:
    if not c or all(c.get(k) is None for k in ("soreness", "stress", "mood")):
        return None
    soreness, stress, mood = c.get("soreness") or 1, c.get("stress") or 1, c.get("mood") or 3
    return clamp(85 - 15 * (soreness - 1) - 10 * (stress - 1) + 7.5 * (mood - 3))


def compute(day: date, metrics: list[dict], checkin: dict | None = None, offset: int = 0) -> dict:
    """Bir günün hazırlık skoru. metrics: o günü ve önceki 30 günü içeren ölçüm listesi."""
    d = day.isoformat()
    today = next((m for m in metrics if m["date"] == d), {}) or {}
    start = (day - timedelta(days=30)).isoformat()
    history = [m for m in metrics if start <= m["date"] < d]
    parts, explain, baseline, pending = {}, [], {}, []

    hrv_hist = [m["hrv_ms"] for m in history if m.get("hrv_ms")]
    if today.get("hrv_ms") and len(hrv_hist) < MIN_HISTORY:
        pending.append(f"HRV bugün {today['hrv_ms']:.0f} ms. Normalinle karşılaştırmak için en az {MIN_HISTORY} "
                       f"günlük HRV geçmişi gerekiyor (şu an {len(hrv_hist)} gün).")
    if today.get("hrv_ms") and len(hrv_hist) >= MIN_HISTORY:
        mu, sd = mean(hrv_hist), max(pstdev(hrv_hist), HRV_SD_FLOOR)
        z = (today["hrv_ms"] - mu) / sd
        parts["hrv"] = clamp(65 + 15 * z)
        baseline["hrv"] = round(mu, 1)
        explain.append(f"HRV bugün {today['hrv_ms']:.0f} ms, 30 günlük ortalaman {mu:.0f} ms "
                       f"({'normalin altında' if z < -1 else 'normalin üstünde' if z > 1 else 'normal'}).")

    rhr_hist = [m["resting_hr"] for m in history if m.get("resting_hr")]
    if today.get("resting_hr") and len(rhr_hist) < MIN_HISTORY:
        pending.append(f"Dinlenik nabız bugün {today['resting_hr']:.0f}. Karşılaştırma için en az {MIN_HISTORY} "
                       f"günlük geçmiş gerekiyor (şu an {len(rhr_hist)} gün).")
    if today.get("resting_hr") and len(rhr_hist) >= MIN_HISTORY:
        mu, sd = mean(rhr_hist), max(pstdev(rhr_hist), RHR_SD_FLOOR)
        z = (today["resting_hr"] - mu) / sd
        parts["rhr"] = clamp(65 - 15 * z)
        baseline["rhr"] = round(mu, 1)
        explain.append(f"Dinlenik nabız {today['resting_hr']:.0f}, ortalaman {mu:.0f} "
                       f"({'yüksek' if z > 1 else 'düşük' if z < -1 else 'normal'}).")

    if today.get("sleep_hours") is not None:
        parts["sleep"] = clamp(100 * (today["sleep_hours"] - 4) / 4)
        explain.append(f"Uyku {fmt_hours(today['sleep_hours'])}"
                       f"{' (7 saatin altında)' if today['sleep_hours'] < 7 else ''}.")

    cs = checkin_score(checkin)
    if cs is not None:
        parts["checkin"] = cs
        given = [f"{label} {checkin[key]}/5" for key, label in (("soreness", "kas ağrısı"), ("stress", "stres"),
                                                                 ("mood", "ruh hâli")) if checkin.get(key)]
        explain.append("Durum bildirimin: " + ", ".join(given) + ".")

    threshold = config.READINESS_LOW + offset
    history_days = {"hrv": len(hrv_hist), "rhr": len(rhr_hist)}
    if not parts:
        return {"date": d, "score": None, "low": False, "parts": {}, "threshold": threshold,
                "explain": pending + ["Bugün için hazırlık skoru hesaplanacak ölçüm yok; değişiklik yapılmadı."],
                "baseline": baseline, "history_days": history_days, "pending": pending}
    weight_sum = sum(WEIGHTS[k] for k in parts)
    score = sum(WEIGHTS[k] * v for k, v in parts.items()) / weight_sum
    return {"date": d, "score": round(score), "low": score < threshold, "threshold": threshold,
            "parts": {k: round(v) for k, v in parts.items()}, "explain": explain + pending, "baseline": baseline,
            "history_days": history_days, "pending": pending}


def readiness(day: date, toolbox, offset=0) -> dict:
    metrics = toolbox.call("health", "get_metrics", start=(day - timedelta(days=31)).isoformat(),
                           end=day.isoformat())["items"]
    checkin = toolbox.call("health", "get_checkin", day=day.isoformat())["checkin"]
    return compute(day, metrics, checkin, offset)


def low_streak(day: date, toolbox, offset=0, max_days=7) -> int:
    """Bugün dahil, üst üste kaç gün hazırlık düşük?"""
    metrics = toolbox.call("health", "get_metrics", start=(day - timedelta(days=31 + max_days)).isoformat(),
                           end=day.isoformat())["items"]
    streak = 0
    for i in range(max_days):
        d = day - timedelta(days=i)
        checkin = toolbox.call("health", "get_checkin", day=d.isoformat())["checkin"]
        if compute(d, metrics, checkin, offset)["low"]:
            streak += 1
        else:
            break
    return streak


CHECKIN_PROMPT = (
    "Turn the user's short Turkish message about how they feel into scores from 1 to 5. "
    "soreness: muscle soreness (1 none, 5 very sore). stress: (1 none, 5 very stressed). "
    "mood: mood and energy (1 very bad or exhausted, 3 normal, 5 great). Use null for anything not mentioned.")


def parse_checkin(text: str, llm) -> dict:
    try:
        r = llm.structured([{"role": "system", "content": CHECKIN_PROMPT}, {"role": "user", "content": text}],
                           CheckinParse)
        return r.model_dump()
    except Exception:
        return {"soreness": None, "stress": None, "mood": None}
