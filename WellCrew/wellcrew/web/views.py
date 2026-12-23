"""Yeni web arayüzünün (Canlı) ana sayfa verisi.

Veritabanından ve ajanlardan ekranda gösterilecek her şeyi hesaplar: hazır olma skoru, koçun bugünkü kararı,
veri kutuları, 14 günlük geçmiş ve eksik veri türleri. Çizim yapmaz: sayılar ve kısa Türkçe metinler JSON olarak
tarayıcıya gider, çizimi tarayıcıdaki static/ana.js yapar. Bu yüzden burası arayüz açılmadan test edilebilir.

Kural: ana ekranda kullanıcının gerçekten gönderdiği her veri türü kendi kutusunda görünür; hiç gelmeyenler
en alttaki "Eksik veriler" düğmesinin altında bekler. Nabız asla "canlı" gösterilmez: saat verisi belli
saatlerde gelir, bu yüzden her kutuda verinin geldiği zaman yazar.
"""
from datetime import date, timedelta

from .. import clock, config, db
from ..agents import meaning, morning_graph, nutrition, recovery
from ..clock import MONTHS
from ..metrics import BY_KEY, METRICS, fmt
from ..services import actions, learning
from .. import dashboard as dash
from ..dashboard import cap

HISTORY_DAYS = 14
LOOKBACK_DAYS = 95            # bir veri türü bu kadar gün içinde hiç gelmediyse "eksik" sayılır
WATER_GOAL_ML = 2500
WATER_STEP_ML = 250
SLEEP_SHORT = 7               # Toparlanma ajanı 7 saatin altını kısa uyku sayar
EXERCISE_WEEK = 150           # DSÖ: haftada en az 150 dakika orta şiddette hareket

# Kutu renkleri (C. Canlı tasarımı; açık zeminde renk körlüğü testinden geçti): (ana renk, açık ton).
COLOR = {"sleep_hours": ("#6A4CE2", "#B4A6F0"), "hrv_ms": ("#C2417F", "#E0A0BF"),
         "resting_hr": ("#E36414", "#F1B28A"), "steps": ("#0F9A63", "#87CCB1"),
         "water": ("#257DE0", "#92BEF0"), "food": ("#C27C0E", "#E0BE86"),
         # Alttaki küçük kutular da kendi renginde (Ahmet, 16 Aralık: "hepsinin gri olması kötü"). Sıra FILL ile
         # aynı; yan yana gelen kutular renk körlüğü testinden geçti, her kutunun adı da yazılı.
         "exercise_min": ("#00A383", "#80D1C1"), "active_kcal": ("#EE6A2F", "#F6B497"),
         "distance_km": ("#2F6FDB", "#97B7ED"), "vo2max": ("#C93C8E", "#E49EC6"),
         "weight_kg": ("#B7791F", "#DBBC8F"), "walking_hr": ("#E0507A", "#F0A8BC"),
         "resp_rate": ("#1F86A8", "#8FC2D4"), "cardio_recovery": ("#D7354E", "#EB9AA6"),
         "body_fat": ("#0E9FB0", "#86CFD8"), "flights": ("#5560D8", "#AAB0EC"),
         "stand_min": ("#2E9E4F", "#96CEA7"), "mindful_min": ("#7D5BE6", "#BEADF2")}
NEUTRAL = ("#574F68", "#C9C3D6")
SPARK_TINT = {"sleep_hours": "#D2CAF4"}
LEFT = ["sleep_hours", "hrv_ms", "resting_hr"]                     # hazır olmayı belirleyen saat verileri
RIGHT = ["steps", "active_kcal", "exercise_min"]                   # gün içindeki hareket (saat ve telefon)
FILL = ["exercise_min", "active_kcal", "distance_km", "vo2max", "weight_kg", "walking_hr", "resp_rate",
        "cardio_recovery", "body_fat", "flights", "stand_min", "mindful_min"]
# Toplanan türlerin kutusunda hedef ya da dünkü değer yoksa yazan kısa bilgi
TOTAL_SUB = {"distance_km": "Yürüme ve koşu", "flights": "Merdivenle", "stand_min": "Ayakta geçen süre",
             "mindful_min": "Nefes ve meditasyon"}
MEAL_SLOTS = ["breakfast", "lunch", "dinner", "snack"]
SHORT_NAMES = {"resting_hr": "Dinlenik nabız", "vo2max": "VO2max"}

# "Nasıl karar verdim?" oynatılırken her ajanın adımında hangi kutular yanar.
AGENT_TILES = {2: LEFT, 4: ["exercise_min"], 5: ["active_kcal"]}
TAKVIM, TOPARLANMA = 3, 2

# Geri alırken sorulan nedenler (tasarımdaki üç seçenek) ve öğrenme koduyla eşleşmesi.
UNDO_REASONS = [("iyi_hissediyorum", "İyi hissediyorum"), ("saat_uymuyor", "Saat uymuyor"), ("diger", "Başka")]


# --- küçük yardımcılar ----------------------------------------------------------------------------

_LAST_WORD = {0: "sıfır", 1: "bir", 2: "iki", 3: "üç", 4: "dört", 5: "beş", 6: "altı", 7: "yedi", 8: "sekiz",
              9: "dokuz", 10: "on", 20: "yirmi", 30: "otuz", 40: "kırk", 50: "elli"}


def de(hhmm: str) -> str:
    """Saate Türkçe bulunma eki: '16:30' -> "16:30'da", '18:00' -> "18:00'de", '17:45' -> "17:45'te"."""
    h, m = int(hhmm[:2]), int(hhmm[3:5])
    n = h if m == 0 else m
    word = _LAST_WORD[n % 10] if n % 10 else _LAST_WORD[n % 100 if n < 60 else 0]
    back = [ch for ch in word if ch in "aeıioöuü"][-1] in "aıou"
    hard = word[-1] in "fstkçşhp"
    return f"{hhmm}'{'t' if hard else 'd'}{'a' if back else 'e'}"


def short_date(d) -> str:
    """'2026-12-12' -> '12 Ara'"""
    d = date.fromisoformat(d[:10]) if isinstance(d, str) else d
    return f"{d.day} {MONTHS[d.month - 1][:3]}"


def long_date(d) -> str:
    """'2026-12-12' -> '12 Aralık'"""
    d = date.fromisoformat(d[:10]) if isinstance(d, str) else d
    return f"{d.day} {MONTHS[d.month - 1]}"


def day_word(day: str, today: date) -> str:
    """'bugün', 'dün' ya da '12 Aralık'."""
    d = date.fromisoformat(day[:10])
    return "bugün" if d == today else "dün" if d == today - timedelta(days=1) else long_date(d)


def sync_time() -> str | None:
    """Telefonun en son veri gönderdiği an ('2026-12-15T10:30:12') ya da hiç göndermediyse None."""
    from ..integrations.shortcuts_sync import last_phone_time
    return last_phone_time()


def chip(day: str, today: date, sync: str | None) -> str:
    """Kutudaki küçük zaman etiketi: bugün geldiyse telefonun gönderdiği saat, yoksa 'Dün' ya da tarih."""
    if day == today.isoformat():
        return sync[11:16] if sync and sync[:10] == day else "Bugün"
    return "Dün" if day == (today - timedelta(days=1)).isoformat() else short_date(day)


def when_text(day: str, today: date, sync: str | None, prefix: str = "Son veri") -> str:
    if day == today.isoformat() and sync and sync[:10] == day:
        return f"{prefix}: bugün {sync[11:16]}"
    return f"{prefix}: {day_word(day, today)}"


def weight_change(rows: list[dict], today: date) -> float | None:
    """Son 14 gündeki kilo değişimi: pencerenin ilk tartısından son tartısına (en az iki tartı gerekir)."""
    start = (today - timedelta(days=HISTORY_DAYS - 1)).isoformat()
    known = [r["weight_kg"] for r in rows if r.get("weight_kg") is not None and start <= r["date"] <= today.isoformat()]
    return known[-1] - known[0] if len(known) >= 2 else None


def hm(hours: float) -> tuple[int, int]:
    total = round(hours * 60)
    return divmod(total, 60)


def hours_text(hours: float) -> str:
    h, m = hm(hours)
    return f"{h} sa {m} dk" if h else f"{m} dk"


# --- veri türleri ---------------------------------------------------------------------------------

def available(rows: list[dict]) -> set[str]:
    """Kullanıcının son LOOKBACK_DAYS günde en az bir kez gönderdiği veri türleri."""
    return {m.key for m in METRICS if any(r.get(m.key) is not None for r in rows)}


def layout(avail: set[str], has_food: bool = False) -> dict:
    """Ana ekranın yerleşimi. Yuvarlağın yanında yalnız kendiliğinden gelen en önemli veriler durur (Ahmet, 16 Aralık:
    elle girilen yemek kutusu orada anlamsız). Solda hazır olmayı belirleyen saat verileri (uyku, HRV, dinlenik nabız),
    sağda gün içindeki hareket (adım, aktif kalori, egzersiz); biri yoksa yerine sıradaki veri geçer. Kalan veriler
    alttaki satırda; en sonda isteğe bağlı olanlar: su (bir dokunuşla eklenir) ve yemek (yalnız son 14 günde
    sohbette öğün yazıldıysa; öğün yazmak zorunlu değil). Hiç gelmeyenler "Eksik veriler"de."""
    pool = [k for k in FILL if k in avail and k not in RIGHT]
    left = [k for k in LEFT if k in avail]
    right = [k for k in RIGHT if k in avail]
    while len(left) < 3 and pool:
        left.append(pool.pop(0))
    while len(right) < 3 and pool:
        right.append(pool.pop(0))
    # Yine boş yer kaldıysa (Ahmet, 19 Aralık: "sağı solu aşırı boş") o yere gelmesi gereken veri "gelmedi" diye
    # durur ve nasıl geleceğini söyler; böylece kullanıcı neyin eksik olduğunu ana sayfada görür.
    waiting = []
    for side, wanted in ((left, LEFT), (right, RIGHT)):
        for k in wanted:
            if len(side) < 3 and k not in avail and k not in side:
                side.append(k)
                waiting.append(k)
    more = pool + ["water"] + (["food"] if has_food else [])
    missing = [m.key for m in METRICS if m.key not in avail and m.key not in waiting]
    return {"left": left, "right": right, "more": more, "missing": missing, "waiting": waiting}


def color(key: str) -> tuple[str, str]:
    return COLOR.get(key, NEUTRAL)


def _vals(series):
    return [v for _, v in series]


def num_text(key: str, v) -> list[str]:
    """Kutudaki sayı ve birimi: [sayı, birim]. Yüzde Türkçedeki gibi başa yazılır: %21,5."""
    m = BY_KEY[key]
    if m.unit == "%":
        return [f"%{fmt(v, m.decimals)}", ""]
    return [fmt(v, m.decimals), m.unit]


def _ring(pct: float) -> dict:
    pct = max(0.0, min(100.0, pct))
    return {"kind": "ring", "pct": round(pct, 1), "label": f"%{round(pct)}"}


def metric_tile(key: str, rows: list[dict], today: date, sync: str | None, hero: bool) -> dict:
    """Bir saat verisinin kutusu: değer, zaman etiketi, kısa bilgi ve küçük grafik."""
    m = BY_KEY[key]
    c, t = color(key)
    tile = {"key": key, "label": SHORT_NAMES.get(key, m.name), "color": c, "tint": SPARK_TINT.get(key, t)}
    if key == "sleep_hours":
        night = dash.last_night(rows, today)
        d = date.fromisoformat(night["date"])
        h, mi = hm(night["sleep_hours"])
        stages = night.get("sleep_stages") or {}
        sub = (f"Derin {round(stages['derin'] * 60)} dk" if stages.get("derin")
               else f"7 gün ort. {hours_text(dash.average(rows, key, today, 7)[0])}")
        when = ("Dün gece" if d == today else "Önceki gece" if d == today - timedelta(days=1)
                else f"{short_date(d - timedelta(days=1))} gecesi")
        week = dash.series(rows, key, today, 7)
        return {**tile, "value": [[str(h), "sa"], [f"{mi:02d}", "dk"]], "when": when, "sub": sub,
                "spark": {"kind": "bars", "vals": _vals(week), "max": 9, "hot": d == today}}
    if m.daily in ("toplam", "süre"):
        by_day = dash.by_day(rows)
        v = (by_day.get(today.isoformat()) or {}).get(key)
        day = today.isoformat()
        if v is None:
            day, v = dash.latest(rows, key, today)
        num = fmt(v, m.decimals)
        unit = "" if key == "steps" else m.unit
        tile.update({"value": [[num, unit]], "when": chip(day, today, sync)})
        if key == "steps":
            tile.update(sub=f"Hedef {fmt(m.goal)}", spark=_ring(100 * v / m.goal))
        elif key == "active_kcal":
            tile.update(sub=f"Hedef {fmt(m.goal)} kcal", spark=_ring(100 * v / m.goal))
        else:
            week = dash.series(rows, key, today, 7)
            before = (by_day.get((date.fromisoformat(day) - timedelta(days=1)).isoformat()) or {}).get(key)
            word = "Dün" if day == today.isoformat() else "Önceki gün"
            sub = (f"Hedef {fmt(m.goal)} {m.unit}" if m.goal else
                   f"{word} {fmt(before, m.decimals)} {m.unit}" if before is not None else TOTAL_SUB.get(key, ""))
            tile.update(sub=sub, spark={"kind": "bars", "vals": _vals(week), "hot": day == today.isoformat(),
                                        "goal": m.goal})
        return tile
    # anlık ya da seyrek ölçümler: HRV, dinlenik nabız, VO2max, kilo, yürüme nabzı, solunum, vücut yağı...
    day, v = dash.latest(rows, key, today)
    tile.update({"value": [num_text(key, v)], "when": chip(day, today, sync)})
    if key in ("hrv_ms", "resting_hr"):
        band = dash.normal_band(rows, key, day)
        tile["sub"] = f"Normal {fmt(band[0])}–{fmt(band[1])}" if band else "Normalin birkaç günde çıkar"
        tile["spark"] = {"kind": "line", "vals": [x for x in _vals(dash.series(rows, key, date.fromisoformat(day), 7))
                                                  if x is not None]}
    else:
        points = [r[key] for r in rows if r.get(key) is not None and r["date"] <= day]
        ch = dash.change(rows, key, today)
        if key == "weight_kg":
            diff = weight_change(rows, today)
            tile["sub"] = (f"2 haftada {'+' if diff > 0 else '−' if diff < 0 else ''}{fmt(abs(diff), 1)} kg"
                           if diff is not None and round(abs(diff), 1) else
                           "2 haftadır aynı" if diff is not None else "Tartıdan gelir")
        else:
            before = num_text(key, v - ch[0])[0] if ch else None
            tile["sub"] = f"Önceki ölçüm {before}" if before else ("Tartıdan gelir" if key == "body_fat" else "Saat ölçer")
        tile["spark"] = {"kind": "line", "vals": points[-7:]}
    return tile


def water_tile(today: date, water_ml: float, last_ts: str | None) -> dict:
    left = max(0, WATER_GOAL_ML - water_ml)
    c, t = COLOR["water"]
    return {"key": "water", "label": "Su", "color": c, "tint": t, "value": [[fmt(water_ml), "ml"]],
            "when": last_ts[11:16] if last_ts else "", "ml": water_ml, "goal": WATER_GOAL_ML,
            "sub": f"Kalan {fmt(left / 1000, 2).rstrip('0').rstrip(',')} L" if left else "Hedef tamam",
            "spark": {"kind": "glass", "pct": round(min(100, 100 * water_ml / WATER_GOAL_ML), 1)}}


def food_tile(meals: list[dict], target: dict) -> dict:
    c, t = COLOR["food"]
    kcal = sum(m.get("kcal") or 0 for m in meals)
    protein = sum(m.get("protein_g") or 0 for m in meals)
    last = max((m.get("created_at") or "" for m in meals), default="")
    return {"key": "food", "label": "Yemek", "color": c, "tint": t, "value": [[fmt(kcal), "kcal"]],
            "when": last[11:16] if meals else "",
            "sub": f"Protein {fmt(protein)} g" if meals else f"Hedef {fmt(target['kcal'])} kcal",
            "spark": {"kind": "meals", "slots": [any(m.get("meal") == s for m in meals) for s in MEAL_SLOTS]}}


# --- 14 günlük geçmiş (kutuya basınca açılan çekmece) ----------------------------------------------

def _tip(key: str, v) -> str:
    if v is None:
        return "Kayıt yok"
    if key == "sleep_hours":
        return hours_text(v)
    if key == "water":
        return f"{fmt(v / 1000, 2).rstrip('0').rstrip(',')} L"
    if key == "food":
        return f"{fmt(v)} kcal"
    if key == "steps":
        return f"{fmt(v)} adım"
    return " ".join(x for x in num_text(key, v) if x)


def _sentence(key: str, vals: list, last, band, extra: dict) -> str:
    """Çekmecedeki tek cümlelik yorum. Kodla hesaplanır (dil modeli değil); sayılar ölçümlerden gelir."""
    known = [v for v in vals if v is not None]
    lowest = len(known) >= 5 and last is not None and last <= min(known)
    highest = len(known) >= 5 and last is not None and last >= max(known)
    if key == "sleep_hours":
        if last is None:
            return "Dün gecenin uykusu henüz gelmedi."
        first = f"{len(vals)} günün en kısa uykusu. " if lowest else f"{len(vals)} günün en uzun uykusu. " if highest else ""
        rest = (f"{SLEEP_SHORT} saatin altında kaldı; bu hazır olmanı düşürür." if last < SLEEP_SHORT
                else "Toparlanman için yeterli bir uyku.")
        return first + rest
    if key in ("hrv_ms", "resting_hr"):
        if not band:
            return "Normalini bulmak için birkaç günlük veri daha gerekiyor."
        lo, hi, mu, _ = band
        if key == "hrv_ms":
            if last < lo:
                return ("14 günün en düşüğü. " if lowest else "") + "Normalinin altında; vücudun henüz toparlanmadı."
            return "Normalinin üstünde; iyi toparlanmışsın." if last > hi else "Normal aralığında."
        diff = round(last - mu)
        if last > hi:
            return f"Normalinden {diff} atım yüksek; bu bir yorgunluk işareti olabilir."
        return "Normalinin altında; dinlenmiş görünüyorsun." if last < lo else "Normal aralığında."
    if key == "steps":
        goal = BY_KEY["steps"].goal
        if last is None:
            return "Bugünün adımları henüz gelmedi."
        if last >= goal:
            return "Bugünkü adım hedefine ulaştın."
        return f"Hedefe {fmt(goal - last)} adım kaldı. 30 dakikalık yürüyüş yaklaşık 3.000 adım ekler."
    if key == "water":
        left = WATER_GOAL_ML - (last or 0)
        return f"Hedefe {fmt(left)} ml kaldı. Bardağa basınca 250 ml eklenir." if left > 0 else "Bugünkü su hedefine ulaştın."
    if key == "food":
        target = extra["target"]["kcal"]
        if not last:
            return "Bugün henüz öğün kaydetmedin. Ne yediğini koça yazman yeter."
        left = target - last
        return (f"Bugün {fmt(last)} kcal yedin; hedefine {fmt(left)} kcal kaldı." if left > 0
                else f"Bugün {fmt(last)} kcal yedin; hedefine ulaştın.")
    if key == "exercise_min":
        week = sum(v or 0 for v in vals[-7:])
        return (f"Son 7 günde {fmt(week)} dakika: haftalık {EXERCISE_WEEK} dakika hedefini geçtin." if week >= EXERCISE_WEEK
                else f"Son 7 günde {fmt(week)} dakika; haftalık hedefe {fmt(EXERCISE_WEEK - week)} dakika kaldı.")
    if key == "active_kcal":
        goal = BY_KEY["active_kcal"].goal
        if last is None:
            return "Bugünün aktif kalorisi henüz gelmedi."
        return "Bugünkü hedefe ulaştın." if last >= goal else f"Hedefe {fmt(goal - last)} kcal kaldı."
    if key == "distance_km":
        week = sum(v or 0 for v in vals[-7:])
        return f"Son 7 günde toplam {fmt(week, 1)} km yürüdün ya da koştun."
    if key == "weight_kg":
        diff = extra["weight_change"]
        if diff is None:
            return "Gelişimi görmek için birkaç tartı daha gerekiyor."
        if round(abs(diff), 1) < 0.2:
            return "Kilon iki haftadır neredeyse aynı."
        return f"İki haftada {fmt(abs(diff), 1)} kg {'verdin' if diff < 0 else 'aldın'}."
    if key == "vo2max":
        return "Saat bunu dışarıdaki tempolu yürüyüş ve koşularda ayda birkaç kez ölçer."
    week = [v for v in vals[-7:] if v is not None]
    if key in ("flights", "stand_min", "mindful_min"):
        if not week:
            return "Son 7 günde kayıt yok."
        total = sum(week)
        if key == "flights":
            return f"Son 7 günde toplam {fmt(total)} kat çıktın."
        if key == "stand_min":
            return f"Son 7 günde ayakta geçen süre günde ortalama {fmt(total / len(week))} dakika."
        return f"Son 7 günde toplam {fmt(total)} dakika nefes ve meditasyon."
    if not known:
        return ""
    avg = sum(known) / len(known)
    if key == "walking_hr":
        return (f"{len(vals)} günlük ortalaman {fmt(avg)} atım/dk. Aynı tempoda bu sayının zamanla düşmesi "
                "formunun arttığını gösterir.")
    if key == "resp_rate":
        return f"Uykuda dakikada ortalama {fmt(avg, 1)} nefes. Koç bunu yalnız gösterir."
    if key == "cardio_recovery":
        return (f"Son antrenmandan 1 dakika sonra nabzın {fmt(last)} atım düştü. Bu sayının yüksek olması iyidir."
                if last is not None else "")
    if key == "body_fat":
        if len(known) < 2:
            return "Gelişimi görmek için birkaç ölçüm daha gerekiyor."
        diff = known[-1] - known[0]
        return ("Vücut yağın iki haftadır neredeyse aynı." if round(abs(diff), 1) < 0.3
                else f"İki haftada vücut yağın {fmt(abs(diff), 1)} puan {'azaldı' if diff < 0 else 'arttı'}.")
    return ""


REFS = {"sleep_hours": f"Kısa uyku sınırı: {SLEEP_SHORT} saat", "steps": "Hedef: 8.000 adım",
        "water": "Hedef: 2,5 L", "exercise_min": "Hedef: günde 30 dk", "active_kcal": "Hedef: 500 kcal",
        "distance_km": "Yürüme ve koşu mesafesi", "weight_kg": "Tartıdan ya da elle girilir",
        "vo2max": "Kondisyon seviyen (ml/kg/dk)", "walking_hr": "Yürürken ortalama nabız",
        "resp_rate": "Uykuda dakikadaki nefes sayısı", "cardio_recovery": "Antrenmandan 1 dakika sonraki nabız düşüşü",
        "body_fat": "Tartıdan ya da elle girilir", "flights": "Merdivenle çıkılan kat",
        "stand_min": "Ayakta geçen dakikalar", "mindful_min": "Nefes ve meditasyon dakikaları"}


def history(key: str, rows: list[dict], today: date, sync: str | None, extra: dict) -> dict:
    """Bir verinin son 14 günü: sütun ya da nokta grafiği, hedef çizgisi, normal aralık ve tek cümle yorum."""
    days = [(today - timedelta(days=HISTORY_DAYS - 1 - i)).isoformat() for i in range(HISTORY_DAYS)]
    c, t = color(key)
    out = {"key": key, "color": c, "tint": t,
           "range": f"Son {HISTORY_DAYS} gün: {long_date(days[0])} – {long_date(days[-1])}"}
    band = None
    if key == "water":
        by = extra["water_days"]
        vals = [by.get(d) for d in days]
        vals[-1] = extra["water_today"]
        out.update(title="Su", kind="bar", max=max([WATER_GOAL_ML * 1.2] + [v or 0 for v in vals]), goal=WATER_GOAL_ML,
                   big=[fmt(extra["water_today"]), "ml"],
                   when=f"Son kayıt: bugün {extra['water_last'][11:16]}" if extra["water_last"] else "Bugün kayıt yok",
                   ref=REFS["water"])
    elif key == "food":
        by = extra["food_days"]
        vals = [by.get(d) for d in days]
        vals[-1] = vals[-1] or 0
        target = extra["target"]["kcal"]
        first = min(by) if by else None
        out.update(title="Yemek", kind="bar", max=max([target * 1.25] + [v or 0 for v in vals]), goal=target,
                   big=[fmt(vals[-1]), "kcal"], ref=f"Hedef: {fmt(target)} kcal",
                   when=(f"Son kayıt: bugün {extra['food_last'][11:16]}" if extra["food_last"]
                         else "Bugün kayıt yok"))
        if first and first > days[0]:
            out["note"] = f"{long_date(first)} öncesinde kayıt yok"
    else:
        m = BY_KEY[key]
        ser = dash.series(rows, key, today, HISTORY_DAYS)
        vals = [v for _, v in ser]
        last_day, last_v = dash.latest(rows, key, today)
        out.update(title=m.name, when=when_text(last_day, today, sync), big=_big(key, last_v),
                   ask=f"{m.name} verimi yorumlar mısın?" if last_v is not None else "")
        if m.daily in ("ortalama", "son"):
            known = [v for v in vals if v is not None]
            band = dash.normal_band(rows, key, last_day) if key in ("hrv_ms", "resting_hr") else None
            lo = min(known + ([band[0]] if band else [])) if known else 0
            hi = max(known + ([band[1]] if band else [])) if known else 1
            pad = max((hi - lo) * 0.2, 1 if key not in ("weight_kg", "body_fat", "resp_rate") else 0.3)
            out.update(kind="dot", lo=lo - pad, hi=hi + pad, sparse=m.daily == "son")
            if band:
                out["band"] = [round(band[0], 1), round(band[1], 1)]
                out["ref"] = f"Normal aralık: {fmt(band[0])}–{fmt(band[1])} {m.unit}"
            else:
                out["ref"] = REFS.get(key, "")
        else:
            top = max([v for v in vals if v is not None] + [m.goal or 0])
            out.update(kind="bar", max=(top * 1.12) if key != "sleep_hours" else max(9, top * 1.05),
                       goal=SLEEP_SHORT if key == "sleep_hours" else m.goal, ref=REFS.get(key, ""))
    out["cols"] = [{"v": v, "tip": _tip(key, v), "label": "Bugün" if i == HISTORY_DAYS - 1 else str(int(d[8:]))}
                   for i, (d, v) in enumerate(zip(days, vals))]
    last_for_text = vals[-1] if key in ("steps", "water", "food", "active_kcal", "sleep_hours") else (
        next((v for v in reversed(vals) if v is not None), None))
    out["ai"] = _sentence(key, vals, last_for_text, band, extra)
    return out


def _big(key: str, v) -> list[str]:
    if v is None:
        return ["–", ""]
    if key == "sleep_hours":
        return [hours_text(v), ""]
    return [fmt(v), "adım"] if key == "steps" else num_text(key, v)


# --- koçun bugünkü kararı --------------------------------------------------------------------------

def _short_title(title: str) -> str:
    """'WellCrew · Hafif seans: yürüyüş ve esneme' -> 'Hafif seans'"""
    return title.split("·", 1)[-1].split(":", 1)[0].strip()


def _when_phrase(ts: str, today: date) -> str:
    """'2026-12-16T16:30' -> "yarın 16:30'da" """
    d = date.fromisoformat(ts[:10])
    word = ("bugün" if d == today else "yarın" if d == today + timedelta(days=1)
            else clock.WEEKDAYS[d.weekday()] if 0 < (d - today).days < 7 else long_date(d))
    return f"{word} {de(ts[11:16])}"


def pill_text(a: dict, today: date, undone: bool = False) -> str:
    """Koçun eyleminin kısa hâli: 'Alt vücut A yarın 16:30'da'. undone=True ise eski hâli."""
    p, kind = a["payload"], a["action_type"]
    if kind == "move_event":
        return f"{_short_title(p['title'])} {_when_phrase(p['old_start'] if undone else p['new_start'], today)}"
    if kind == "create_event":
        ev = p["event"]
        return ("Eklenen seans kaldırıldı" if undone
                else f"{_short_title(ev['title'])} {_when_phrase(ev['start'], today)}")
    if kind == "create_tasks":
        return "Alışveriş listesi kaldırıldı" if undone else "Alışveriş listesi hazır"
    return "Plan eski hâline döndü" if undone else cap(dash.relative(a["summary"], today))


def undone_text(a: dict, today: date) -> str:
    """Kullanıcı koçun kararını geri aldıktan sonraki mesaj."""
    if a["action_type"] == "move_event":
        p = a["payload"]
        return (f"Geri aldın: {_short_title(p['title'])} yine {_when_phrase(p['old_start'], today)}. "
                "Nedenini not ettim; bir dahakine buna göre karar veririm.")
    return "Geri aldın; planın eski hâline döndü. Nedenini not ettim; bir dahakine buna göre karar veririm."


NO_DATA = ("Henüz sağlık verin yok. Ayarlar > Hesap'tan Sağlık uygulamandaki verileri yükle ya da iPhone'unu bağla; "
           "sonra her sabah verine bakarım.")


WAIT_SUB = {"sleep_hours": "Gece saati tak", "hrv_ms": "Saat uyurken ölçer", "resting_hr": "Saat gün boyu ölçer",
            "steps": "Telefon ve saat sayar", "active_kcal": "Saat hesaplar", "exercise_min": "Saat sayar"}


def waiting_tile(key: str) -> dict:
    """Henüz hiç gelmeyen bir verinin yer tutan kutusu: değer yerine çizgi ve nasıl geleceği."""
    m = BY_KEY[key]
    c, t = NEUTRAL
    return {"key": key, "label": SHORT_NAMES.get(key, m.name), "color": c, "tint": t, "value": [["–", ""]],
            "when": "Henüz gelmedi", "sub": WAIT_SUB.get(key, "Telefondan gelir"), "spark": {}, "waiting": True}


def waiting_history(key: str, today: date) -> dict:
    """Gelmeyen verinin çekmecesi: ne olduğu ve gelmesi için ne yapılır."""
    m = BY_KEY[key]
    c, t = NEUTRAL
    days = [(today - timedelta(days=HISTORY_DAYS - 1 - i)).isoformat() for i in range(HISTORY_DAYS)]
    return {"key": key, "color": c, "tint": t, "title": m.name, "kind": "bar", "max": 1, "goal": None,
            "range": f"Son {HISTORY_DAYS} gün: {long_date(days[0])} – {long_date(days[-1])}",
            "big": ["–", ""], "when": "Bu veri henüz hiç gelmedi", "ask": "",
            "ai": f"{meaning.PLAIN[key]} Gelmesi için: {m.phone_tip}", "ref": "",
            "cols": [{"v": None, "tip": "", "label": "Bugün" if i == HISTORY_DAYS - 1 else str(int(d[8:]))}
                     for i, d in enumerate(days)]}


def no_score_note(ready: dict, rows: list[dict], today: date) -> str:
    """Hazır olma puanı çıkmadıysa ne eksik, kullanıcı ne yapabilir (Ahmet, 19 Aralık: "verilerim eksik diye bir
    şey yapmaması normal mi?"). Ölçüm yoksa koç durumunu sorar: durum bildirimi tek başına da puan verir."""
    slept = any(r.get("sleep_hours") is not None for r in rows)
    parts = ["Bu sabah uyku verin gelmedi." if slept else
             "Saatinden uyku verisi gelmiyor; geceleri saati takarsan uykunu da hesaba katarım."]
    parts += ready.get("pending", [])[:1]
    parts.append("Kendini nasıl hissettiğini yaz (ör. \"biraz yorgunum\"), hazır olma puanını ona göre "
                 "hesaplayayım.")
    return " ".join(parts)


def coach(today: date, ready: dict) -> dict:
    """Koçun bugünkü mesajı ve (varsa) geri alınabilir ana eylemi.
    state: 'run' (bugünkü kontrol yapılmadı), 'none' (değişiklik gerekmedi), 'tip' (Takvim ajanı kapalı; değişikliği
    yapmadı, önerdi), 'moved' (değişiklik yaptı, geri alınabilir), 'undone' (kullanıcı geri aldı)."""
    notes = db.list_notifications(1)
    note = notes[0] if notes else None
    dec = dash.decision(note, [db.get_action(i) for i in (note or {}).get("action_ids", [])])
    fresh = db.get_setting("last_morning") == today.isoformat()
    if dec is None or not fresh or dec["routine"] == "pazar":
        text = "Bugünkü kontrol henüz yapılmadı. Her sabah 07:00'den sonra verine bakarım; gerekirse antrenmanını taşırım."
        if dec and dec["routine"] == "pazar":
            text = "Haftalık planın hazır. " + text
        return {"state": "run", "text": text}
    if dec["state"] == "none":
        tips = db.get_setting("morning_tips")
        if tips:            # Takvim ajanı kapalı: koç değişikliği yapmadı, öneri olarak yazdı
            lead = dash.lead(ready)
            parts = ([lead[1]] if lead else []) + [cap(dash.relative(t, today)) + "." for t in tips]
            return {"state": "tip", "text": " ".join(parts + [morning_graph.TIPS_NOTE])}
        if ready["score"] is None:
            text = "Bugün için ölçüm gelmedi, planın aynı kalıyor."
        elif ready["low"] and not morning_graph.agent_on(morning_graph.TOPARLANMA):
            text = "Hazır olman düşük. Toparlanma ajanı kapalı olduğu için planını değiştirmedim."
        else:
            word = "düşük" if ready["low"] else "orta" if ready["score"] < 65 else "iyi"
            text = f"Hazır olman {word}. Bugün planında değişiklik gerekmedi."
        return {"state": "none", "text": text}
    p = dec["primary"]
    if dec["state"] == "undone":
        return {"state": "undone", "text": undone_text(p, today), "pill": pill_text(p, today, undone=True),
                "actionId": p["id"]}
    p, lead = actions.current(p), dash.lead(ready)
    parts = ([lead[1]] if lead else []) + [cap(dash.relative(p["summary"], today)) + ".", p["payload"].get("memory_note")]
    parts += [cap(dash.relative(a["summary"], today)) + "." for a in dec["others"][:2]]
    return {"state": "moved", "text": " ".join(filter(None, parts)), **action_view(p, today)}


def action_view(a: dict, today: date) -> dict:
    """Geri alınabilir eylemin düğmesi: kısa metni, geri alınınca yazacağı metin ve sorulacak nedenler."""
    return {"actionId": a["id"], "kind": a["action_type"], "pill": pill_text(a, today),
            "undonePill": pill_text(a, today, undone=True),
            "reasons": [{"code": c, "label": lab} for c, lab in UNDO_REASONS]}


def chat_action(state: dict) -> dict | None:
    """Sohbette yapılan değişiklik: cevabın altında "Geri al" ile görünür. Birkaç değişiklik varsa birlikte geri
    alınır. "Haftamı planla"nın düğmesi yoktur: plan takvimden tek tek düzenlenir."""
    ids = state.get("action_ids") or []
    if not ids or state.get("intent") == "plan":
        return None
    out = action_view(db.get_action(ids[0]), clock.today())
    if len(ids) > 1:
        actions.link(ids)
        out.update(pill=f"{len(ids)} değişiklik yaptım", undonePill="Hepsi geri alındı")
    return out


def replay(today: date, hero: list[str]) -> dict:
    """Bugünkü sabah kontrolünün adımları ("Nasıl karar verdim?"), ajan günlüğünden."""
    steps = dash.steps(db.last_run("morning", today.isoformat()))
    for s in steps:
        s.update(hl=[k for k in AGENT_TILES.get(s["agent"], []) if k in hero], pill=s["agent"] == TAKVIM,
                 arc=s["agent"] == TOPARLANMA)
    return {"time": steps[0]["time"] if steps else "", "steps": steps}


def inside() -> bool:
    """Sunum görünümü: ajanlar, yapay zekâ seçimi, "Nasıl karar verdim?" ve model adı görünsün mü?
    Müşteri bunları görmez (Ahmet, 19 Aralık: "yapay zekanın nasıl çalıştığını bilmesine gerek yok"); yönetici
    hocaya gösterirken Ayarlar > Hesap'tan açar. Girişsiz (tek kişilik, yerel) kurulumda hep açıktır."""
    return not config.AUTH or bool(db.get_setting("sunum_gorunumu", False))


def model_note(llm) -> str:
    if llm.is_fake:
        return "Yapay zekâ şu an kapalı; koç kural tabanlı yedekle cevap veriyor."
    if config.LLM_PROVIDER == "api" and "evren" in config.API_BASE_URL:
        return f"Yapay zekâ: EVREN ({llm.model}), yerli altyapı"
    return f"Yapay zekâ: {llm.model}"


# --- sayfanın bütünü -------------------------------------------------------------------------------

def ready_view(ready: dict) -> dict:
    score = ready["score"]
    if score is None:
        word, state = "Nasılsın?", "none"
    elif ready["low"]:
        word, state = "Dinlen", "low"
    elif score < 65:
        word, state = "Hafif çalış", "mid"
    else:
        word, state = "Hazırsın", "good"
    return {"score": score, "threshold": ready["threshold"], "word": word, "state": state}


def ana(tb, llm) -> dict:
    today = clock.today()
    start = (today - timedelta(days=LOOKBACK_DAYS)).isoformat()
    rows = tb.call("health", "get_metrics", start=start, end=today.isoformat())["items"]
    sync = sync_time()
    h0 = (today - timedelta(days=HISTORY_DAYS - 1)).isoformat()
    meals = tb.call("health", "get_meals", start=h0, end=today.isoformat())["items"]
    avail = available(rows)
    lay = layout(avail, has_food=bool(meals))
    hero = lay["left"] + lay["right"]
    cons = learning.constraints()
    ready = recovery.readiness(today, tb, cons["readiness_offset"])
    target = nutrition.targets(db.get_profile())

    meals_today = [m for m in meals if m["date"] == today.isoformat()]
    food_days = {}
    for m in meals:
        food_days[m["date"]] = food_days.get(m["date"], 0) + (m.get("kcal") or 0)
    water_days = db.water_by_day(h0, today.isoformat())
    water_today = water_days.get(today.isoformat(), 0)
    water_last = db.water_last(today.isoformat())
    food_last = max((m.get("created_at") or "" for m in meals_today), default="") or None

    def tile(key, is_hero=True):
        if key in lay["waiting"]:
            return waiting_tile(key)
        if key == "water":
            return water_tile(today, water_today, water_last)
        if key == "food":
            return food_tile(meals_today, target)
        return metric_tile(key, rows, today, sync, is_hero)

    extra = {"hero": hero, "target": target, "water_days": water_days, "water_today": water_today,
             "water_last": water_last, "food_days": food_days, "food_last": food_last,
             "weight_change": weight_change(rows, today)}
    keys = hero + lay["more"]
    state = coach(today, ready)
    if not avail and config.AUTH and not db.demo_mode():     # yeni hesap: önce verisini eklesin
        state = {"state": "data", "text": NO_DATA}
    elif ready["score"] is None and state["state"] in ("run", "none"):
        note = no_score_note(ready, rows, today)
        state = {**state, "text": (state["text"] + " " + note) if state["state"] == "run" else note, "ask": True}
    return {
        "today": today.isoformat(),
        "demo": db.demo_mode(),
        "sync": (f"{'' if sync[:10] == today.isoformat() else short_date(sync) + ' '}{sync[11:16]}"
                 if sync else None),
        "ready": ready_view(ready),
        "coach": state,
        "chips": chips(state["state"], state.get("kind"), state.get("ask", False)),
        "replay": replay(today, hero),
        "agents": [name for name, _, _ in dash.AGENTS],
        "agentsOff": [i for i, (name, _, _) in enumerate(dash.AGENTS) if not morning_graph.agent_on(name)],
        "left": [tile(k) for k in lay["left"]],
        "right": [tile(k) for k in lay["right"]],
        "more": [tile(k, False) for k in lay["more"]],
        "missing": [{"label": BY_KEY[k].name, "hint": BY_KEY[k].phone_tip} for k in lay["missing"]],
        "history": {k: waiting_history(k, today) if k in lay["waiting"] else history(k, rows, today, sync, extra)
                    for k in keys},
        "model": model_note(llm),
        "inside": inside(),
        "waterStep": WATER_STEP_ML,
    }


WHY_CHIP = {"move_event": "Neden taşıdın?", "change_events": "Neden değiştirdin?", "create_event": "Neden ekledin?"}


def chips(state: str, kind: str | None = None, ask: bool = False) -> list[str]:
    """Sohbet kutusunun altındaki üç hazır soru. Koç bugün bir şeyi değiştirdiyse ilki onun nedenini sorar
    ('Neden taşıdın?'); cevabı Baş Koç eylem kaydından verir (explain.explain_last)."""
    if ask:             # ölçüm yok: koç durumunu soruyor, hazır cevaplar onu verir
        return ["Bugün iyiyim", "Biraz yorgunum", "Kaslarım ağrıyor"]
    first = [WHY_CHIP.get(kind or "move_event", "Neden değiştirdin?")] if state == "moved" else []
    return (first + ["Bugün ne yesem?", "Bugün nasılım?", "Dün kaç adım attım?"])[:3]
