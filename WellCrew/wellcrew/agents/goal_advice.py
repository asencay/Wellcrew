"""İlk girişte hedef belirleme: boy, kilo, yaş ve cinsiyete göre koçun hedef önerisi (Ahmet, 17 Aralık 2026).

Sayıların hepsini kod hesaplar: boya göre sağlıklı kilo aralığı (Dünya Sağlık Örgütü'nün yetişkinler için vücut
kitle indeksi aralığı 18,5-24,9), önerilen hedef, hedef kilo ve kaç haftada olabileceği. Baş Koç (dil modeli) bu
sayılarla kısa, samimi bir açıklama yazar; yazdığı her sayı birimiyle birlikte koddan gelen bilgilerde geçmezse o
cümle atılır, çoğu atılırsa kodun kendi metni kullanılır. Tanı koymaz, "obez" gibi etiketler kullanmaz, doktordan
bahsetmez; karar her zaman kullanıcınındır (hedefi sonra Ayarlar > Profil'den değiştirebilir)."""
import json
import math

from ..metrics import fmt

HEALTHY_BMI = (18.5, 24.9)
LOSS_PER_WEEK = 0.5         # kg: güvenli ve sürdürülebilir kabul edilen hız
GAIN_PER_WEEK = 0.25        # kg: kas ağırlıklı, yavaş kilo alma
FIRST_STEP = 0.10           # ilk hedef en çok kilonun %10'u kadar uzakta olur (büyük hedefler adım adım)
ADULT_AGE = 18

GOAL_LABELS = {"kilo_ver": "Kilo ver", "kilo_al": "Kilo al", "kas": "Kas kazan", "kondisyon": "Kondisyon",
               "koru": "Formu koru"}


def _half(x: float) -> float:
    return round(x * 2) / 2


def _n(x: float) -> str:
    return fmt(x, 1 if x % 1 else 0)


def _kg(x: float) -> str:
    return f"{_n(x)} kg"


def _wk(x: float) -> str:
    """Haftalık değişim: 0.25 -> '0,25 kg', 0.5 -> '0,5 kg'"""
    return fmt(x, 2).rstrip("0").rstrip(",") + " kg"


def healthy_range(height_cm: float) -> tuple[float, float]:
    h2 = (height_cm / 100) ** 2
    return math.ceil(HEALTHY_BMI[0] * h2 * 2) / 2, math.floor(HEALTHY_BMI[1] * h2 * 2) / 2


def plan(sex: str, age: int, height_cm: float, weight_kg: float) -> dict:
    """Kodun önerisi: {range, bmi, state, goal, target, weeks, weekly, alternatives}. state: alt, uygun, ust, genc."""
    lo, hi = healthy_range(height_cm)
    bmi = weight_kg / (height_cm / 100) ** 2
    out = {"range": [lo, hi], "bmi": round(bmi, 1), "weight": weight_kg, "target": None, "weeks": None,
           "weekly": None}
    if age < ADULT_AGE:            # yetişkin aralığı gençlere uymaz: kilo hedefi önerilmez
        out.update(state="genc", goal="kondisyon", alternatives=["kas", "koru"])
    elif bmi >= 25:
        target = max(hi, _half(weight_kg * (1 - FIRST_STEP)))
        weeks = max(4, math.ceil((weight_kg - target) / LOSS_PER_WEEK))
        out.update(state="ust", goal="kilo_ver", target=target, weeks=weeks,
                   weekly=round((weight_kg - target) / weeks, 2), alternatives=["kondisyon", "koru"])
    elif bmi < HEALTHY_BMI[0]:
        target = min(_half(20 * (height_cm / 100) ** 2), _half(weight_kg * (1 + FIRST_STEP)))
        target = max(target, _half(weight_kg + 1))
        weeks = max(4, math.ceil((target - weight_kg) / GAIN_PER_WEEK))
        out.update(state="alt", goal="kilo_al", target=target, weeks=weeks,
                   weekly=round((target - weight_kg) / weeks, 2), alternatives=["kas", "kondisyon"])
    else:
        # aralığın üst yarısında kalori fazlası (kas) yerine kondisyon; alt yarısında kas kazanmak
        out.update(state="uygun", goal="kondisyon" if bmi >= 23 else "kas",
                   alternatives=["kas", "koru"] if bmi >= 23 else ["kondisyon", "koru"])
    return out


def code_text(p: dict) -> str:
    """Model yokken (ya da cevabı denetimden geçmezse) kodun yazdığı öneri."""
    lo, hi = p["range"]
    rng = f"Boyuna göre sağlıklı kilo aralığı {_n(lo)} ile {_kg(hi)} arası; şu anki kilon {_kg(p['weight'])}."
    if p["state"] == "genc":
        return ("18 yaşından küçükler için kilo hedefi önermiyorum; yetişkin aralıkları sana uymaz. Kondisyonunu "
                "artırmak iyi bir başlangıç olur. İstersen kas kazanmayı da seçebilirsin.")
    if p["state"] == "ust":
        return (f"{rng} İlk hedef olarak {_kg(p['target'])} senin için daha uygun olabilir: haftada yaklaşık "
                f"{_wk(p['weekly'])} vererek {p['weeks']} haftada ulaşabilirsin. Karar senin; istersen kondisyon "
                "ya da formu korumayı da seçebilirsin.")
    if p["state"] == "alt":
        return (f"{rng} {_n(p['target'])} kiloya çıkmak senin için daha uygun olabilir: haftada yaklaşık "
                f"{_wk(p['weekly'])} alarak {p['weeks']} haftada. Yavaş kilo alıp kas kazanmak en sağlıklısı.")
    other = "kondisyonunu artırmak" if p["goal"] == "kondisyon" else "kas kazanmak"
    return (f"Kilon ({_kg(p['weight'])}) boyuna göre sağlıklı aralıkta ({_n(lo)} ile {_kg(hi)} arası). Kilo vermene gerek "
            f"yok; {other} iyi bir hedef olur. İstersen başka bir hedef de seçebilirsin.")


PROMPT = (
    "Kullanıcı uygulamaya yeni katıldı ve boyunu, kilosunu girdi. VERİ'deki bütün sayılar kodla hesaplandı ve "
    "doğru. 2-3 cümleyle yaz: önce boyuna göre sağlıklı kilo aralığını ve şimdiki kilosunu söyle; sonra önerilen "
    "hedefi (varsa hedef kiloyu, haftalık hızı ve kaç haftada olacağını) söyle; en sonda kararın onda olduğunu ve "
    "başka bir hedef de seçebileceğini söyle. Kendinden tekil konuş (öneririm, önerim), 'biz' deme. Sayıları "
    "VERİ'den AYNEN al, hesap yapma. 'Obez', 'zayıf' gibi etiketler, emoji, başlık ya da madde işareti kullanma.")


def advice(sex: str, age: int, height_cm: float, weight_kg: float, llm) -> dict:
    """{range, bmi, state, goal, target, weeks, weekly, alternatives, text, used_model}"""
    from . import insight
    from .head_coach import FOREIGN, PERSONA, SENTENCE, first_sentences
    p = plan(sex, age, height_cm, weight_kg)
    text = code_text(p)
    p.update(text=text, used_model=False)
    if llm.is_fake or p["state"] == "genc":      # 18 yaş altı: yetişkin aralığı hiç söylenmez, kodun metni yeter
        return p
    facts = {"cinsiyet": "erkek" if sex == "male" else "kadın", "yaş": age, "boy": f"{fmt(height_cm)} cm",
             "kilo": _kg(weight_kg), "sağlıklı_aralık": f"{_n(p['range'][0])}-{_n(p['range'][1])} kg",
             "önerilen_hedef": GOAL_LABELS[p["goal"]],
             "diğer_uygun_hedefler": [GOAL_LABELS[g] for g in p["alternatives"]]}
    if p["target"] is not None:
        facts.update(hedef_kilo=_kg(p["target"]), haftalık_değişim=_wk(p["weekly"]), kaç_haftada=f"{p['weeks']} hafta")
    try:
        raw = llm.chat([{"role": "system", "content": PERSONA + " " + PROMPT + "\n\nVERİ:\n"
                         + json.dumps(facts, ensure_ascii=False)},
                        {"role": "user", "content": "Hedefimi belirlememe yardım eder misin?"}], profile="aciklama")
    except Exception:
        return p
    reply = first_sentences(FOREIGN.split(raw or "")[0], 3)
    norm = insight._norm(json.dumps(facts, ensure_ascii=False) + " " + text)
    kept = [s.strip() for s in SENTENCE.findall(reply) if insight.checked(s, norm)]
    if len(kept) >= 2 and not insight.EMOJI.search(" ".join(kept)):
        p.update(text=" ".join(kept), used_model=True)
    return p
