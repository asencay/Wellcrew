"""/hedef: ilk girişte "Hedefini belirleyelim" (Ahmet, 17 Aralık 2026). Üç adım: seni tanıyalım (cinsiyet, yaş,
boy, kilo), koçun önerisi (sağlıklı kilo aralığı, önerilen hedef ve hedef kilo), haftan (gün, süre, saat, ekipman).
Kaydetme Ayarlar > Profil'deki /api/profile ile aynıdır; hedef sonra oradan da değiştirilebilir.

Giriş açıkken profilini henüz kaydetmemiş kullanıcı ana sayfa yerine buraya gelir (needs_goal)."""
from pydantic import BaseModel, Field

from .. import config, db
from . import ayarlar

# Profili hiç kaydedilmemiş yeni kullanıcı çarkları buradan başlar (varsayılan profil Ahmet'in eski değerleri)
START = {"age": 25, "height_cm": 170, "weight_kg": 70}


def needs_goal() -> bool:
    """Giriş açık, örnek veri kapalı ve profil hiç kaydedilmemişse True: ana sayfa önce /hedef'e gönderir."""
    return bool(config.AUTH) and not db.demo_mode() and not db.get_setting("profile_confirmed")


def page_data(name: str = "") -> dict:
    p = db.get_profile()
    confirmed = bool(db.get_setting("profile_confirmed"))
    values = {k: p.get(k) for k in list(ayarlar.STEPPERS) + list(ayarlar.CHOICES)}
    if not confirmed:
        values.update(START, sex=None)
        if db.get_setting("shortcuts_weight_at"):      # telefondan kilo geldiyse çark oradan başlar
            values["weight_kg"] = p["weight_kg"]
    return {"first": (name or "").strip().split(" ")[0] if name else "", "v": values, "confirmed": confirmed,
            "steppers": {k: {"label": lab, "unit": unit, "min": lo, "max": hi, "step": step}
                         for k, (lab, unit, lo, hi, step) in ayarlar.STEPPERS.items()},
            "choices": {k: [{"k": v, "label": lab} for v, lab in opts] for k, opts in ayarlar.CHOICES.items()},
            "auth": bool(config.AUTH)}


class AdviceIn(BaseModel):
    sex: str = Field(pattern=r"^(male|female)$")
    age: int = Field(ge=14, le=90)
    height_cm: float = Field(ge=120, le=220)
    weight_kg: float = Field(ge=35, le=250)
