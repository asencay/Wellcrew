"""Demo verisi: Apple Health verisi olmadan uygulamayı denemek için ÖRNEK (uydurma) veri.

Bu veri gerçek ölçüm DEĞİLDİR; sadece arayüzü ve ajanları göstermek içindir. Değerlendirme
sonuçlarında kullanılmaz. Senaryolar:
- normal: her şey yolunda, sabah kontrolü planı değiştirmez
- dusuk_gun: bugün HRV düşük, nabız yüksek, uyku kısa -> ağır antrenman taşınır, hafif seans eklenir
- uc_dusuk_gun: üç gündür düşük -> haftanın kalanı hafif haftaya çevrilir
- kacirilan: dün antrenman kaydı yok -> kaçırılan antrenman boş bir güne taşınır
Demo günü her zaman bir salıdır (pazartesi antrenmanı dün, salı ağır bacak günü bugün).
"""
import random
from datetime import date, timedelta

from .. import catalog, db
from ..services.calendar import LocalCalendar, new_id

SCENARIOS = {"normal": "Normal gün", "dusuk_gun": "Bugün hazırlık düşük", "uc_dusuk_gun": "Üç gündür hazırlık düşük",
             "kacirilan": "Dün antrenman kaçırıldı"}
USER_EVENTS = [  # (gün, başlangıç, bitiş, başlık): kullanıcının kendi (örnek) ders ve randevuları
    (0, "09:30", "12:20", "Ders"), (1, "13:30", "16:20", "Ders"), (2, "09:30", "12:20", "Ders"),
    (3, "13:30", "15:20", "Ders"), (4, "17:00", "18:30", "Proje toplantısı"), (5, "12:00", "14:00", "Arkadaş buluşması"),
]


# Örnek veriyle denerken oluşan kayıtlar (koçun planları, takvimi, eylemleri, sohbet...). Örnek veriden çıkınca
# bunlar da silinir; telefondan ve Apple Health'ten gelen gerçek ölçümler, profil ve ayarlar kalır.
TRIAL_TABLES = ["events", "task_items", "actions", "feedback", "memory_rules", "plans", "notifications", "chat",
                "checkins", "ratings"]
DEMO_SETTINGS = ["demo_today", "last_morning", "last_weekly", "deload_week", "pending_log", "last_data_query",
                 "last_run", "last_morning_run"]


def leftovers() -> int:
    """Veritabanında kalan örnek kayıt sayısı (ölçüm, antrenman ve öğün)."""
    with db.connect() as c:
        return sum(c.execute(f"SELECT COUNT(*) FROM {t} WHERE source='demo'").fetchone()[0]
                   for t in ("daily_metrics", "workouts", "meals", "water"))


def clear() -> dict:
    """Örnek veriyi ve örnek veriyle denerken oluşan kayıtları siler. Önce veritabanının yedeğini alır.
    Gerçek ölçümler (iPhone, Apple Health, elle giriş), profil ve ayarlar silinmez. Takvim Google'a bağlıysa
    takvim ve eylem kayıtlarına dokunulmaz (Google'daki etkinliklerin geri alınabilmesi için)."""
    from .calendar import backend_name
    copy = db.backup()
    counts = {}
    with db.connect() as c:
        for t in ("daily_metrics", "workouts", "meals", "water"):
            counts[t] = c.execute(f"DELETE FROM {t} WHERE source='demo'").rowcount
        for t in TRIAL_TABLES:
            if backend_name() == "google" and t in ("events", "task_items", "actions", "plans"):
                continue
            counts[t] = c.execute(f"DELETE FROM {t}").rowcount
    for key in DEMO_SETTINGS:
        db.set_setting(key, None)
    return {"backup": str(copy), "counts": counts}


def demo_day(real_today: date | None = None) -> date:
    t = real_today or date.today()
    return t - timedelta(days=(t.weekday() - 1) % 7)       # en yakın geçmiş salı


def _user_calendar(week_start: date):
    cal = LocalCalendar()
    for wd, s, e, title in USER_EVENTS:
        d = (week_start + timedelta(days=wd)).isoformat()
        cal.create_event({"id": new_id(), "title": title, "start": f"{d}T{s}", "end": f"{d}T{e}", "kind": "external",
                          "created_by_agent": False})


def _stages(sleep: float, rng: random.Random) -> dict:
    """Uyku süresini evrelere böler (örnek): derin %13-18, REM %20-25, gerisi çekirdek; ayrıca biraz uyanıklık."""
    deep, rem = sleep * rng.uniform(0.13, 0.18), sleep * rng.uniform(0.20, 0.25)
    return {"derin": round(deep, 2), "rem": round(rem, 2), "cekirdek": round(sleep - deep - rem, 2),
            "uyanik": round(rng.uniform(0.15, 0.45), 2)}


def load(scenario: str = "dusuk_gun", seed: int = 7, toolbox=None, llm=None) -> date:
    """Veritabanını siler ve demo verisiyle doldurur. Demo gününü döndürür."""
    from ..agents import head_coach
    from ..toolbox import get_toolbox
    rng = random.Random(seed)
    db.init_db()
    db.reset_all()
    with db.connect() as c:
        c.execute("DELETE FROM settings")
    db.set_setting("calendar_backend", "local")
    db.save_profile(dict(db.DEFAULT_PROFILE))
    today = demo_day()
    week_start = today - timedelta(days=1)                 # pazartesi
    low_days = {"dusuk_gun": 1, "uc_dusuk_gun": 3}.get(scenario, 0)

    extra = random.Random(seed + 1)     # yeni ölçümler ayrı sayı üretecinden: eski senaryoların sayıları değişmesin
    for i in range(40, -1, -1):
        d = today - timedelta(days=i)
        if i < low_days:
            hrv, rhr, sleep = rng.uniform(38, 43), rng.uniform(62, 64), rng.uniform(5.2, 5.9)
        else:
            hrv, rhr, sleep = rng.gauss(55, 4), rng.gauss(58, 1.2), min(9, max(6.6, rng.gauss(7.4, 0.4)))
        steps = round(rng.gauss(8000, 2000))
        db.upsert_metrics(d.isoformat(), source="demo", sleep_hours=round(sleep, 1), hrv_ms=round(hrv, 1),
                          resting_hr=round(rhr), steps=steps, active_kcal=round(rng.gauss(450, 100)),
                          exercise_min=max(0, round(extra.gauss(32, 14))),
                          distance_km=round(steps * extra.uniform(0.00068, 0.00078), 2),
                          vo2max=round(38 + 0.04 * (40 - i) + extra.uniform(-0.3, 0.3), 1) if i % 7 == 3 else None,
                          weight_kg=round(75.8 - 0.02 * (40 - i) + extra.uniform(-0.3, 0.3), 1) if i % 3 == 0 else None,
                          sleep_stages=_stages(round(sleep, 1), extra))

    # geçmiş 3 hafta: haftada 4 antrenman, ağırlıklar yavaşça artıyor
    for w in range(3, 0, -1):
        ws = week_start - timedelta(weeks=w)
        for day_i, key in zip([0, 1, 3, 4], catalog.SPLITS[4]):
            for options in catalog.SESSIONS[key]["slots"]:
                name = options[0]
                info = catalog.EXERCISES[name]
                base = {"bench press": 55, "squat": 70, "deadlift": 85, "overhead press": 35, "barbell row": 50,
                        "romanian deadlift": 60, "leg curl": 30, "leg press": 100, "lat pulldown": 45,
                        "triceps pushdown": 20, "biceps curl": 10, "face pull": 15}.get(name)
                weight = base + 2.5 * (3 - w) if base else None
                db.add_workout((ws + timedelta(days=day_i)).isoformat(), name, weight, info["sets"], info["reps"],
                               source="demo")
        db.add_workout((ws + timedelta(days=5)).isoformat(), "yürüyüş", duration_min=45, source="demo")

    # son 5 günün öğünleri
    dishes = list(catalog.DISHES)
    for i in range(5, 0, -1):
        d = (today - timedelta(days=i)).isoformat()
        for slot in ("breakfast", "lunch", "dinner"):
            name = rng.choice([n for n in dishes if catalog.DISHES[n]["slot"] == slot])
            kcal, protein = catalog.dish_nutrition(name)
            db.add_meal(d, slot, name.lower(), 1, "porsiyon", kcal, protein, source="demo")

    for ws in (week_start, week_start + timedelta(days=7)):
        _user_calendar(ws)

    # bu haftanın planı pazar günü yapılmış gibi
    tb = toolbox or get_toolbox()
    db.set_setting("demo_today", (week_start - timedelta(days=1)).isoformat())
    state = head_coach.weekly(week_start - timedelta(days=1), tb, llm, week_start=week_start)
    db.set_setting("demo_today", today.isoformat())
    # Ayarlar > Ajanlar açılışta bu planın adımlarını göstersin (biçim ui/chat.py remember() ile aynı)
    db.set_setting("last_run", {"what": "Haftalık plan", "text": "", "time": "",
                                "trace": list(state.get("trace") or [])})

    # dün (pazartesi) yapılan antrenman kaydı; 'kacirilan' senaryosunda yok
    if scenario != "kacirilan":
        plan = db.get_plan(week_start.isoformat())
        for s in plan["training"]["sessions"]:
            if s.get("day_index") == 0 and s["kind"] == "training":
                for e in s["exercises"]:
                    db.add_workout(week_start.isoformat(), e["name"], e["weight_kg"], e["sets"], e["reps"],
                                   source="demo")
    if scenario == "uc_dusuk_gun":
        db.save_checkin(today.isoformat(), soreness=4, stress=3, mood=2, note="demo")
    return today
