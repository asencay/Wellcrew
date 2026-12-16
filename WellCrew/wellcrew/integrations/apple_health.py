"""Apple Health dışa aktarımını (export.zip ya da export.xml) içe aktarır.

iPhone'da: Sağlık uygulaması > sağ üstte profil resmi > "Tüm sağlık verilerini dışa aktar".
Oluşan zip dosyası (Türkçe telefonda adı "dışa aktarılan.zip") web sürümünde Ayarlar > Hesap > Apple Sağlık'tan
yüklenir (web/gecmis.py), eski masaüstü sürümünde Veriler sekmesinden.

Okunanlar (günlük): HRV (SDNN, ms), dinlenik nabız, uyku süresi ve evreleri, adım, aktif kalori, egzersiz
dakikası, yürüme + koşu mesafesi, VO2max, kilo, yürüme nabzı, solunum hızı, kardiyo toparlanma, vücut yağı, kat,
ayakta kalma, farkındalık dakikaları ve Apple Watch antrenmanları. Dosya çok büyük olabileceği için satır satır okunur (iterparse) ve
sadece son `days` gün alınır. Hiçbir veri bilgisayarın dışına gönderilmez.
"""
import zipfile
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from xml.etree.ElementTree import ParseError, iterparse

from .. import config, db
from ..metrics import ASLEEP_STAGES
from .shortcuts_sync import convert, night_of

QUANTITY = {
    "HKQuantityTypeIdentifierHeartRateVariabilitySDNN": "hrv_ms",
    "HKQuantityTypeIdentifierRestingHeartRate": "resting_hr",
    "HKQuantityTypeIdentifierStepCount": "steps",
    "HKQuantityTypeIdentifierActiveEnergyBurned": "active_kcal",
    "HKQuantityTypeIdentifierVO2Max": "vo2max",
    "HKQuantityTypeIdentifierAppleExerciseTime": "exercise_min",
    "HKQuantityTypeIdentifierDistanceWalkingRunning": "distance_km",
    "HKQuantityTypeIdentifierBodyMass": "weight_kg",
    "HKQuantityTypeIdentifierWalkingHeartRateAverage": "walking_hr",
    "HKQuantityTypeIdentifierRespiratoryRate": "resp_rate",
    "HKQuantityTypeIdentifierHeartRateRecoveryOneMinute": "cardio_recovery",
    "HKQuantityTypeIdentifierBodyFatPercentage": "body_fat",
    "HKQuantityTypeIdentifierFlightsClimbed": "flights",
    "HKQuantityTypeIdentifierAppleStandTime": "stand_min",
}
# günlük ortalama; diğerleri günlük toplam
AVERAGE = {"hrv_ms", "resting_hr", "vo2max", "weight_kg", "walking_hr", "resp_rate", "cardio_recovery", "body_fat"}
SLEEP = "HKCategoryTypeIdentifierSleepAnalysis"
MINDFUL = "HKCategoryTypeIdentifierMindfulSession"
STAGES = {"HKCategoryValueSleepAnalysisInBed": "yatakta", "HKCategoryValueSleepAnalysisAwake": "uyanik",
          "HKCategoryValueSleepAnalysisAsleep": "uyku", "HKCategoryValueSleepAnalysisAsleepUnspecified": "uyku",
          "HKCategoryValueSleepAnalysisAsleepCore": "cekirdek", "HKCategoryValueSleepAnalysisAsleepDeep": "derin",
          "HKCategoryValueSleepAnalysisAsleepREM": "rem"}
WORKOUTS = {
    "HKWorkoutActivityTypeRunning": "koşu", "HKWorkoutActivityTypeWalking": "yürüyüş",
    "HKWorkoutActivityTypeCycling": "bisiklet", "HKWorkoutActivityTypeSwimming": "yüzme",
    "HKWorkoutActivityTypeElliptical": "eliptik", "HKWorkoutActivityTypeJumpRope": "ip atlama",
    "HKWorkoutActivityTypeHiking": "yürüyüş",
    "HKWorkoutActivityTypeTraditionalStrengthTraining": "ağırlık antrenmanı",
    "HKWorkoutActivityTypeFunctionalStrengthTraining": "ağırlık antrenmanı",
    "HKWorkoutActivityTypeHighIntensityIntervalTraining": "HIIT",
}


class ExportError(Exception):
    """Dosya okunamadı. Mesaj kullanıcıya olduğu gibi gösterilir."""


MAX_XML = 4 * 1024 ** 3          # zip'in içindeki dosya en çok bu kadar olabilir (bayt); daha büyüğü okunmaz


def export_entry(z: zipfile.ZipFile) -> zipfile.ZipInfo:
    """Zip'in içindeki asıl Sağlık dosyası. Adı telefonun diline göre değişir: İngilizce export.xml, Türkçe
    "dışa aktarılan.xml". export_cda.xml (klinik belgeler), antrenman rotaları ve EKG dosyaları okunmaz."""
    xmls = [i for i in z.infolist() if not i.is_dir() and i.filename.lower().endswith(".xml")
            and not i.filename.lower().endswith("_cda.xml") and i.filename.count("/") <= 1]
    if not xmls:
        raise ExportError("Bu zip'in içinde Apple Sağlık dosyası yok. iPhone'da Sağlık > profil resmi > "
                          "Tüm sağlık verilerini dışa aktar ile oluşan dosyayı seç.")
    named = [i for i in xmls if i.filename.rsplit("/", 1)[-1].lower() == "export.xml"]
    entry = named[0] if named else max(xmls, key=lambda i: i.file_size)
    if entry.file_size > MAX_XML:
        raise ExportError("Bu dosya çok büyük (zip'in içi 4 GB'tan fazla).")
    return entry


def _open(path):
    path = str(path)
    if path.lower().endswith(".zip"):
        z = zipfile.ZipFile(path)
        return z.open(export_entry(z))
    return open(path, "rb")


def _dt(s: str) -> datetime:
    return datetime.strptime(s[:19], "%Y-%m-%d %H:%M:%S")


def parse(path, days=120, progress=None) -> dict:
    """export dosyasını okur; {metrics: {gün: {alan: değer}}, workouts: [...]} döndürür."""
    since = (date.today() - timedelta(days=days)).isoformat()
    # (gün, alan, kaynak) -> değerler. Aynı ölçüm iPhone ve saatten iki kez gelebilir; kaynak başına toplayıp
    # en büyük kaynağı alırız (çift saymayı önler).
    values = defaultdict(list)
    sleep = defaultdict(lambda: defaultdict(float))      # (gece, kaynak) -> {evre: saat}
    workouts = []
    count = 0
    with _open(path) as f:
        root, depth = None, 0
        for event, el in iterparse(f, events=("start", "end")):
            if event == "start":
                root = el if root is None else root
                depth += 1
                continue
            depth -= 1
            tag = el.tag
            if tag == "Record":
                t = el.get("type")
                if t == SLEEP:      # uyku uyanılan sabahın gecesine yazılır (gece yarısından önceki kısmı da)
                    try:
                        day = night_of(_dt(el.get("endDate") or ""))
                    except ValueError:
                        day = ""
                else:
                    day = (el.get("startDate") or "")[:10]
                if day >= since:
                    if t in QUANTITY:
                        try:
                            v = convert(QUANTITY[t], float(el.get("value")), el.get("unit") or "")
                            values[(day, QUANTITY[t], el.get("sourceName"))].append(v)
                        except (TypeError, ValueError):
                            pass
                    elif t == SLEEP and el.get("value") in STAGES:
                        hours = (_dt(el.get("endDate")) - _dt(el.get("startDate"))).total_seconds() / 3600
                        sleep[(day, el.get("sourceName"))][STAGES[el.get("value")]] += hours
                    elif t == MINDFUL:
                        minutes = (_dt(el.get("endDate")) - _dt(el.get("startDate"))).total_seconds() / 60
                        if 0 < minutes <= 600:
                            values[(day, "mindful_min", el.get("sourceName"))].append(minutes)
                count += 1
                if progress and count % 200000 == 0:
                    progress(count)
                el.clear()
            elif tag == "Workout":
                day = (el.get("startDate") or "")[:10]
                kind = WORKOUTS.get(el.get("workoutActivityType"))
                if day >= since and kind:
                    minutes = float(el.get("duration") or 0)
                    if el.get("durationUnit") == "s":
                        minutes /= 60
                    dist = el.get("totalDistance")
                    unit = el.get("totalDistanceUnit")
                    if dist is None:      # yeni iOS sürümleri mesafeyi alt öğede verir
                        for st in el.iter("WorkoutStatistics"):
                            if "Distance" in (st.get("type") or "") and st.get("sum"):
                                dist, unit = st.get("sum"), st.get("unit")
                    km = float(dist) * (1.609 if unit == "mi" else 0.001 if unit == "m" else 1) if dist else None
                    workouts.append({"date": day, "name": kind, "duration_min": round(minutes, 1),
                                     "distance_km": round(km, 2) if km else None})
                el.clear()
            elif tag in ("Correlation", "ActivitySummary", "ClinicalRecord"):
                el.clear()
            if depth == 1:
                root.clear()        # biten kayıtlar bellekte birikmesin (dosya yüzlerce MB, milyonlarca kayıt)
    metrics = defaultdict(dict)
    per_source = defaultdict(dict)
    for (day, field, source), vals in values.items():
        v = sum(vals) / len(vals) if field in AVERAGE else sum(vals)
        per_source[(day, field)][source] = v
    for (day, field), by_source in per_source.items():
        metrics[day][field] = round(max(by_source.values()), 1)
    by_day = defaultdict(list)
    for (day, _source), stages in sleep.items():
        by_day[day].append((sum(h for st, h in stages.items() if st in ASLEEP_STAGES), stages))
    for day, options in by_day.items():
        asleep, stages = max(options, key=lambda x: x[0])     # en uzun uykuyu kaydeden kaynak
        if asleep > 0:
            metrics[day]["sleep_hours"] = round(min(14.0, asleep), 2)
            metrics[day]["sleep_stages"] = {k: round(v, 2) for k, v in stages.items() if v > 0}
    return {"metrics": dict(metrics), "workouts": workouts, "records": count}


def find_export(path) -> Path:
    """Yazılan yoldan export dosyasını bulur: dosya verildiyse kendisini, klasör verildiyse içindeki export.zip
    ya da export.xml dosyasını."""
    p = config.clean_path(path)
    if p.is_dir():
        found = [p / name for name in ("export.zip", "export.xml") if (p / name).is_file()]
        if not found:
            raise ExportError(f"Bu bir klasör ve içinde export.zip ya da export.xml yok: {p}")
        return found[0]
    if not p.is_file():
        raise ExportError(f"Dosya bulunamadı: {p}")
    return p


def import_file(path, days=120, progress=None) -> dict:
    src = find_export(path)
    try:
        data = parse(src, days, progress)
    except (zipfile.BadZipFile, ParseError) as e:
        raise ExportError(f"{src.name} bir Apple Health dışa aktarımı gibi okunamadı "
                          "(dosya bozuk ya da içinde export.xml yok).") from e
    except OSError as e:
        raise ExportError(f"{src.name} açılamadı: {e}") from e
    for day, fields in data["metrics"].items():
        old = next(iter(db.metrics_between(day, day)), None)
        if old and old.get("source") == "demo":       # örnek verinin kalıntısı gerçek ölçümle karışmasın
            db.delete_metrics(day)
        db.upsert_metrics(day, source="apple_health", **fields)
    if data["workouts"]:
        first = min(w["date"] for w in data["workouts"])
        with db.connect() as c:          # aynı dosya iki kez içe aktarılırsa antrenmanlar çift olmasın
            c.execute("DELETE FROM workouts WHERE source='apple_health' AND date >= ?", (first,))
        for w in data["workouts"]:
            db.add_workout(w["date"], w["name"], duration_min=w["duration_min"], distance_km=w["distance_km"],
                           source="apple_health")
    days_with = sorted(data["metrics"])
    return {"days": len(days_with), "first": days_with[0] if days_with else None,
            "last": days_with[-1] if days_with else None, "workouts": len(data["workouts"]),
            "records": data["records"]}
