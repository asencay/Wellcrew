"""Ayarlar sayfasının verisi: Profil (yaş, boy, kilo, hedef, antrenman tercihleri) ve telefonun durumu.

Kaydedince koç yeni günlük hedefi söyler. Hesap bölümünün verisi auth.account_view'dan gelir; değişiklikler
server.py ve auth.py'deki /api/... adreslerine gider.
"""
from datetime import date, timedelta

from .. import catalog, clock, db
from ..agents import limits, nutrition
from ..agents.calendar_agent import acts_alone
from . import views

# --- profil ----------------------------------------------------------------------------------------

STEPPERS = {  # alan -> (etiket, birim, en az, en çok, adım); sınırlar eski Ayarlar sayfasıyla aynı
    "age": ("Yaş", "", 14, 90, 1),
    "height_cm": ("Boy", "cm", 120, 220, 1),
    "weight_kg": ("Kilo", "kg", 35, 250, 0.5),
    "target_weight_kg": ("Hedef kilo", "kg", 35, 250, 0.5),
    "weeks_to_target": ("Kaç haftada", "hafta", 1, 104, 1),
    "training_days": ("Haftada", "gün", 1, 6, 1),
    "session_minutes": ("Süre", "dk", 20, 150, 5),
    "preferred_hour": ("Saat", "", 7, 21, 1),
}
CHOICES = {
    "goal": [("kas", "Kas kazan"), ("kondisyon", "Kondisyon"), ("koru", "Formu koru"), ("kilo_ver", "Kilo ver"),
             ("kilo_al", "Kilo al")],
    "sex": [("male", "Erkek"), ("female", "Kadın")],
    "equipment": [("salon", "Spor salonu"), ("dambil", "Evde dambıl"), ("ekipmansiz", "Ekipmansız")],
    "activity": [("az", "Az"), ("orta", "Orta"), ("cok", "Çok")],
    "level": [("yeni", "Yeni başlıyorum"), ("duzenli", "Düzenli yapıyorum")],
}
OPTIONAL = ("target_weight_kg", "weeks_to_target")      # yalnız "Kilo ver" ve "Kilo al" hedeflerinde kullanılır
WEIGHT_GOALS = ("kilo_ver", "kilo_al")


def phone_view(today: date) -> dict:
    """Profil başlığındaki küçük etiket: telefondan (Apple Sağlık) en son ne zaman veri geldiği."""
    if db.demo_mode():
        return {"state": "demo", "text": "Yüklenen dosya"}
    sync = views.sync_time()
    if not sync:
        return {"state": "none", "text": "Henüz veri gelmedi"}
    day = date.fromisoformat(sync[:10])
    when = ("bugün" if day == today else "dün" if day == today - timedelta(days=1)
            else views.short_date(sync[:10]))
    return {"state": "ok" if day >= today - timedelta(days=1) else "old", "text": f"Son veri {when} {sync[11:16]}"}


def form_view() -> dict:
    """Profil formunun alanları: Ayarlar > Profil ve /hedef aynı formu kullanır."""
    p = db.get_profile()
    return {"v": {k: p.get(k) for k in [*STEPPERS, *CHOICES, "limitations"]},
            "steppers": {k: {"label": lab, "unit": unit, "min": lo, "max": hi, "step": step}
                         for k, (lab, unit, lo, hi, step) in STEPPERS.items()},
            "choices": {k: [{"k": v, "label": lab} for v, lab in opts] for k, opts in CHOICES.items()},
            "areas": [{"k": k, "label": lab} for k, lab in catalog.AREAS.items()]}


def profile_view(today: date) -> dict:
    return {**form_view(), "phone": phone_view(today)}


def clean_profile(raw: dict) -> dict:
    """Formdan gelen profili denetler ve kaydedilecek hâline getirir; hatalıysa ValueError (Türkçe)."""
    out = {}
    for k, (label, _, lo, hi, step) in STEPPERS.items():
        v = raw.get(k)
        if v is None and k in OPTIONAL:
            out[k] = None
            continue
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
            raise ValueError(f"{label} {lo} ile {hi} arasında olmalı.")
        out[k] = round(v * 2) / 2 if step == 0.5 else int(round(v))
    for k, opts in CHOICES.items():
        if raw.get(k) not in {v for v, _ in opts}:
            raise ValueError("Bilinmeyen seçim.")
        out[k] = raw[k]
    out["limitations"] = sorted(raw.get("limitations") or [])
    if not set(out["limitations"]) <= set(catalog.AREAS):
        raise ValueError("Bilinmeyen bölge.")
    if out["goal"] not in WEIGHT_GOALS:
        out["target_weight_kg"] = out["weeks_to_target"] = None
    elif out["target_weight_kg"] is not None:
        if out["goal"] == "kilo_ver" and out["target_weight_kg"] >= out["weight_kg"]:
            raise ValueError("Hedef kilo şimdiki kilondan az olmalı.")
        if out["goal"] == "kilo_al" and out["target_weight_kg"] <= out["weight_kg"]:
            raise ValueError("Hedef kilo şimdiki kilondan fazla olmalı.")
    return out


def save_profile(raw: dict, tb) -> str:
    """Profili kaydeder ve koçun kısa cevabını döndürür (yeni günlük kalori ve protein hedefi). Yeni işaretlenen
    zorlanan bölgeler takvimdeki antrenmanlara da hemen yansır."""
    values = clean_profile(raw)
    new_areas = set(values["limitations"]) - set(db.get_profile()["limitations"] or [])
    db.save_profile(values)
    db.set_setting("profile_confirmed", True)
    changed = [area for area in sorted(new_areas) if limits.report(area, tb, clock.today())["action_ids"]]
    tg = nutrition.targets(db.get_profile())
    kcal = f"{tg['kcal']:,}".replace(",", ".")
    text = (f"Kaydettim. Günlük hedefin artık {kcal} kcal ve {tg['protein_g']} g protein. "
            "Gelecek haftanın planı da buna göre yapılır.")
    if changed:
        names = " ve ".join(catalog.AREAS[a].lower() for a in changed)
        text += f" Takvimindeki antrenmanlardan {names} bölgeni zorlayan hareketleri çıkardım."
    return text


# --- sayfanın bütünü -------------------------------------------------------------------------------

def ayarlar() -> dict:
    today = clock.today()
    return {"today": today.isoformat(), "profile": profile_view(today), "actsAlone": acts_alone()}
