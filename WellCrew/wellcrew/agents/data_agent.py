"""Veri ajanı: kullanıcının kendi ölçümleri ve kayıtları hakkındaki soruları cevaplar.

Örnekler: "dün kaç adım attım?", "en son hangi verilerimi görebiliyorsun?", "bu hafta nasıl uyudum?",
"nabzım normal mi?", "bugün ne yedim?". Soru önce kurallarla anlaşılır: hangi ölçüm (adım, uyku...) ve hangi
zaman (dün, son 7 gün, bu hafta, en son...). Ölçümler sağlık MCP sunucusundan okunur ve cevaptaki her sayı
kodla hesaplanır; dil modeli kullanılmaz, bu yüzden sayı uyduramaz. Tanı koymaz: değerleri sadece kişinin
kendi ortalamasıyla ve hedefleriyle karşılaştırır.
"""
import re
from datetime import date, datetime, timedelta
from statistics import mean, pstdev

from .. import clock, db
from ..clock import MONTHS, nice_date
from ..metrics import BY_KEY, METRICS, SLEEP_STAGES, fmt, fmt_hours, fmt_metric
from ..rule_parser import fold
from . import nutrition, recovery
from .insight import _dose as insight_dose, _metrics_in

# --- sorunun anlaşılması (desenler fold() edilmiş metinde aranır: küçük harf, ğ->g, ı->i ...) ---------------

# Ölçümlerin (16 tür) sorudaki adları insight._metrics_in'de; burada ölçüm dışı konular var.
METRIC_WORDS = [
    (r"hazirlik|hazir miyim|\bskor", "readiness"),
    (r"(antrenman|idman|spor)\w*\s+(yaptim|yaptigim|yapmisim|yaptik)|kac (gun )?(antrenman|idman)|"
     r"antrenman kayit|antrenmanlarim|\bne(ler)? yaptim\b", "workouts"),
    (r"\bne(ler)? (yedim|ictim)|(kalori|protein)\w* (aldim|yedim)|kac kalori (aldim|yedim)|"
     r"(yedigim|aldigim) (kalori|protein)|ogunlerim|ogun kayit", "meals"),
]
INVENTORY = re.compile(r"hangi (veri|olcum|bilgi)|ne(ler)? gibi (veri|olcum)|\bverilerim|olcumlerim|"
                       r"neleri(mi)? (gor|bil)|ne(yi|leri)? (goruyorsun|gorebiliyorsun|biliyorsun)|elinde (ne|hangi)|"
                       r"(veri|olcum)\w* (geliyor|geldi|gelmiyor|var mi)|telefondan (ne|hangi|veri)")
SUMMARY = re.compile(r"bugun nasilim|durumum (ne|nasil)|genel durum|ozetim|gunumu ozetle|bugunu ozetle|"
                     r"verilerimi ozetle|nasil gidiyorum")
QUESTION = re.compile(r"\?|\bkac|\bne kadar|\bnasil|\bne durumda|\bhangi|\bneler\b|\bm[iu]\b|\bm[iu]y[dm]\w*|"
                      r"\bgoster|\bsoyle|\blistele|\bozetle|\bhesapla|\bne oldu|\bneydi|\bne\b")
# Tavsiye ve bilgi soruları bilgi tabanına (RAG) gider: "kaç adım atmalıyım?", "HRV nedir?", "yürüsem mi?"
ADVICE = re.compile(r"m[ae]li(y[iu]m)?\b|m[ae]li m[iu]y[iu]m|\bgerek|\blazim|olmali|\bnedir|ne demek|\bneden|\bniye|"
                    r"nasil (artir|yukselt|dusur|azalt|iyilestir|gelistir|duzelt)|artirmak|dusurmek|azaltmak|"
                    r"\boner|tavsiye|\bideal|insanlar|normalde|\w+s[ae]m m[iu]\b|\betkil|\betkisi|\bfayda|\bzarar|"
                    r"\bonemli")
# "kilom", "uykum", "yürüdüm", "kaç kiloyum": kendinden söz ediyor. "adım", "maksimum", "akşam" gibi sözler -m ile biter
# ama kendinden söz etmez; "kaç kilo verebilirim", "kaç adım atmalıyım" da geçmiş kaydını değil genel bir bilgiyi sorar.
ABOUT_ME = re.compile(r"\b(benim|bende)\b|\b(?!(adim|gram|kilogram|program|tamam|aksam|devam|toplam|yasam|onem|donem|sistem|"
                      r"ma(x|ks)imum|minimum|optimum|yarim|bakim|dilim|egitim)(u|i|un|in|da|de|a|e)?\b|"
                      r"\w+([ae]bil|m[ae]li|[ae]c[ae]g)\w*)"
                      r"\w{2,}[aeiou]m(u|i|un|in|da|de|a|e)?\b")
GENERAL = re.compile(r"\w{2,}m[ae]k\b|\b\w+l[ae]rd[ae]\b")            # "kilo vermek", "sporcularda"
FOLLOWUP_START = re.compile(r"^(peki|ya|ve|bir de|o zaman|ayrica)\b")
FOLLOWUP_MINUTES = 15

WORD_NUM = {"bir": 1, "iki": 2, "uc": 3, "dort": 4, "bes": 5, "alti": 6, "yedi": 7, "sekiz": 8, "dokuz": 9,
            "on": 10, "on bes": 15, "yirmi": 20, "otuz": 30}
_N = r"(\d{1,3}|" + "|".join(sorted(WORD_NUM, key=len, reverse=True)) + r")"
MONTHS_F = [fold(m) for m in MONTHS]
WEEKDAYS_F = ["pazartesi", "sali", "carsamba", "persembe", "cuma", "cumartesi", "pazar"]


def wants(text: str) -> dict | None:
    """Mesaj kullanıcının kendi verisiyle ilgili bir soruysa ne istendiğini döndürür, değilse None."""
    t = fold(text)
    if ADVICE.search(t):
        return None
    keys = [key for pattern, key in METRIC_WORDS if re.search(pattern, t)]
    if "meals" not in keys:                # "kaç kalori aldım?" yediğidir, yaktığı aktif kalori değil
        keys = _metrics_in(t) + keys
    if INVENTORY.search(t):
        return {"kind": "inventory", "metrics": keys}
    if keys and QUESTION.search(t):
        return {"kind": "metrics", "metrics": keys}
    if SUMMARY.search(t):
        return {"kind": "summary", "metrics": []}
    return None


def about_user(text: str) -> bool:
    """Soru kesin olarak kullanıcının kendi verisi hakkında mı? "Haftada kaç kilo vermek sağlıklı?" içinde "kilo" geçer
    ama genel bir sorudur. Kesin değilse karar kurallara değil dil modeline bırakılır (router.py)."""
    t = fold(text)
    return bool(ABOUT_ME.search(t) or parse_period(t, clock.today()) or len(t.split()) <= 3 and not GENERAL.search(t))


def followup(text: str) -> dict | None:
    """'Peki dün?' gibi kısa bir devam sorusu: son veri sorusunun ölçümleri yeni zamanla sorulur."""
    t = fold(text).strip()
    last = db.get_setting("last_data_query")
    if not last or len(t.split()) > 4 or not parse_period(t, clock.today()):
        return None
    # "Peki dün?", "ya geçen hafta?" devam sorusudur; "bugün ne yesem?" yeni bir sorudur (kendi fiili var)
    if not FOLLOWUP_START.search(t) and not (len(t.split()) <= 2 and t.endswith("?")):
        return None
    try:
        age = clock.now() - datetime.fromisoformat(last["ts"])
    except (KeyError, TypeError, ValueError):
        return None
    if age > timedelta(minutes=FOLLOWUP_MINUTES) or not last.get("metrics"):
        return None
    return {"kind": "metrics", "metrics": last["metrics"]}


def parse_period(t: str, today: date) -> dict | None:
    """Sorudaki zaman. kind: 'day' (tek gün), 'range' (aralık) ya da 'latest' (en son). Yoksa None.
    rel: göreli gün ('bugun', 'dun', 'evvelsi'); uyku sorusunda hangi gecenin kastedildiğini bulmak için."""
    t = fold(t)
    def day(d, rel=None):
        return {"kind": "day", "start": d, "end": d, "rel": rel}

    def span(start, end, label):
        return {"kind": "range", "start": start, "end": min(end, today), "label": label}

    m = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", t)
    if m:
        return day(date(int(m[1]), int(m[2]), int(m[3])))
    m = re.search(r"\b(\d{1,2})\s+(" + "|".join(MONTHS_F) + r")", t) or re.search(r"\b(\d{1,2})[./](\d{1,2})\b", t)
    if m:
        month = MONTHS_F.index(m[2]) + 1 if not m[2].isdigit() else int(m[2])
        try:
            d = date(today.year, month, int(m[1]))
        except ValueError:
            d = None
        if d:
            return day(d if d <= today else d.replace(year=today.year - 1))
    if re.search(r"evvelsi (gun|gece)|onceki (gun|gece)|dunden once|evvelki", t):
        return day(today - timedelta(days=2), "evvelsi")
    if re.search(r"\bdun(ku|un|e)?\b", t):
        return day(today - timedelta(days=1), "dun")
    if re.search(r"\bbugun|\bbu gun\b|\bbu sabah|\bbu gece", t):
        return day(today, "bugun")
    m = re.search(r"\bson " + _N + r" (gun|gece)", t)
    if m:
        n = int(m[1]) if m[1].isdigit() else WORD_NUM[m[1]]
        return span(today - timedelta(days=n - 1), today, f"Son {n} günde")
    m = re.search(r"\bson (?:" + _N + r" )?hafta", t)
    if m:
        n = (int(m[1]) if m[1].isdigit() else WORD_NUM[m[1]]) if m[1] else 1
        return span(today - timedelta(days=7 * n - 1), today, f"Son {7 * n} günde")
    m = re.search(r"\bson (?:" + _N + r" )?ay\b", t)
    if m:
        n = (int(m[1]) if m[1].isdigit() else WORD_NUM[m[1]]) if m[1] else 1
        return span(today - timedelta(days=30 * n - 1), today, f"Son {30 * n} günde")
    monday = clock.monday_of(today)
    if re.search(r"\bbu hafta", t):
        return span(monday, today, "Bu hafta")
    if re.search(r"gecen hafta", t):
        return span(monday - timedelta(days=7), monday - timedelta(days=1), "Geçen hafta")
    if re.search(r"\bbu ay\b|\bbu ayki", t):
        return span(today.replace(day=1), today, "Bu ay")
    if re.search(r"gecen ay", t):
        last_month_end = today.replace(day=1) - timedelta(days=1)
        return span(last_month_end.replace(day=1), last_month_end, "Geçen ay")
    for i, name in enumerate(WEEKDAYS_F):
        if re.search(rf"\b{name}\b", t):
            return day(today - timedelta(days=(today.weekday() - i) % 7))
    if re.search(r"\ben son|\bson (gun|olcum|veri|kayit|deger)|\ben yeni|\bguncel", t):
        return {"kind": "latest"}
    return None


# --- cevap yazımı ---------------------------------------------------------------------------------------------

def _short(d) -> str:
    """'2026-10-30' -> '30 Ekim'"""
    d = date.fromisoformat(d) if isinstance(d, str) else d
    return f"{d.day} {MONTHS[d.month - 1]}"


def _val(key: str, v) -> str:
    return fmt_hours(v) if key == "sleep_hours" else fmt_metric(key, v)


def _name(key: str) -> str:
    """Cümle içinde ölçümün adı: 'Aktif kalori' -> 'aktif kalori', 'HRV' -> 'HRV'."""
    n = BY_KEY[key].name
    return n if n[:2].isupper() else n[0].lower() + n[1:]


def _day_label(key: str, d: date, today: date) -> str:
    if key == "sleep_hours":                       # uyku, uyanılan güne yazılır
        if d == today:
            return "Dün gece"
        if d == today - timedelta(days=1):
            return "Önceki gece"
        return f"{nice_date(d - timedelta(days=1))} gecesi"
    if d == today:
        return "Bugün"
    if d == today - timedelta(days=1):
        return "Dün"
    return nice_date(d)


def _stages(row: dict) -> str:
    stages = row.get("sleep_stages") or {}
    parts = [f"{label if label.isupper() else label.lower()} {fmt_hours(stages[k])}"
             for k, label, _ in reversed(SLEEP_STAGES) if stages.get(k)]
    return f" Evreler: {', '.join(parts)}." if parts else ""


def _goal(key: str, v) -> str:
    m = BY_KEY[key]
    if not m.goal or m.daily != "toplam":
        return ""
    return f" (günlük hedefin {fmt(m.goal)} {m.unit}, %{round(100 * v / m.goal)})"


def _sync_time() -> str | None:
    from ..integrations.shortcuts_sync import last_phone_time
    ts = last_phone_time()
    return ts[11:16] if ts else None


def _one_day(key: str, d: date, rows: dict, today: date) -> str:
    row = rows.get(d.isoformat()) or {}
    v = row.get(key)
    label = _day_label(key, d, today)
    if v is None:
        return f"{label} için {_name(key)} verin yok."
    text = f"{label}: {_val(key, v)}{_goal(key, v)}."
    if BY_KEY[key].daily == "toplam" and d == today:
        sync = _sync_time()
        text += (f" Bu, telefonun son aktarımındaki ({sync}) değer; gün içinde artacak." if sync
                 else " Gün henüz bitmedi; değer artacak.")
    if key == "sleep_hours":
        text += _stages(row)
    return text


def _baseline(key: str, rows: list[dict], d: date) -> str:
    """Değeri kişinin son 30 günlük ortalamasıyla karşılaştırır (hazırlık skorundaki yöntemle)."""
    hist = [r[key] for r in rows if r.get(key) is not None and (d - timedelta(days=30)).isoformat() <= r["date"]
            < d.isoformat()]
    if len(hist) < recovery.MIN_HISTORY:
        return (f" Kendi normalinle karşılaştırmak için en az {recovery.MIN_HISTORY} günlük geçmiş gerekiyor "
                f"(şu an {len(hist)} gün).")
    today_v = next(r[key] for r in rows if r["date"] == d.isoformat())
    floor = recovery.HRV_SD_FLOOR if key == "hrv_ms" else recovery.RHR_SD_FLOOR
    mu = mean(hist)
    z = (today_v - mu) / max(pstdev(hist), floor)
    state = ("her zamankinden belirgin düşük" if z < -1 else "her zamankinden belirgin yüksek" if z > 1
             else "her zamanki aralığında")
    return f" Son 30 günün ortalaman {_val(key, mu)}; bu değer {state}."


def _latest(key: str, rows: list[dict], today: date) -> str:
    vals = [r for r in rows if r.get(key) is not None]
    if not vals:
        return f"{BY_KEY[key].name} verin henüz yok. {BY_KEY[key].phone_tip}"
    by_day = {r["date"]: r for r in rows}
    last = vals[-1]
    d = date.fromisoformat(last["date"])
    m = BY_KEY[key]
    if m.daily == "toplam":
        full = [r for r in vals if r["date"] < today.isoformat()]
        parts = []
        if full:
            parts.append(_one_day(key, date.fromisoformat(full[-1]["date"]), by_day, today))
        if last["date"] == today.isoformat():
            parts.append(_one_day(key, today, by_day, today))
        return " ".join(parts)
    text = _one_day(key, d, by_day, today)
    if key in ("hrv_ms", "resting_hr"):
        text += _baseline(key, rows, d)
    elif m.daily == "son" and len(vals) > 1:
        first = vals[0]
        change = last[key] - first[key]
        text += (f" {_short(first['date'])} tarihindeki ilk ölçümüne göre {fmt(abs(change), m.decimals)} {m.unit} "
                 f"{'artmış' if change > 0 else 'azalmış'}." if abs(change) >= 0.1 else " Önceki ölçümünle aynı.")
    if d < today - timedelta(days=1) and m.daily != "son":
        text += f" ({_short(d)} tarihinden sonra yeni {_name(key)} verisi gelmedi.)"
    return text


def _range(key: str, p: dict, rows: list[dict]) -> str:
    m = BY_KEY[key]
    start, end = p["start"].isoformat(), p["end"].isoformat()
    vals = [(r["date"], r[key]) for r in rows if start <= r["date"] <= end and r.get(key) is not None]
    label = p["label"]
    if not vals:
        return f"{label} {_name(key)} verin yok."
    days = (p["end"] - p["start"]).days + 1
    if m.daily == "toplam":
        total = sum(v for _, v in vals)
        best = max(vals, key=lambda x: x[1])
        text = (f"{label} toplam {_val(key, total)}; veri olan {len(vals)} günde günlük ortalama "
                f"{_val(key, total / len(vals))}. En yüksek gün {nice_date(best[0])} ({_val(key, best[1])}).")
        if m.goal:
            text += f" Günlük hedefe ({fmt(m.goal)} {m.unit}) {sum(v >= m.goal for _, v in vals)} gün ulaştın."
    elif m.daily == "son":
        (d1, v1), (d2, v2) = vals[0], vals[-1]
        text = f"{label} {len(vals)} ölçüm var: {_short(d1)} {_val(key, v1)}"
        text += f", en son {_short(d2)} {_val(key, v2)}." if len(vals) > 1 else "."
    else:
        values = [v for _, v in vals]
        text = (f"{label} {len(vals)} günün {_name(key)} verisi var: ortalama {_val(key, mean(values))} "
                f"(en düşük {_val(key, min(values))}, en yüksek {_val(key, max(values))}).")
    if m.daily != "son" and len(vals) < days:
        text += f" {days - len(vals)} günün verisi eksik."
    return text


def _metric_answer(key: str, p: dict | None, rows: list[dict], today: date) -> str:
    by_day = {r["date"]: r for r in rows}
    m = BY_KEY[key]
    if p is None or p["kind"] == "latest":
        if p is None and m.daily == "toplam":                  # zaman söylenmediyse bugün ve dün
            parts = [_one_day(key, d, by_day, today) for d in (today, today - timedelta(days=1))
                     if (by_day.get(d.isoformat()) or {}).get(key) is not None]
            if parts:
                return " ".join(parts)
        text = _latest(key, rows, today)
        if p is None and key == "sleep_hours":
            week = [r[key] for r in rows if r.get(key) is not None
                    and r["date"] > (today - timedelta(days=7)).isoformat()]
            if len(week) > 1:
                text += f" Son 7 günde {len(week)} gecenin ortalaması {fmt_hours(mean(week))}."
        return text
    if p["kind"] == "range":
        return _range(key, p, rows)
    d = p["start"]
    if key == "sleep_hours" and p.get("rel") in ("bugun", "dun"):
        d = today                                              # "dün gece" = bu sabah uyanılan gece
    elif key == "sleep_hours" and p.get("rel") == "evvelsi":
        d = today - timedelta(days=1)
    text = _one_day(key, d, by_day, today)
    if key in ("hrv_ms", "resting_hr") and (by_day.get(d.isoformat()) or {}).get(key) is not None:
        text += _baseline(key, rows, d)
    return text


def _readiness(tb, today: date) -> str:
    from ..services import learning
    r = recovery.readiness(today, tb, learning.constraints()["readiness_offset"])
    if r["score"] is None:
        why = r["pending"] or ["Bugünün ölçümleri henüz gelmedi; gelince skor kendiliğinden çıkar."]
        return " ".join(["Bugünkü hazırlık skorunu henüz hesaplayamıyorum.", *why,
                         "Nasıl hissettiğini yazarsan şimdilik ona göre hesaplarım."])
    state = "düşük" if r["low"] else "iyi"
    return f"Bugünkü hazırlık skorun {r['score']}/100 ({state}). " + " ".join(r["explain"])


def _workouts(tb, p: dict | None, today: date) -> str:
    if p is None or p["kind"] == "latest":
        p = {"kind": "range", "start": clock.monday_of(today), "end": today, "label": "Bu hafta"}
    label = p.get("label") or _day_label("steps", p["start"], today)
    items = tb.call("health", "get_workouts", start=p["start"].isoformat(), end=p["end"].isoformat())["items"]
    if not items:
        return (f"{label} antrenman kaydın yok. Yaptığın antrenmanı bana yazarak kaydedebilirsin "
                "(ör. 'squat 80 kg 5x5 yaptım').")
    by_day = {}
    for w in items:
        by_day.setdefault(w["date"], []).append(f"{w['name']} {insight_dose(w)}".strip())
    lines = [f"- {nice_date(d)}: {'; '.join(names)}" for d, names in sorted(by_day.items())]
    return f"{label} {len(by_day)} gün antrenman kaydın var:\n" + "\n".join(lines)


def _meals(tb, p: dict | None, today: date) -> str:
    if p is None or p["kind"] == "latest":
        p = {"kind": "day", "start": today, "end": today}
    label = p.get("label") or _day_label("steps", p["start"], today)
    items = tb.call("health", "get_meals", start=p["start"].isoformat(), end=p["end"].isoformat())["items"]
    if not items:
        return f"{label} öğün kaydın yok. Yediğini bana yazarsan kaydederim (ör. 'öğlen mercimek çorbası içtim')."
    kcal = round(sum(x.get("kcal") or 0 for x in items))
    protein = round(sum(x.get("protein_g") or 0 for x in items))
    names = ", ".join(dict.fromkeys(x["name"] for x in items))
    text = f"{label} {len(items)} kayıt var ({names}): toplam {fmt(kcal)} kcal ve {protein} g protein."
    if p["kind"] == "day":
        tg = nutrition.targets(tb.call("health", "get_profile"))
        text += f" Günlük hedefin {fmt(tg['kcal'])} kcal ve {tg['protein_g']} g protein."
    return text


def inventory(tb, today: date) -> str:
    """Koçun gördüğü bütün ölçümler: hangisi var, ne zamandan beri, en son değeri; hangileri hiç gelmedi."""
    rows = tb.call("health", "get_metrics", start=(today - timedelta(days=90)).isoformat(),
                   end=today.isoformat())["items"]
    have, missing = [], []
    for m in METRICS:
        vals = [r for r in rows if r.get(m.key) is not None]
        if not vals:
            missing.append(m.name)
            continue
        first, last = vals[0]["date"], vals[-1]
        span = _short(first) if first == last["date"] else f"{_short(first)} - {_short(last['date'])}"
        have.append(f"- {m.icon} {m.name}: {len(vals)} gün ({span}), en son {_short(last['date'])}: "
                    f"{_val(m.key, last[m.key])}")
    sources = sorted({r.get("source") for r in rows if r.get("source")})
    names = {"iphone": "iPhone kestirmesi", "apple_health": "Apple Health dışa aktarımı", "elle": "elle giriş",
             "demo": "yüklenen dosya"}
    if not have:
        text = "Son 90 günde hiç ölçümün yok."
    else:
        text = (f"Son 90 günde gördüğüm ölçümlerin ({', '.join(names.get(s, s) for s in sources)}):\n"
                + "\n".join(have))
    if missing:
        text += f"\n\nHenüz hiç gelmeyenler: {', '.join(missing)}. Ana sayfadaki “Eksik veriler” kutusunda hangisinin nasıl geleceği yazıyor."
    start = (today - timedelta(days=90)).isoformat()
    workouts = tb.call("health", "get_workouts", start=start, end=today.isoformat())["items"]
    meals = tb.call("health", "get_meals", start=start, end=today.isoformat())["items"]
    text += f"\n\nAyrıca {len(workouts)} antrenman ve {len(meals)} öğün kaydın var."
    from ..integrations.shortcuts_sync import last_phone_time
    ts = last_phone_time()
    if ts:
        text += f" Telefondan gelen son veri: {_short(ts[:10])} {ts[11:16]}."
    return text


def _summary(tb, today: date) -> str:
    """"Bugün nasılım?": hazırlık skoru ve günün şu ana kadarki sayıları."""
    rows = tb.call("health", "get_metrics", start=today.isoformat(), end=today.isoformat())["items"]
    row = rows[0] if rows else {}
    so_far = [f"{_val(key, row[key])}{name} (hedef {fmt(BY_KEY[key].goal)})"
              for key, name in (("steps", ""), ("active_kcal", " aktif kalori"), ("exercise_min", " egzersiz"))
              if row.get(key) is not None]
    return _readiness(tb, today) + (f" Bugün şu ana kadar: {', '.join(so_far)}." if so_far else "")


def answer(text: str, tb, today: date | None = None, want: dict | None = None) -> dict:
    """Soruyu cevaplar: {reply, metrics, kind}. want verilmezse soru wants()/followup() ile anlaşılır."""
    today = today or clock.today()
    want = want or wants(text) or followup(text) or {"kind": "inventory", "metrics": []}
    p = parse_period(text, today)
    keys = want["metrics"]
    if want["kind"] == "summary":
        reply = _summary(tb, today)
    elif want["kind"] == "inventory" and not keys:
        reply = inventory(tb, today)
    else:
        rows = tb.call("health", "get_metrics", start=(today - timedelta(days=95)).isoformat(),
                       end=today.isoformat())["items"]
        answers = []
        for key in keys:
            if key == "readiness":
                answers.append(_readiness(tb, today))
            elif key == "workouts":
                answers.append(_workouts(tb, p, today))
            elif key == "meals":
                answers.append(_meals(tb, p, today))
            else:
                text_ = _metric_answer(key, p, rows, today)
                answers.append(f"{BY_KEY[key].icon} {text_}" if len(keys) > 1 else text_)
        reply = "\n\n".join(answers)
        db.set_setting("last_data_query", {"metrics": keys, "ts": db.now()})
    return {"reply": reply, "metrics": keys, "kind": want["kind"]}
