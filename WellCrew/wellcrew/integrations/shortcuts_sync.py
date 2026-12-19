"""iPhone Kestirmeler (Shortcuts) ile her gün gelen sağlık verisini içe aktarır.

Telefondaki kestirme son 3 günün ölçümlerini bir metin dosyasına yazar ve iCloud Drive'daki
Kestirmeler/WellCrew klasörüne kaydeder (her gün için bir dosya; gün içinde tekrar çalışırsa üzerine yazar).
Bilgisayardaki iCloud uygulaması klasörü eşitler; WellCrew yeni ya da değişen dosyaları okuyup günlük
ölçümlere ekler. Dosyanın her satırı tek bir ölçümdür:

    kod;başlangıç;bitiş;değer;birim;kaynak

Kodlar: adim, kalori, egzersiz, mesafe, nabiz (dinlenik nabız), hrv, uyku, vo2, kilo; ayrıca yurume_nabiz,
solunum, kardiyo_toparlanma, yag, kat, ayakta, farkindalik (tam liste: wellcrew/metrics.py). Tarihler ISO 8601
(2026-10-30T07:12:00+03:00) ya da telefonun kendi biçiminde (30 Eki 2026 07:12) olabilir; sayılarda virgül de
nokta da olabilir. Kurulum: docs/KESTIRME_REHBERI.md. Veri sadece senin iCloud hesabından geçer.
"""
import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

from .. import config, db
from ..metrics import ASLEEP_STAGES, METRICS
from ..rule_parser import fold

SOURCE = "iphone"

# Satırın ilk alanı -> günlük ölçüm alanı. Kestirme kendi Türkçe ya da İngilizce adını yazarsa da tanınsın diye
# eş anlamlılar var (karşılaştırma Türkçe karakterler sadeleştirilerek yapılır).
FIELDS = {
    "adim": "steps", "adimlar": "steps", "adim sayisi": "steps", "steps": "steps", "step count": "steps",
    "kalori": "active_kcal", "aktif enerji": "active_kcal", "aktif kalori": "active_kcal",
    "aktif enerji harcamasi": "active_kcal", "active energy": "active_kcal", "active energy burned": "active_kcal",
    "nabiz": "resting_hr", "dinlenik nabiz": "resting_hr", "dinlenme nabzi": "resting_hr",
    "dinlenik kalp atis hizi": "resting_hr", "dinlenme kalp atis hizi": "resting_hr",
    "dinlenik kalp hizi": "resting_hr", "dinlenme kalp hizi": "resting_hr", "resting heart rate": "resting_hr",
    "hrv": "hrv_ms", "kalp atis hizi degiskenligi": "hrv_ms", "kalp hizi degiskenligi": "hrv_ms",
    "heart rate variability": "hrv_ms",
    "uyku": "sleep_hours", "uyku analizi": "sleep_hours", "sleep": "sleep_hours", "sleep analysis": "sleep_hours",
    "vo2": "vo2max", "vo2max": "vo2max", "vo2 max": "vo2max", "vo2 maks": "vo2max", "kardiyo formu": "vo2max",
    "kardiyo uygunlugu": "vo2max", "cardio fitness": "vo2max",
    "kilo": "weight_kg", "agirlik": "weight_kg", "vucut agirligi": "weight_kg", "weight": "weight_kg",
    "body mass": "weight_kg",
    "egzersiz": "exercise_min", "egzersiz dakikalari": "exercise_min", "egzersiz suresi": "exercise_min",
    "exercise": "exercise_min", "exercise minutes": "exercise_min", "exercise time": "exercise_min",
    "apple exercise time": "exercise_min",
    "mesafe": "distance_km", "yurume + kosu mesafesi": "distance_km", "yurume ve kosu mesafesi": "distance_km",
    "yurume kosu mesafesi": "distance_km", "yurume mesafesi": "distance_km", "distance": "distance_km",
    "walking + running distance": "distance_km", "walking running distance": "distance_km",
    "distance walking running": "distance_km",
    "yurume nabzi": "walking_hr", "yurume kalp atis hizi": "walking_hr", "yurume kalp hizi": "walking_hr",
    "walking heart rate": "walking_hr",
    "solunum hizi": "resp_rate", "solunum orani": "resp_rate", "respiratory rate": "resp_rate",
    "kardiyo toparlanmasi": "cardio_recovery", "toparlanma nabzi": "cardio_recovery",
    "heart rate recovery": "cardio_recovery",
    "vucut yagi": "body_fat", "vucut yag orani": "body_fat", "yag orani": "body_fat", "body fat": "body_fat",
    "cikilan katlar": "flights", "cikilan kat sayisi": "flights", "kat cikma": "flights", "katlar": "flights",
    "flights": "flights",
    "ayakta kalma": "stand_min", "ayakta durma suresi": "stand_min", "ayakta kalma dakikalari": "stand_min",
    "apple stand time": "stand_min", "stand minutes": "stand_min",
    "farkindalik oturumu": "mindful_min", "mindful session": "mindful_min", "mindfulness": "mindful_min",
}
for _m in METRICS:                                     # katalogdaki kod ve tür adları da tanınsın
    for _name in (_m.code, _m.health_name, _m.health_en):
        FIELDS.setdefault(fold(_name), _m.key)
HEADERS = {"kod", "code", "tur", "type"}               # başlık satırının ilk alanı
# Günlük ortalama ("ortalama" ve "son" türleri; kilo ayrıca günün son tartısı). Adım, kalori, egzersiz, mesafe gibi
# türler günlük toplam.
AVERAGE = {m.key for m in METRICS if m.daily in ("ortalama", "son")} - {"weight_kg"}
DURATION = {m.key for m in METRICS if m.daily == "süre"}     # değer yok: başlangıç-bitiş arası dakika toplanır
# Gün içinde sadece artar: günün bir kısmını kapsayan dosya küçültmesin
KEEP_MAX = {m.key for m in METRICS if m.daily in ("toplam", "süre")} | {"sleep_hours"}
COUNTS = {"steps", "active_kcal"}
PLAUSIBLE = {"steps": (0, 150000), "active_kcal": (0, 15000), "resting_hr": (20, 250), "hrv_ms": (1, 400),
             "vo2max": (5, 100), "weight_kg": (25, 300), "exercise_min": (0, 1440), "distance_km": (0, 300),
             "walking_hr": (30, 220), "resp_rate": (4, 60), "cardio_recovery": (1, 100), "body_fat": (2, 75),
             "flights": (0, 1000), "stand_min": (0, 1440), "mindful_min": (0, 1440)}

MONTHS = {"oca": 1, "sub": 2, "mar": 3, "nis": 4, "may": 5, "haz": 6, "tem": 7, "agu": 8, "eyl": 9, "eki": 10,
          "kas": 11, "ara": 12, "jan": 1, "feb": 2, "apr": 4, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10,
          "nov": 11, "dec": 12}
_TIME = r"(?:\D{1,12}?(\d{1,2})[:.](\d{2})(?:[:.](\d{2}))?\s*(am|pm|oo|os)?)?"
ISO_LIKE = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})" + _TIME)
NUMERIC_DATE = re.compile(r"(\d{1,2})[./-](\d{1,2})[./-](\d{4})" + _TIME)
DAY_MONTH = re.compile(r"(\d{1,2})\s+([a-z]{3,})\.?,?\s+(\d{4})" + _TIME)
MONTH_DAY = re.compile(r"([a-z]{3,})\.?\s+(\d{1,2}),?\s+(\d{4})" + _TIME)
NUMBER = re.compile(r"[-+]?\d[\d.,]*")


NIGHT_SPLIT = 18      # saat: bu saatten sonra biten uyku, ertesi sabahın gecesine yazılır


def night_of(end: datetime) -> str:
    """Uyku kaydının ait olduğu gece: uyanılan günün tarihi. 23:00-23:55 gibi gece yarısından önce biten parça da
    ertesi sabahın gecesine sayılır; yoksa bir gecenin uykusu iki güne bölünür (ilk saatler önceki güne yazılır)."""
    d = end.date()
    return (d + timedelta(days=1) if end.hour >= NIGHT_SPLIT else d).isoformat()


def parse_dt(text: str) -> datetime | None:
    """Telefonun yazabileceği tarih biçimlerini okur. Telefonun yerel saati korunur (gün sınırları onun günü);
    sadece UTC ile yazılmış saatler bilgisayarın yerel saatine çevrilir."""
    s = (text or "").strip()
    if not s:
        return None
    for candidate in (s, s.replace(" ", "T", 1)):
        try:
            d = datetime.fromisoformat(candidate)
        except ValueError:
            continue
        if d.tzinfo and not d.utcoffset():
            d = d.astimezone()
        return d.replace(tzinfo=None)
    f = fold(s)
    m = ISO_LIKE.search(f)
    if m:
        return _build(int(m[1]), int(m[2]), int(m[3]), m[4], m[5], m[6], m[7])
    m = NUMERIC_DATE.search(f)
    if m:
        a, b, year = int(m[1]), int(m[2]), int(m[3])
        day, month = (b, a) if b > 12 else (a, b)      # 10/30/2026 (ABD) da 30.10.2026 (Türkiye) da olur
        return _build(year, month, day, m[4], m[5], m[6], m[7])
    m = DAY_MONTH.search(f)
    if m and m[2][:3] in MONTHS:
        return _build(int(m[3]), MONTHS[m[2][:3]], int(m[1]), m[4], m[5], m[6], m[7])
    m = MONTH_DAY.search(f)
    if m and m[1][:3] in MONTHS:
        return _build(int(m[3]), MONTHS[m[1][:3]], int(m[2]), m[4], m[5], m[6], m[7])
    return None


def _build(year, month, day, hour, minute, second, ampm):
    h, mi, se = int(hour or 0), int(minute or 0), int(second or 0)
    if ampm in ("pm", "os") and h < 12:
        h += 12
    elif ampm in ("am", "oo") and h == 12:
        h = 0
    try:
        return datetime(year, month, day, h, mi, se)
    except ValueError:
        return None


def parse_number(text: str, field: str, unit: str = "") -> float | None:
    """'8.432' (Türkçe binlik), '45,5' (Türkçe ondalık), '1.234,5' ve '58 count/min' gibi yazımları okur.
    Tek ayraçlı sayıda (8.432) hangi okumanın doğru olduğuna ölçümün makul aralığına bakarak karar verir."""
    m = NUMBER.search(text or "")
    if not m:
        return None
    t = m.group().rstrip(".,")
    if "." in t and "," in t:                  # sondaki ayraç ondalık, diğeri binlik
        dec = "." if t.rfind(".") > t.rfind(",") else ","
        t = t.replace("," if dec == "." else ".", "").replace(dec, ".")
    elif "," in t or "." in t:
        sep = "," if "," in t else "."
        as_decimal = t.replace(",", ".") if t.count(sep) == 1 else None
        as_thousands = t.replace(sep, "") if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", t) else None
        meters = field == "distance_km" and fold(unit or "").strip() in METERS     # 6.250 m = 6250 metre
        options = [as_thousands, as_decimal] if field in COUNTS or meters else [as_decimal, as_thousands]
        lo, hi = (0, 300000) if meters else PLAUSIBLE.get(field, (float("-inf"), float("inf")))
        valid = [x for x in options if x is not None]
        t = next((x for x in valid if lo <= float(x) <= hi), valid[0] if valid else t)
    try:
        return float(t)
    except ValueError:
        return None


STAGE_WORDS = [("yatakta", ("yatak", "in bed", "inbed")), ("uyanik", ("uyanik", "awake")),
               ("derin", ("derin", "deep")), ("rem", ("rem",)), ("cekirdek", ("cekirdek", "core", "hafif", "light")),
               ("uyku", ("uyku", "asleep", "sleep"))]
STAGE_CODES = {0: "yatakta", 1: "uyku", 2: "uyanik", 3: "cekirdek", 4: "derin", 5: "rem"}     # HealthKit kodları


def sleep_stage(value: str) -> str | None:
    """Uyku örneğinin evresi: derin, rem, cekirdek, uyku (evresiz), uyanik ya da yatakta. Anlaşılmazsa None."""
    v = fold(value or "").strip()
    if re.fullmatch(r"[0-5]", v):
        return STAGE_CODES[int(v)]
    return next((stage for stage, words in STAGE_WORDS if any(w in v for w in words)), None)


def sleep_state(value: str) -> bool | None:
    """Uyku örneğinin değeri uyunan bir evre mi? (Yatakta ve Uyanık sayılmaz.)"""
    stage = sleep_stage(value)
    return None if stage is None else stage in ASLEEP_STAGES


METERS = {"m", "metre", "meter", "meters", "metres"}
MILES = {"mi", "mil", "mile", "miles"}


def convert(field: str, value: float, unit: str) -> float:
    """Telefonun birimini WellCrew'unkine çevirir: kJ -> kcal, metre ve mil -> km, libre -> kg, saat -> dakika."""
    u = fold(unit or "").strip()
    if field == "active_kcal" and "kj" in u:
        return value / 4.184
    if field == "distance_km" and u in METERS:
        return value / 1000
    if field == "distance_km" and u in MILES:
        return value * 1.609344
    if field == "weight_kg" and u in ("lb", "lbs", "pound", "pounds"):
        return value * 0.45359237
    if field in ("exercise_min", "stand_min") and u in ("sa", "saat", "h", "hr", "hour", "hours"):
        return value * 60
    if field in ("exercise_min", "stand_min") and u in ("s", "sn", "sec", "saniye"):
        return value / 60
    if field == "body_fat" and 0 < value <= 1:      # Sağlık yüzdeyi bazen oran olarak yazar: 0,215 = %21,5
        return value * 100
    return value


def _split(line: str) -> list[str]:
    for sep in (";", "\t", "|"):
        if sep in line:
            return [p.strip().strip('"') for p in line.split(sep)]
    return []


def parse_text(text: str) -> dict:
    """Dosya metnini okur: {metrics: {gün: {alan: değer}}, weight: (zaman, kg) | None, rows, skipped, unknown}.
    weight en yeni tartıdır (profile yazılır); her günün son tartısı da metrics içinde weight_kg olarak durur."""
    sums = defaultdict(float)          # (gün, alan, kaynak) -> toplam
    lists = defaultdict(list)          # (gün, alan, kaynak) -> değerler (ortalaması alınacak)
    sleep = defaultdict(lambda: defaultdict(float))     # (gece, kaynak) -> {evre: saat}
    weights = {}                       # gün -> (zaman, kg): o günün en son tartısı
    rows = skipped = 0
    unknown = set()                    # WellCrew'un kullanmadığı ya da tanımadığı türler (arayüzde gösterilir)
    for line in text.splitlines():
        parts = _split(line)
        if len(parts) < 4:
            continue                   # boş ya da yarım satır
        field = FIELDS.get(fold(parts[0]).strip())
        if not field:
            if parts[0].strip() and fold(parts[0]).strip() not in HEADERS:
                unknown.add(parts[0].strip())
            continue
        start, end = parse_dt(parts[1]), parse_dt(parts[2])
        source = parts[5] if len(parts) > 5 else ""
        if field == "sleep_hours":
            stage = sleep_stage(parts[3])
            hours = (end - start).total_seconds() / 3600 if start and end else None
            if stage is None or hours is None or not 0 < hours <= 16:     # saatsiz tarih 0 saat verir: sayma
                skipped += 1
                continue
            rows += 1
            sleep[(night_of(end), source)][stage] += hours
            continue
        unit = parts[4] if len(parts) > 4 else ""
        if field in DURATION:          # farkındalık oturumu: süresi başlangıç ve bitişten hesaplanır
            value = (end - start).total_seconds() / 60 if start and end else None
            if value is not None and not 0 < value <= 600:
                value = None
        else:
            value = parse_number(parts[3], field, unit)
        when = start or end
        if value is None or when is None:
            skipped += 1
            continue
        value = convert(field, value, unit) if field not in DURATION else value
        lo, hi = PLAUSIBLE[field]
        if not lo <= value <= hi:
            skipped += 1
            continue
        rows += 1
        if field == "weight_kg":
            day = when.date().isoformat()
            if day not in weights or when >= weights[day][0]:
                weights[day] = (when, value)
            continue
        key = (when.date().isoformat(), field, source)
        if field in AVERAGE:
            lists[key].append(value)
        else:
            sums[key] += value
    # Aynı ölçüm iPhone'dan ve saatten iki kez gelebilir: kaynak başına hesaplayıp en büyük kaynağı alırız.
    per_source = defaultdict(dict)     # (gün, alan) -> {kaynak: (değer, örnek sayısı)}
    for (day, field, source), total in sums.items():
        per_source[(day, field)][source] = (total, 0)
    for (day, field, source), values in lists.items():
        per_source[(day, field)][source] = (sum(values) / len(values), len(values))
    metrics, counts = defaultdict(dict), {}
    for (day, field), by_source in per_source.items():
        value, n = max(by_source.values())
        metrics[day][field] = round(value, 1)
        if field in AVERAGE:
            counts[f"{day}|{field}"] = n
    for day, (_when, kg) in weights.items():
        metrics[day]["weight_kg"] = round(kg, 1)
    # Uyku: kaynak başına uyunan süre (yatakta ve uyanık hariç); en uzun uykuyu kaydeden kaynağın evreleri alınır
    nights = defaultdict(list)
    for (night, _source), stages in sleep.items():
        nights[night].append((sum(h for st, h in stages.items() if st in ASLEEP_STAGES), stages))
    for night, options in nights.items():
        asleep, stages = max(options, key=lambda x: x[0])
        if asleep > 0:
            metrics[night]["sleep_hours"] = round(min(14.0, asleep), 2)
            metrics[night]["sleep_stages"] = {k: round(v, 2) for k, v in stages.items() if v > 0}
    return {"metrics": dict(metrics), "counts": counts, "weight": max(weights.values()) if weights else None,
            "rows": rows, "skipped": skipped, "unknown": sorted(unknown)}


def candidate_folders() -> list[Path]:
    icloud = Path.home() / "iCloudDrive"
    return [icloud / "Shortcuts" / "WellCrew", icloud / "Kestirmeler" / "WellCrew",
            icloud / "iCloud~is~workflow~my~workflows" / "WellCrew", icloud / "WellCrew",
            config.ROOT / "telefon"]


def find_folder() -> Path | None:
    """Kestirmenin dosya bıraktığı klasör: Ayarlar'da yazılan yol ya da iCloud Drive'daki WellCrew klasörü."""
    custom = db.get_setting("shortcuts_dir")
    if custom:
        p = config.clean_path(custom)
        return p if p.is_dir() else None
    for p in candidate_folders():
        if p.is_dir():
            return p
    icloud = Path.home() / "iCloudDrive"
    found = sorted(icloud.glob("*/WellCrew")) if icloud.is_dir() else []
    return found[0] if found else None


def is_phone_folder(p: Path) -> bool:
    """Kestirmenin dosya bıraktığı klasör gibi mi? Adı WellCrew ya da içinde saglik-....txt dosyaları var."""
    return p.is_dir() and (p.name.lower() == "wellcrew" or any(p.glob("saglik-*.txt")))


def kcal_plausible(kcal: float, steps: float | None, exercise_min: float | None) -> bool:
    """Aktif kalori adım ve egzersizle uyumlu mu? 717 adım ve 1 dakika egzersizle 3.219 kcal yakılmaz.
    Sınır cömert: 600 kcal + adım başına 0,12 + egzersiz dakikası başına 15 kcal (yüzme gibi adımsız sporlar da
    sığar). Adım ve egzersiz ikisi de yoksa karşılaştıracak bir şey yoktur, değer kabul edilir."""
    if steps is None and exercise_min is None:
        return True
    return kcal <= 600 + 0.12 * (steps or 0) + 15 * (exercise_min or 0)


def _merge(day: str, fields: dict, counts: dict, seen_counts: dict):
    """Bir günün ölçümlerini veritabanındakilerle birleştirir. Toplamlar (adım, kalori, uyku) küçülmez;
    ortalamalar (HRV, nabız, VO2max) sadece en az aynı sayıda örnekten hesaplandıysa değişir. Böylece günün
    sadece bir kısmını kapsayan bir dosya, o günün tam değerini bozmaz."""
    row = next(iter(db.metrics_between(day, day)), None)
    if row and row.get("source") == "demo":       # örnek veri gerçek ölçümle tamamen değişsin, kalıntısı kalmasın
        db.delete_metrics(day)
        row = None
    old = row or {}
    out = {}
    steps = max(x for x in (fields.get("steps"), old.get("steps"), -1) if x is not None)
    exercise = max(x for x in (fields.get("exercise_min"), old.get("exercise_min"), -1) if x is not None)
    steps, exercise = (None if steps < 0 else steps), (None if exercise < 0 else exercise)
    for k, v in fields.items():
        prev = old.get(k)
        if k == "sleep_stages":
            continue                              # evreler aşağıda, uyku süresiyle birlikte
        if k == "active_kcal":                    # yanlış toplanmış kalori koçu yanıltmasın
            prev_ok = prev is None or kcal_plausible(prev, steps, exercise)
            if not prev_ok:
                db.clear_metric(day, "active_kcal")
            if not kcal_plausible(v, steps, exercise):
                continue
            out[k] = max(prev, v) if prev_ok and prev is not None else v
            continue
        if k in KEEP_MAX and prev is not None:
            out[k] = max(prev, v)
        elif k in AVERAGE:
            key = f"{day}|{k}"
            if prev is not None and seen_counts.get(key, 0) > counts.get(key, 0):
                continue
            out[k] = v
            seen_counts[key] = counts.get(key, 0)
        else:
            out[k] = v
    if "sleep_stages" in fields and (old.get("sleep_hours") is None or fields["sleep_hours"] >= old["sleep_hours"]):
        out["sleep_stages"] = fields["sleep_stages"]
    db.upsert_metrics(day, source=SOURCE, **out)


def cut_off_day(name: str, metrics: dict) -> str | None:
    """Kestirme "son 3 gün"ü okuduğu için dosyadaki en eski gün yarıdan başlayabilir (örneğin saat 21:00'den
    sonrası). O gün dosyanın gününden 2 günden daha eskiyse o günün toplanan ölçümleri (adım, kalori, uyku...)
    atlanır; o günü önceki günlerin dosyaları tam olarak getirmişti. Dosyanın günü adından (saglik-2026-10-30.txt), yoksa içindeki en yeni günden alınır."""
    if not metrics:
        return None
    m = re.search(r"\d{4}-\d{2}-\d{2}", name)
    try:
        newest = date.fromisoformat(m.group(0)) if m else date.fromisoformat(max(metrics))
    except ValueError:
        newest = date.fromisoformat(max(metrics))
    oldest = min(metrics)
    return oldest if oldest < (newest - timedelta(days=2)).isoformat() else None


def import_text(text: str, name: str, seen_counts: dict) -> dict:
    """Kestirmenin yazdığı bir metni (dosya ya da web adresine gönderilen metin) veritabanına ekler.
    name, dosyanın adıdır (saglik-2026-10-30.txt); yarım kalan en eski günü bulmak için kullanılır."""
    data = parse_text(text)
    partial = cut_off_day(name, data["metrics"])
    days = set()
    for day, fields in data["metrics"].items():
        if day == partial:     # yarım gün: toplanan ölçümler eksik kalır; sadece anlık ölçümler (HRV, kilo) alınır
            fields = {k: v for k, v in fields.items() if k not in KEEP_MAX and k != "sleep_stages"}
            if not fields:
                continue
        _merge(day, fields, data["counts"], seen_counts)
        days.add(day)
    if data["weight"]:
        when, kg = data["weight"]
        last = db.get_setting("shortcuts_weight_at")
        if last is None or when.isoformat() > last:
            db.save_profile({"weight_kg": round(kg, 1)})
            db.set_setting("shortcuts_weight_at", when.isoformat())
    return {"days": days, "rows": data["rows"], "skipped": data["skipped"], "unknown": set(data["unknown"])}


def _keep_recent(seen_counts: dict) -> dict:
    oldest = (date.today() - timedelta(days=90)).isoformat()
    return {k: v for k, v in seen_counts.items() if k[:10] >= oldest}


def import_new(force: bool = False) -> dict:
    """Klasördeki yeni ya da değişmiş dosyaları içe aktarır. force=True ise hepsini yeniden okur."""
    if db.get_setting("demo_today"):
        return {"status": "demo", "files": 0, "days": [], "rows": 0, "skipped": 0, "unknown": [], "errors": []}
    folder = find_folder()
    if folder is None:
        return {"status": "no_folder", "files": 0, "days": [], "rows": 0, "skipped": 0, "unknown": [], "errors": []}
    seen = db.get_setting("shortcuts_files") or {}
    seen_counts = db.get_setting("shortcuts_counts") or {}
    files = sorted((p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in (".txt", ".csv")),
                   key=lambda p: p.stat().st_mtime)
    days, unknown, errors = set(), set(), []
    n_files = rows = skipped = 0
    for p in files:
        stat = p.stat()
        signature = f"{stat.st_size}:{int(stat.st_mtime)}"
        if not force and seen.get(p.name) == signature:
            continue
        try:
            text = p.read_text(encoding="utf-8-sig", errors="replace")
        except OSError as e:       # iCloud dosyayı henüz indirmediyse bir sonraki denemede okunur
            errors.append(f"{p.name}: {e}")
            continue
        r = import_text(text, p.name, seen_counts)
        days |= r["days"]
        seen[p.name] = signature
        n_files += 1
        rows += r["rows"]
        skipped += r["skipped"]
        unknown |= r["unknown"]
    if n_files:
        db.set_setting("shortcuts_counts", _keep_recent(seen_counts))
        db.set_setting("shortcuts_files", seen)
        db.set_setting("shortcuts_last", {"ts": db.now(), "file_ts": _file_time(files[-1]), "files": n_files,
                                          "days": sorted(days), "rows": rows, "skipped": skipped})
    elif files:
        last = db.get_setting("shortcuts_last")
        if last and "file_ts" not in last:      # file_ts eklenmeden önceki bir aktarım: telefonun saatini sonradan yaz
            db.set_setting("shortcuts_last", {**last, "file_ts": _file_time(files[-1])})
    return {"status": "ok", "folder": str(folder), "files": n_files, "days": sorted(days), "rows": rows,
            "skipped": skipped, "unknown": sorted(unknown), "errors": errors}


MAX_TEXT = 6_000_000       # karakter: son 3 gün birkaç yüz KB, siteden istenen son 90 gün (gecmis) 1-2 MB


RAW_KEEP = 4               # telefondan gelen son kaç metin saklanır (hata ayıklamak için, kullanıcının klasöründe)


def keep_raw(text: str, now: datetime):
    """Telefonun gönderdiği ham metni kullanıcının kendi veri klasöründe saklar (son RAW_KEEP tanesi). Bir değer
    yanlış göründüğünde telefonun tam olarak ne gönderdiğine bakabilmek için. GitHub'a gitmez (data/)."""
    try:
        folder = config.db_path().parent / "telefon-gelen"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"saglik-{now.strftime('%Y-%m-%d-%H%M%S')}.txt").write_text(text, encoding="utf-8")
        for old in sorted(folder.glob("saglik-*.txt"))[:-RAW_KEEP]:
            old.unlink()
    except OSError:
        pass                   # saklanamazsa veri yine içe aktarılır


def receive(text: str) -> dict:
    """Telefonun kişiye özel web adresine gönderdiği metni içe aktarır (giriş açık web sürümü).
    Klasör yok: kestirme metni doğrudan sunucuya yollar (her sabah ve akşam, son 3 gün)."""
    if db.get_setting("demo_today"):
        return {"status": "demo", "days": [], "rows": 0, "skipped": 0, "unknown": []}
    if len(text) > MAX_TEXT:
        raise ValueError("Gönderilen veri çok büyük.")
    now = datetime.now().replace(microsecond=0)
    keep_raw(text, now)
    seen_counts = db.get_setting("shortcuts_counts") or {}
    r = import_text(text.lstrip("\ufeff"), f"saglik-{now.date().isoformat()}.txt", seen_counts)
    if r["rows"]:
        db.set_setting("shortcuts_counts", _keep_recent(seen_counts))
        db.set_setting("shortcuts_last", {"ts": db.now(), "file_ts": now.isoformat(), "files": 1, "via": "web",
                                          "days": sorted(r["days"]), "rows": r["rows"], "skipped": r["skipped"]})
    return {"status": "ok" if r["rows"] else "empty", "days": sorted(r["days"]), "rows": r["rows"],
            "skipped": r["skipped"], "unknown": sorted(r["unknown"])}


def _file_time(p: Path) -> str:
    return datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="seconds")


def last_phone_time() -> str | None:
    """Telefonun klasöre en son dosya yazdığı an (dosyanın değişme saati). ts ise WellCrew'un dosyayı okuduğu
    an; ikisi farklı olabilir (örneğin WellCrew kapalıyken gelen dosya ertesi gün açılınca okunur)."""
    last = db.get_setting("shortcuts_last") or {}
    return last.get("file_ts") or last.get("ts")


def waiting_for_phone(day: str) -> bool:
    """Telefon eşitlemesi son günlerde kullanıldıysa ve o günün uykusu ya da HRV'si henüz gelmediyse True.
    Zamanlayıcı bu durumda sabah kontrolünü bir süre erteler."""
    last = db.get_setting("shortcuts_last")
    if not last:
        return False
    try:
        last_day = datetime.fromisoformat(last["ts"]).date()
    except (KeyError, TypeError, ValueError):
        return False
    if (date.fromisoformat(day) - last_day).days > 3:
        return False
    row = next(iter(db.metrics_between(day, day)), None)
    return not row or (row.get("sleep_hours") is None and row.get("hrv_ms") is None)
