"""Koçun yorumu: kullanıcının BÜTÜN verisine bakıp genel yorum ve fikir veren adım.

Veri ajanı tek bir sayıyı doğru söyler ("dün 5.947 adım"). Bu modül ise "uykum nasıl gidiyor?", "bench
gelişimim nasıl?", "verilerimi yorumla" gibi sorularda koçun bütün resmi görmesini sağlar:

1. Veri paketi (data_pack): son 90 günün bütün ölçümleri (16 tür), antrenman kayıtları (hareket, set, tekrar,
   kg; Apple Sağlık'tan gelen koşu ve yürüyüşler), öğünler, durum bildirimleri, hazırlık skoru ve bu haftanın
   planı. Ortalamalar, değişimler ve eğilimler KODLA hesaplanır; modele hazır sayılar gider.
2. Baş Koç bu paketi okuyup kısa bir yorum ve 1-2 fikir yazar (dil modeli).
3. Uydurma kontrolü: cevapta pakette olmayan bir sayı geçen cümle atılır (checks.grounded). Model yoksa ya
   da cevap kontrolden geçemezse kodun yazdığı cevap (fallback) kullanılır; sayılar yine doğrudur.

Tanı koymaz: değerler yalnız kişinin kendi ortalamasıyla ve hedefleriyle karşılaştırılır.
"""
import json
import re
from datetime import date, timedelta
from statistics import mean

from .. import clock
from ..catalog import CARDIO, EXERCISES
from ..clock import MONTHS, WEEKDAYS
from ..metrics import BY_KEY, METRICS, SLEEP_STAGES, fmt, fmt_hours, fmt_metric
from ..rule_parser import fold
from . import nutrition, recovery

DAYS = 90               # koçun baktığı geçmiş
TREND = 0.05            # son 7 gün önceki 7 günden %5'ten fazla farklıysa "artıyor" ya da "azalıyor"

# --- sorunun anlaşılması (fold edilmiş metinde: küçük harf, ğ->g, ı->i ...) ----------------------------------

# Bütün ölçümlerin sorudaki adları. Veri ajanındaki listeden geniş: yeni yedi tür de var.
METRIC_WORDS = [
    (r"yurume nabz|yuruyus nabz|yururken nabz", "walking_hr"),
    (r"\bsolunum|nefes (hiz|sayi)", "resp_rate"),
    (r"kardiyo toparlan|nabiz toparlan|toparlanma nabz", "cardio_recovery"),
    (r"vucut yag|yag oran|yag yuzde|\byagim", "body_fat"),
    (r"\bkat (cik|sayi)|kac kat|merdiven", "flights"),
    (r"ayakta", "stand_min"),
    (r"farkindalik|meditasyon|nefes egzersiz", "mindful_min"),
    (r"\badim|\byurud|\byurumus", "steps"),
    (r"\bmesafe|\bkm\b|kilometre", "distance_km"),
    (r"aktif (kalori|enerji)|kalori (yak|harca)|yaktigim kalori", "active_kcal"),
    (r"\begzersiz|hareket dakika|aktif dakika", "exercise_min"),
    (r"\buyk|\buyu(?!madan|mak|maya)[dmy]|\buyumus", "sleep_hours"),   # "uyumadan önce" uyku verisini sormak değildir
    (r"\bhrv|degiskenli", "hrv_ms"),
    (r"dinlenik|nabiz|nabz|kalp (atis|hiz)", "resting_hr"),
    (r"\bvo2|\bvo 2|kardiyo form|kondisyon", "vo2max"),
    (r"\bkilo(m|mu|yum|mun|ma)?\b|\bagirlig|\btarti", "weight_kg"),
]
ACTIVITY = re.compile(r"antrenman|idman|\bspor|egzersiz|\baktif|hareket|kuvvet|\bset\b|\btekrar|kaldir")
# Yorum, eğilim, karşılaştırma ve fikir isteyen sözler
INTERPRET = re.compile(
    r"yorum|ne dusun|degerlendir|analiz|fikir|onerin|tavsiyen|gelisim|ilerle|artiyor mu|azaliyor mu|dusuyor mu|"
    r"yukseliyor mu|iyilesiyor|kotulesiyor|iyiye|kotuye|daha mi|daha (iyi|kotu|az|cok|aktif|fazla)|trend|egilim|"
    r"karsilastir|kiyasla|gore nasil|nasil gidiyor|ne durumda|iyi mi|kotu mu|yeterli mi|normal mi|nasil\b|"
    r"ne yapmaliyim|ne yapayim|nasil (artir|yukselt|dusur|azalt|iyilestir|gelistir|duzelt)|neden (dusuk|yuksek|az)|"
    r"hedef\w* (ulas|yetis|tut)")
OVERALL = re.compile(r"verilerimi (yorumla|degerlendir|incele|analiz)|verilerime (bak|gore)|genel (durum|yorum)|"
                     r"nasil gidiyorum|beni (yorumla|degerlendir)|durumumu (yorumla|degerlendir)|"
                     r"ne dusunuyorsun|genel olarak|butun veri|tum veri")
OWN = re.compile(r"\b(benim|bende|verilerim|olcumlerim)|[iıuü]m\b|[iıuü]m(u|i|un|in|da|de|a|e)\b|"
                 r"(yaptim|yaptigim|kaldir|uyudum|yurudum|attim|yaktim|kostum)")
ADVICE = re.compile(r"nasil (artir|yukselt|dusur|azalt|iyilestir|gelistir|duzelt)|ne yapmali|ne yapayim|onerin|"
                    r"tavsiyen|fikir")
LOGGED = re.compile(r"\d+\s*[x×]\s*\d+|\d+\s*(kg|kilo\b|dk|dakika|km)")
# "daha mı aktifim?", "artıyor mu?", "geçen haftadan ...": karşılaştırma. Cevap son 7 gün ile önceki 7 günden gelir;
# Veri ajanının takvim haftası toplamı (ör. 2 günlük "bu hafta") burada yanıltır, kullanılmaz.
COMPARE = re.compile(r"daha m[iı]\b|daha (az|cok|fazla|iyi|kotu)|art[iı]yor m|azal[iı]yor m|yuksel[iı]yor m|"
                     r"dus[uü]yor m|degisti m|gecen (hafta|ay)(dan|a gore|la)|oncek[iı]|kiyasla|karsilastir")
VALUE = re.compile(r"\bkac\b|ne kadar|degerim ne|\bne\?$|\bkac(ta|ti)\b")
EMOJI = re.compile(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]\s*")
QUESTION = re.compile(r"\?|\b(m[iıuü]|m[iıuü]y[ıiuü]m)\b|\bnasil|\bne\b|\bkac\b|\bhangi")
CARDIO_WORDS = {name: [name] + aliases for name, aliases in CARDIO.items()}


def _metrics_in(t: str) -> list[str]:
    keys = [key for pattern, key in METRIC_WORDS if re.search(pattern, t)]
    if "walking_hr" in keys and "resting_hr" in keys and "dinlenik" not in t:
        keys.remove("resting_hr")                # "yürüme nabzı" dinlenik nabız değildir
    if "cardio_recovery" in keys and "resting_hr" in keys and "dinlenik" not in t:
        keys.remove("resting_hr")
    if "hrv_ms" in keys and "resting_hr" in keys and "nabiz" not in t and "nabz" not in t:
        keys.remove("resting_hr")                # "kalp atış hızı değişkenliği" HRV'dir
    if "distance_km" in keys and "steps" in keys and re.search(r"\bkm\b|kilometre|mesafe|ne kadar yol", t):
        keys.remove("steps")                     # "kaç km yürüdüm?" mesafe sorusudur
    if "weight_kg" in keys and (exercise_in(t) or re.search(r"kaldir|\bkac kilo (ile|la|le)|kilo(yla|la) ", t)):
        keys.remove("weight_kg")                 # "squat'ta kaç kilo kaldırıyorum?" vücut ağırlığı değil
    return list(dict.fromkeys(keys))


def exercise_in(t: str) -> str | None:
    """Metindeki hareket (bench press, squat ...) ya da kardiyo (koşu, yürüyüş ...); t fold edilmiş metin.
    En uzun eşleşme kazanır: "dambıl bench press" "bench press"ten önce gelir."""
    best = None
    for name, info in EXERCISES.items():
        for alias in [name] + info["aliases"]:
            a = fold(alias)
            if re.search(r"\b" + re.escape(a), t) and (best is None or len(a) > best[1]):
                best = (name, len(a))
    if best:
        return best[0]
    for name, words in CARDIO_WORDS.items():
        if any(re.search(r"\b" + re.escape(fold(w)), t) for w in words):
            return name
    return None


def wants(text: str) -> dict | None:
    """Mesaj kullanıcının kendi verisi hakkında yorum, eğilim ya da fikir istiyorsa odak bilgisi, değilse None.
    {'metrics': [...], 'exercise': 'bench press' | None, 'workouts': bool, 'overall': bool}"""
    t = fold(text)
    if LOGGED.search(t) and not QUESTION.search(t):
        return None                               # "bench 60 kg 3x8 yaptım": bu bir kayıt, Kayıt ajanının işi
    metrics = _metrics_in(t)
    exercise = exercise_in(t)
    workouts = bool(exercise) or bool(ACTIVITY.search(t))
    if not metrics and re.search(r"\baktif|hareket", t):
        metrics = ["steps", "active_kcal", "exercise_min"]     # "daha mı aktifim?": hareket ölçümleri
    if OVERALL.search(t) or (not metrics and re.search(r"\bhedef(im|lerim)e\b", t)):      # "hedefime ne kadar yakınım?"
        return {"metrics": metrics, "exercise": exercise, "workouts": workouts, "overall": True}
    if not QUESTION.search(t) and not INTERPRET.search(t):
        return None
    if exercise and (QUESTION.search(t) or INTERPRET.search(t)) and not re.search(r"nasil yapil|nedir|ne ise", t):
        if OWN.search(t) or INTERPRET.search(t):
            return {"metrics": metrics, "exercise": exercise, "workouts": True, "overall": False}
    if INTERPRET.search(t) and (metrics or (workouts and OWN.search(t))) and (OWN.search(t) or metrics):
        return {"metrics": metrics, "exercise": exercise, "workouts": workouts, "overall": False}
    return None


def mentions_data(text: str) -> bool:
    """Mesajda herhangi bir ölçüm ya da hareket geçiyor mu? (Alan dışı diye reddetmemek için.)"""
    t = fold(text)
    return bool(_metrics_in(t) or exercise_in(t) or ACTIVITY.search(t))


# --- veri paketi ----------------------------------------------------------------------------------------

def _short(d) -> str:
    d = date.fromisoformat(d) if isinstance(d, str) else d
    return f"{d.day} {MONTHS[d.month - 1]}"


def _val(key: str, v) -> str:
    return fmt_hours(v) if key == "sleep_hours" else fmt_metric(key, v)


def _diff(key: str, new, old) -> str:
    """'+12 dk', '-1.250 adım', '+0,4 kg' (işaretli fark; sayı kodla hesaplanır)."""
    d = new - old
    sign = "+" if d > 0 else "-" if d < 0 else ""
    if key == "sleep_hours":
        mins = round(abs(d) * 60)
        return f"{sign}{fmt_hours(mins / 60)}" if mins else "değişmedi"
    m = BY_KEY[key]
    if round(abs(d), m.decimals) == 0:
        return "değişmedi"
    return sign + fmt_metric(key, abs(d))


def _direction(new, old) -> str:
    if not old:
        return "karşılaştırılamaz"
    change = (new - old) / abs(old)
    return "artıyor" if change > TREND else "azalıyor" if change < -TREND else "aşağı yukarı aynı"


def _avg(rows, key, start: date, end: date):
    vals = [r[key] for r in rows if r.get(key) is not None and start.isoformat() <= r["date"] <= end.isoformat()]
    return (mean(vals), len(vals)) if vals else (None, 0)


def metric_facts(key: str, rows: list[dict], today: date) -> dict | None:
    """Bir ölçümün özeti: son değer, son 7 gün, önceki 7 gün, 30 ve 90 gün; değişim ve yön. Hepsi kodla."""
    m = BY_KEY[key]
    vals = [r for r in rows if r.get(key) is not None]
    if not vals:
        return None
    last = vals[-1]
    out = {"birim": m.unit, "veri_olan_gün": len(vals), "ilk_veri": _short(vals[0]["date"]),
           "son_değer": f"{_val(key, last[key])} ({_short(last['date'])})"}
    if m.daily == "son":                          # kilo, VO2max, vücut yağı: ara sıra ölçülür
        first = vals[0]
        if len(vals) > 1:
            out["ilk_değer"] = f"{_val(key, first[key])} ({_short(first['date'])})"
            out["ilkten_sona_değişim"] = _diff(key, last[key], first[key])
            out["yön"] = _direction(last[key], first[key])
        month = [r[key] for r in vals if r["date"] >= (today - timedelta(days=30)).isoformat()]
        if len(month) > 1:
            out["son_30_gün_ortalama"] = _val(key, mean(month))
        return out
    # Gün boyu toplanan ölçümlerde bugün henüz bitmedi: ortalamalara dün ve öncesi girer
    end = today - timedelta(days=1) if m.daily in ("toplam", "süre") else today
    a7, n7 = _avg(vals, key, end - timedelta(days=6), end)
    p7, np7 = _avg(vals, key, end - timedelta(days=13), end - timedelta(days=7))
    a30, n30 = _avg(vals, key, end - timedelta(days=29), end)
    a90, n90 = _avg(vals, key, end - timedelta(days=DAYS - 1), end)
    word = "günlük ortalama" if m.daily in ("toplam", "süre") else "ortalama"
    if a7 is not None:
        out[f"son_7_gün_{word}".replace(" ", "_")] = f"{_val(key, a7)} ({n7} gün veri)"
    if p7 is not None:
        out[f"önceki_7_gün_{word}".replace(" ", "_")] = f"{_val(key, p7)} ({np7} gün veri)"
    if a7 is not None and p7 is not None:
        out["son_7_günün_öncekine_göre_farkı"] = _diff(key, a7, p7)
        out["yön"] = _direction(a7, p7)
    if a30 is not None:
        out[f"son_30_gün_{word}".replace(" ", "_")] = _val(key, a30)
        month = [r[key] for r in vals if r["date"] >= (end - timedelta(days=29)).isoformat()
                 and r["date"] <= end.isoformat()]
        lo = min(month)
        hi = max(month)
        out["son_30_gün_en_düşük"] = f"{_val(key, lo)} ({_short(next(r['date'] for r in vals if r[key] == lo))})"
        out["son_30_gün_en_yüksek"] = f"{_val(key, hi)} ({_short(next(r['date'] for r in vals if r[key] == hi))})"
    if a90 is not None and n90 > n30:
        out[f"son_90_gün_{word}".replace(" ", "_")] = _val(key, a90)
    if m.goal and m.daily in ("toplam", "uyku"):
        week = [r[key] for r in vals if (end - timedelta(days=6)).isoformat() <= r["date"] <= end.isoformat()]
        if week:
            out["günlük_hedef"] = _val(key, m.goal)
            out["son_7_günde_hedefe_ulaşılan_gün"] = f"{sum(v >= m.goal for v in week)}/{len(week)}"
    if m.daily in ("toplam", "süre") and last["date"] == today.isoformat():
        out["bugün_şimdiye_kadar"] = _val(key, last[key]) + " (gün bitmedi)"
    if key == "sleep_hours":
        nights = [r.get("sleep_stages") or {} for r in vals[-7:]]
        stages = {}
        for k, label, _ in SLEEP_STAGES:
            v = [n[k] for n in nights if n.get(k)]
            if v:
                stages[label] = fmt_hours(mean(v))
        if stages:
            out["son_7_gece_evre_ortalaması"] = stages
    return out


def _dose(w: dict) -> str:
    """'3×8, 60 kg' ya da '30 dk, 5,2 km'"""
    parts = []
    if w.get("sets") and w.get("reps"):
        parts.append(f"{w['sets']}×{w['reps']}")
    elif w.get("sets"):
        parts.append(f"{w['sets']} set")
    if w.get("weight_kg"):
        parts.append(f"{fmt(w['weight_kg'], 1 if w['weight_kg'] % 1 else 0)} kg")
    if w.get("duration_min"):
        parts.append(f"{fmt(w['duration_min'])} dk")
    if w.get("distance_km"):
        parts.append(f"{fmt(w['distance_km'], 1)} km")
    return ", ".join(parts)


def exercise_facts(name: str, items: list[dict]) -> dict | None:
    """Bir hareketin geçmişi: ilk ve son kayıt, en ağır, kaç kez; ağırlık değişimi kodla."""
    rows = [w for w in items if w["name"] == name]
    if not rows:
        return None
    first, last = rows[0], rows[-1]
    out = {"kayıt_sayısı": f"{len(rows)} kayıt", "ilk": f"{_short(first['date'])}: {_dose(first) or 'ayrıntı yok'}",
           "son": f"{_short(last['date'])}: {_dose(last) or 'ayrıntı yok'}"}
    weights = [w for w in rows if w.get("weight_kg")]
    if len(weights) > 1:
        best = max(weights, key=lambda w: w["weight_kg"])
        out["en_ağır"] = f"{fmt(best['weight_kg'], 1 if best['weight_kg'] % 1 else 0)} kg ({_short(best['date'])})"
        change = weights[-1]["weight_kg"] - weights[0]["weight_kg"]
        out["ilkten_sona_ağırlık_farkı"] = ("değişmedi" if not change else
                                            f"{'+' if change > 0 else '-'}{fmt(abs(change), 1 if change % 1 else 0)} kg")
    dist = [w for w in rows if w.get("distance_km")]
    if dist:
        out["toplam_mesafe"] = f"{fmt(sum(w['distance_km'] for w in dist), 1)} km"
    dur = [w for w in rows if w.get("duration_min")]
    if dur:
        out["toplam_süre"] = f"{fmt(sum(w['duration_min'] for w in dur))} dk"
    return out


def workout_facts(items: list[dict], today: date) -> dict:
    if not items:
        return {"durum": "Son 90 günde antrenman kaydı yok."}
    monday = clock.monday_of(today)
    weeks = {}
    for i, label in enumerate(["bu_hafta", "geçen_hafta", "2_hafta_önce", "3_hafta_önce"]):
        start = monday - timedelta(days=7 * i)
        days = {w["date"] for w in items if start.isoformat() <= w["date"] <= (start + timedelta(days=6)).isoformat()}
        weeks[label] = f"{len(days)} gün"
    names = list(dict.fromkeys(w["name"] for w in reversed(items)))          # en son yapılan önce
    recent = {}
    for w in reversed(items):
        if w["date"] < (today - timedelta(days=14)).isoformat():
            break
        recent.setdefault(f"{_short(w['date'])} {WEEKDAYS[date.fromisoformat(w['date']).weekday()]}", []).append(
            f"{w['name']} {_dose(w)}".strip())
    def span(a: int, b: int) -> int:
        lo, hi = (today - timedelta(days=b)).isoformat(), (today - timedelta(days=a)).isoformat()
        return len({w["date"] for w in items if lo <= w["date"] <= hi})
    passed = (today - monday).days + 1
    return {"antrenman_günü_sayısı_haftalara_göre": weeks,
            "bu_hafta_notu": (f"Bu hafta henüz bitmedi: Pazartesi'den bugüne {passed} gün geçti. Haftaları "
                              "karşılaştırırken bunu söyle ya da son 7 gün ile önceki 7 günü karşılaştır."),
            "son_7_gün_antrenman_günü": f"{span(0, 6)} gün",
            "önceki_7_gün_antrenman_günü": f"{span(7, 13)} gün",
            "son_90_gün_antrenman_günü": len({w["date"] for w in items}),
            "hareketler": {n: exercise_facts(n, items) for n in names[:30]},
            "son_14_gün_kayıtları": {d: "; ".join(x) for d, x in recent.items()}}


def data_pack(tb, today: date | None = None) -> dict:
    """Koçun gördüğü her şey; bütün sayılar kodla hesaplanmış ve Türkçe yazılmış."""
    today = today or clock.today()
    start = (today - timedelta(days=DAYS - 1)).isoformat()
    rows = tb.call("health", "get_metrics", start=start, end=today.isoformat())["items"]
    items = tb.call("health", "get_workouts", start=start, end=today.isoformat())["items"]
    profile = tb.call("health", "get_profile")
    pack = {"bugün": f"{_short(today)} {WEEKDAYS[today.weekday()]}",
            "profil": {"yaş": profile.get("age"), "kilo": f"{fmt(profile.get('weight_kg'), 1)} kg",
                       "hedef": profile.get("goal"), "haftalık_antrenman_günü": profile.get("training_days")}}
    from ..services import learning
    r = recovery.readiness(today, tb, learning.constraints()["readiness_offset"])
    if r["score"] is not None:
        pack["bugünkü_hazırlık_skoru"] = {"skor": f"{r['score']}/100", "durum": "düşük" if r["low"] else "iyi",
                                         "açıklama": r["explain"]}
    measures, missing = {}, []
    for m in METRICS:
        f = metric_facts(m.key, rows, today)
        if f:
            measures[m.name] = f
        else:
            missing.append(m.name)
    pack["ölçümler"] = measures
    if missing:
        pack["hiç_gelmeyen_ölçümler"] = missing
    pack["antrenmanlar"] = workout_facts(items, today)
    meals = tb.call("health", "get_meals", start=(today - timedelta(days=6)).isoformat(), end=today.isoformat())["items"]
    if meals:
        tg = nutrition.targets(profile)
        days = {}
        for x in meals:
            d = days.setdefault(x["date"], [0, 0])
            d[0] += x.get("kcal") or 0
            d[1] += x.get("protein_g") or 0
        pack["öğünler_son_7_gün"] = {"not": ("Öğün kaydı isteğe bağlı; kullanıcı her öğünü yazmayabilir. Kayıtlı "
                                            "kalori az diye az yediği sonucunu çıkarma."),
                                     "günlük_hedef": f"{fmt(tg['kcal'])} kcal, {tg['protein_g']} g protein",
                                     **{_short(d): f"{fmt(v[0])} kcal, {round(v[1])} g protein"
                                        for d, v in sorted(days.items())}}
    checks = []
    for i in range(7):
        d = today - timedelta(days=i)
        c = tb.call("health", "get_checkin", day=d.isoformat())["checkin"]
        if c:
            given = [f"{label} {c[k]}/5" for k, label in (("soreness", "kas ağrısı"), ("stress", "stres"),
                                                           ("mood", "enerji")) if c.get(k)]
            checks.append(f"{_short(d)}: {', '.join(given)}" + (f" ({c['note'][:80]})" if c.get("note") else ""))
    if checks:
        pack["durum_bildirimleri"] = checks
    try:
        end = clock.monday_of(today) + timedelta(days=6)
        evs = tb.call("calendar", "list_events", start=today.isoformat(), end=end.isoformat())["events"]
        planned = [f"{clock.nice_time(e['start'])} {e['title'].split('·', 1)[-1].strip()}"
                   for e in evs if e.get("kind") in ("training", "cardio", "light")]
        if planned:
            pack["bu_haftanın_kalan_antrenman_planı"] = planned
    except Exception:
        pass
    return pack


# --- cevap ----------------------------------------------------------------------------------------------

PROMPT = (
    "Kullanıcının kendi verileri hakkında konuşuyorsun. VERİ'nin tamamı uygulamanın kodu tarafından hesaplandı "
    "ve doğru: bütün ölçümlerini (son 90 gün), antrenmanlarını, öğünlerini, durum bildirimlerini ve planını "
    "görüyorsun.\n"
    "Kurallar:\n"
    "1. Önce soruyu tek cümleyle doğrudan cevapla. Sonra veriye dayanan kısa bir yorum yap: eğilim (yön), "
    "kendi ortalamasıyla ve hedefiyle karşılaştırma, ölçümler arasındaki ilişki (ör. az uyuduğu günler ile "
    "hazırlık skoru). En sonda 1-2 somut, uygulanabilir fikir ver.\n"
    "2. Sayıları ve tarihleri VERİ'den AYNEN al. Kendin toplama, çıkarma, ortalama ya da yüzde hesaplama; "
    "VERİ'de olmayan hiçbir sayı yazma.\n"
    "3. Veri yoksa ya da azsa bunu açıkça söyle; tahmin yürütme.\n"
    "4. Rapor gibi değil, sohbet eder gibi yaz: 3-5 cümle, soruyla ilgisi olmayan ölçümü sayma. Başlık, madde "
    "işareti ya da tablo kullanma. Tamamı Türkçe olsun. Soru veriye uymuyorsa (yüksek sandığı değer normalse) bunu "
    "ilk cümlede söyle.\n"
    "5. Tanı koyma, hastalık tahmini yapma, doktordan bahsetme. Ölçümleri yalnız kişinin kendi ortalaması ve "
    "hedefleriyle karşılaştır.\n"
    "6. Genel bilgi gerekirse BİLGİ PARÇALARI'nı kullan; onlardan aldığın cümlenin sonuna [1] gibi numarasını yaz.\n"
    "7. Bir hareket sorulursa (ör. squat, bench) ilk cümlede son kaydını aynen yaz: tarih, set×tekrar ve kilo.\n"
    "8. Bu hafta henüz bitmediyse onu geçen haftanın tamamıyla kıyaslayıp 'azaldı' deme; son 7 günü önceki 7 "
    "günle karşılaştır.\n"
    "9. Öğün kayıtları eksik olabilir; kayıtlı kaloriye bakıp az yediğini söyleme.\n"
    "10. Karşılaştırma sorusunda (daha mı, artıyor mu, azalıyor mu) ilk cümleye Evet, Hayır, Kısmen ya da "
    "Aşağı yukarı aynı diye başla; dayanağı son 7 gün ile önceki 7 gün olsun. Emoji kullanma.")


# --- sayı kontrolü (birimiyle) -------------------------------------------------------------------------
# checks.grounded yalnız sayının bilgilerde geçip geçmediğine bakar. Veri paketi büyük olduğu için orada hemen
# her sayı bir yerde geçer (ör. 120 protein hedefi). Burada sayı BİRİMİYLE birlikte aranır: "HRV'n 120 ms" ancak
# pakette "120 ms" varsa geçer.
UNIT_WORDS = {"saat": "sa", "dakika": "dk", "dakikada": "dk", "kilogram": "kg", "kilo": "kg", "kalori": "kcal",
              "kilometre": "km", "gram": "g", "yüzde": "%"}
UNITS = ("sa", "dk", "ms", "kg", "kcal", "km", "adım", "atım", "nefes", "ml", "g", "gün", "gec", "haf", "kez",
         "kay", "set", "tek", "kat", "pro") + tuple(m[:3] for m in MONTHS)
TOKEN = re.compile(r"%?\d+(?:[.,]\d+)*(?:/\d+)?(?:\s*[×x]\s*\d+)?|[a-zçğıöşü%]+")


def _norm(text: str) -> str:
    text = text.lower().replace("_", " ").replace("\u00a0", " ")
    text = re.sub(r"(?<=\d)\.(?=\d{3}\b)", "", text)          # 8.035 -> 8035
    text = re.sub(r"(?<=\d),(?=\d)", ".", text)                 # 7,4 -> 7.4
    text = re.sub(r"(\d)\s*[x×]\s*(\d)", r"\1×\2", text)        # 3 x 8 -> 3×8
    for long, short in UNIT_WORDS.items():
        text = re.sub(rf"(?<=\d) {long}\b", f" {short}", text)
    return re.sub(r"\s+", " ", text)


def checked(sentence: str, facts_norm: str) -> bool:
    """Cümledeki her sayı, birimiyle (sa, dk, kg, adım, ms, ay adı ...) birlikte bilgilerde de geçiyor mu?"""
    words = TOKEN.findall(_norm(sentence))
    for i, w in enumerate(words):
        if not re.match(r"%?\d", w):
            continue
        if w not in facts_norm and not re.search(rf"(?<![\d.]){re.escape(w)}(?![\d.])", facts_norm):
            return False
        nxt = words[i + 1] if i + 1 < len(words) else ""
        unit = next((u for u in UNITS if nxt.startswith(u)), None)
        if unit and not re.search(rf"(?<![\d.]){re.escape(w)} {re.escape(unit)}", facts_norm):
            return False
    return True


def _focus_text(want: dict) -> str:
    parts = [BY_KEY[k].name for k in want.get("metrics", [])]
    if want.get("exercise"):
        parts.append(want["exercise"])
    elif want.get("workouts"):
        parts.append("antrenmanlar")
    return ", ".join(parts) or "genel durum"


def _trend(name: str, f: dict) -> str | None:
    """'Uyku: son 7 günün ortalaması 7 sa 30 dk, önceki 7 güne göre -8 dk (aşağı yukarı aynı).'"""
    avg7 = next((v for k, v in f.items() if k.startswith("son_7_gün_")), None)
    if avg7:
        text = f"{name}: son 7 günün ortalaması {avg7.split(' (')[0]}"
        if "son_7_günün_öncekine_göre_farkı" in f:
            diff = f["son_7_günün_öncekine_göre_farkı"]
            text += (", önceki 7 günle aynı" if diff == "değişmedi"
                     else f", önceki 7 güne göre {diff} ({f['yön']})")
        return text + "."
    if "ilkten_sona_değişim" in f and f["ilkten_sona_değişim"] != "değişmedi":
        return None                                  # Veri ajanı ilk ölçüme göre değişimi zaten söylüyor
    return None


def exercise_sentence(name: str, pack: dict) -> str:
    f = (pack.get("antrenmanlar", {}).get("hareketler") or {}).get(name)
    if not f:
        return (f"Son {DAYS} günde {name} kaydın yok. Yaptığında bana yazabilir ya da Takvim > Antrenmanlarım'dan "
                "ekleyebilirsin.")
    text = f"{name[0].upper() + name[1:]}: {f['kayıt_sayısı']}; ilki {f['ilk']}, sonuncusu {f['son']}"
    if f.get("ilkten_sona_ağırlık_farkı") and f["ilkten_sona_ağırlık_farkı"] != "değişmedi":
        text += f". İlk kayda göre ağırlık {f['ilkten_sona_ağırlık_farkı']}"
    if f.get("en_ağır"):
        text += f"; en ağırı {f['en_ağır']}"
    return text + "."


def fallback(want: dict, pack: dict, direct: str = "") -> str:
    """Model yokken (ya da cevabı kontrolden geçemezse) kodun yazdığı cevap: Veri ajanının kesin cevabı ve
    odaktaki ölçümlerin eğilimi. Bütün sayılar kodla hesaplanır."""
    out = [direct.strip()] if direct.strip() else []
    if want.get("overall") and not want.get("metrics"):
        trends = []
        for name in ("Uyku", "HRV", "Dinlenik nabız", "Adım", "Aktif kalori", "Kilo"):
            f = pack["ölçümler"].get(name) or {}
            diff = f.get("son_7_günün_öncekine_göre_farkı") or f.get("ilkten_sona_değişim")
            if diff:
                trends.append(f"{name[0].lower() + name[1:] if name != 'HRV' else name} {diff}")
        if trends:
            out.append("Son 7 günün önceki 7 güne göre farkı (kiloda ilk ölçüme göre): " + ", ".join(trends) + ".")
    else:
        for key in want.get("metrics", []):
            name = BY_KEY[key].name
            f = pack["ölçümler"].get(name)
            if f:
                sentence = _trend(name, f)
                if sentence:
                    out.append(sentence)
            elif not direct:
                out.append(f"{name} verin henüz yok.")
    w = pack.get("antrenmanlar", {})
    if want.get("exercise"):
        out.append(exercise_sentence(want["exercise"], pack))
    elif want.get("workouts") or want.get("overall"):
        weeks = w.get("antrenman_günü_sayısı_haftalara_göre")
        if weeks:
            out.append(f"Antrenman kaydın: bu hafta {weeks['bu_hafta']}, geçen hafta {weeks['geçen_hafta']}.")
        elif want.get("workouts"):
            out.append(f"Son {DAYS} günde antrenman kaydın yok.")
    return " ".join(out) or "Bu konuda yorum yapacak kadar verin yok."


LEAD_UNITS = ("sa", "dk", "ms", "kg", "kcal", "km", "adım", "atım", "nefes", "ml", "%")


def lead(want: dict, pack: dict, direct: str, text: str = "") -> tuple[str, list[str]]:
    """Cevabın ilk cümlesi olması gereken kesin bilgi ve cevapta mutlaka geçmesi gereken değerler.
    Ör. "squat'ta kaç kilo?": ("Son squat kaydın 8 Aralık: 3×8, 75 kg.", ["75 kg"])."""
    if want.get("exercise"):
        f = (pack.get("antrenmanlar", {}).get("hareketler") or {}).get(want["exercise"])
        if not f or f["son"].endswith("ayrıntı yok"):
            return "", []
        day, dose = f["son"].split(": ", 1)
        parts = [_norm(x.strip()) for x in dose.split(",")]
        t = fold(text)
        if re.search(r"\bset|tekrar", t):                      # "kaç set yaptım?": set×tekrar geçmeli
            parts = [x for x in parts if "×" in x or "set" in x] or parts
        elif re.search(r"kilo|\bkg|agirlik", t):               # "kaç kilo?": kilo geçmeli
            parts = [x for x in parts if x.endswith(" kg")] or parts
        else:
            parts = parts[-1:]                                  # en az son değer (çoğu zaman kilo) geçmeli
        return f"Son {want['exercise']} kaydın {day}: {dose}.", parts
    # ölçümlerde yalnız değer sorusunda ("dün kaç adım?"); "nasıl", "artıyor mu" gibi yorum sorularında model serbest
    if (want.get("overall") or not want.get("metrics") or not direct.strip()
            or COMPARE.search(fold(text)) or not VALUE.search(fold(text))):
        return "", []
    from .checks import SENTENCE
    first = EMOJI.sub("", (SENTENCE.findall(direct.strip()) or [direct.strip()])[0]).strip()
    words = TOKEN.findall(_norm(first))
    for i, w in enumerate(words):
        nxt = words[i + 1] if i + 1 < len(words) else ""
        if re.match(r"\d", w) and any(nxt.startswith(u) for u in LEAD_UNITS):
            return first, [w]
    return first, []


def with_lead(reply: str, first: str, needed: list[str]) -> str:
    """Modelin cevabında kesin değer yoksa kodun cümlesini başa ekler (ör. squat'ta 75 kg'ı hiç söylememişse)."""
    norm = _norm(reply)
    if not first or all(re.search(rf"(?<![\d.]){re.escape(n)}(?![\d.])", norm) for n in needed):
        return reply
    return first + " " + reply


def direct_answer(text: str, tb, today: date, want: dict) -> str:
    """Veri ajanının kodla yazdığı kesin cevap (dün kaç adım, dün gece kaç saat ...)."""
    from . import data_agent
    if want.get("overall"):
        return data_agent.answer(text, tb, today, {"kind": "summary", "metrics": []})["reply"]
    if want.get("metrics"):
        return data_agent.answer(text, tb, today, {"kind": "metrics", "metrics": want["metrics"]})["reply"]
    return ""


def answer(text: str, tb, llm, today: date | None = None, want: dict | None = None) -> dict:
    """{reply, used_model, focus, sources}"""
    from .checks import FOREIGN, PERSONA, SENTENCE, clean_citations, first_sentences, grounded, with_sources
    from ..rag import format_context, get_kb, references
    today = today or clock.today()
    want = want or wants(text) or {"metrics": [], "exercise": None, "workouts": False, "overall": True}
    pack = data_pack(tb, today)
    direct = "" if COMPARE.search(fold(text)) else EMOJI.sub("", direct_answer(text, tb, today, want))
    code = fallback(want, pack, direct)
    hits = get_kb().search(text, k=2)
    if llm.is_fake:
        if hits and ADVICE.search(fold(text)):          # "uykumu nasıl iyileştirebilirim?": genel bilgi de ekle
            code, _ = with_sources(code + " Genel bilgi: " + first_sentences(hits[0]["text"], 2) + " [1]", hits)
            return {"reply": code, "used_model": False, "focus": _focus_text(want), "sources": references(hits[:1])}
        return {"reply": code, "used_model": False, "focus": _focus_text(want), "sources": []}
    facts = {"veri": pack, "parçalar": format_context(hits) if hits else "", "soru": text, "hazır": code}
    pack = {"veri_ajanının_kesin_cevabı": code, **pack}
    try:
        raw = llm.chat([{"role": "system", "content": PERSONA + " " + PROMPT + "\n\nSORUNUN ODAĞI: "
                         + _focus_text(want) + "\n\nVERİ:\n" + json.dumps(pack, ensure_ascii=False)
                         + ("\n\nBİLGİ PARÇALARI:\n" + format_context(hits) if hits else "")},
                        {"role": "user", "content": text}], profile="yorum")
    except Exception:
        return {"reply": code, "used_model": False, "focus": _focus_text(want), "sources": []}
    reply = first_sentences(clean_citations(FOREIGN.split(raw or "")[0]), 6)
    facts_norm = _norm(json.dumps(facts, ensure_ascii=False))
    kept = [x.strip() for x in SENTENCE.findall(reply) if grounded(x, facts) and checked(x, facts_norm)]
    if len(kept) < 2:                     # cevabın çoğu sayı kontrolünden geçemedi: kodun cevabı
        return {"reply": code, "used_model": False, "focus": _focus_text(want), "sources": [], "raw": raw}
    reply = with_lead(" ".join(kept), *lead(want, pack, direct, text))
    reply, cited = with_sources(reply, hits)
    return {"reply": reply, "used_model": True, "focus": _focus_text(want), "sources": references(hits) if cited else []}
