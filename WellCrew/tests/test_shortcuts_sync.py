"""iPhone kestirmesinden gelen dosyaların içe aktarımı ve sabah kontrolünün telefon verisini beklemesi."""
import os
from datetime import datetime

import pytest

from wellcrew import db, scheduler
from wellcrew.integrations import shortcuts_sync as ss

SAMPLE = """kod;başlangıç;bitiş;değer;birim;kaynak
adim;2026-10-29T00:00:00+03:00;2026-10-30T00:00:00+03:00;8.432;count;
kalori;2026-10-29T00:00:00+03:00;2026-10-30T00:00:00+03:00;523,4;kcal;
nabiz;29 Eki 2026 08:00;29 Eki 2026 08:00;58;count/min;Ahmet's Apple Watch
hrv;29.10.2026 02:10;29.10.2026 02:11;40,5;ms;Ahmet's Apple Watch
hrv;29.10.2026 05:10;29.10.2026 05:11;50,5;ms;Ahmet's Apple Watch
uyku;2026-10-28T23:30:00+03:00;2026-10-29T02:30:00+03:00;Çekirdek;;Ahmet's Apple Watch
uyku;2026-10-29T02:30:00+03:00;2026-10-29T03:00:00+03:00;Uyanık;;Ahmet's Apple Watch
uyku;2026-10-29T03:00:00+03:00;2026-10-29T07:00:00+03:00;Derin;;Ahmet's Apple Watch
uyku;2026-10-28T23:00:00+03:00;2026-10-29T07:15:00+03:00;Yatakta;;Ahmet's iPhone
vo2;Oct 29, 2026 at 6:15 PM;Oct 29, 2026 at 6:15 PM;41.2;mL/(kg·min);
kilo;2026-10-29T08:00:00+03:00;2026-10-29T08:00:00+03:00;76,4;kg;
bilinmeyen;2026-10-29;2026-10-29;1;;
"""


@pytest.mark.parametrize("text, field, expected", [
    ("8.432", "steps", 8432), ("12,345", "steps", 12345), ("45,5", "hrv_ms", 45.5), ("1.234,5", "active_kcal", 1234.5),
    ("523,456", "active_kcal", 523.456), ("58 count/min", "resting_hr", 58), ("76.4", "weight_kg", 76.4),
])
def test_numbers_in_turkish_and_english_formats(text, field, expected):
    assert ss.parse_number(text, field) == pytest.approx(expected)


@pytest.mark.parametrize("text, expected", [
    ("2026-10-30T07:12:00+03:00", datetime(2026, 10, 30, 7, 12)),      # telefonun yerel saati korunur
    ("2026-10-30 07:12:00 +0300", datetime(2026, 10, 30, 7, 12)),
    ("30 Eki 2026 07:12", datetime(2026, 10, 30, 7, 12)),
    ("30 Ekim 2026 saat 23:05", datetime(2026, 10, 30, 23, 5)),
    ("30.10.2026 23:05", datetime(2026, 10, 30, 23, 5)),
    ("10/30/2026 7:12 PM", datetime(2026, 10, 30, 19, 12)),
    ("Oct 30, 2026 at 7:12 AM", datetime(2026, 10, 30, 7, 12)),
])
def test_dates_in_phone_formats(text, expected):
    assert ss.parse_dt(text) == expected
    assert ss.parse_dt("dün akşam") is None


def test_file_is_turned_into_daily_metrics():
    data = ss.parse_text(SAMPLE)
    day = data["metrics"]["2026-10-29"]
    assert day["steps"] == 8432 and day["active_kcal"] == 523.4
    assert day["resting_hr"] == 58 and day["hrv_ms"] == 45.5 and day["vo2max"] == 41.2
    assert day["sleep_hours"] == 7.0          # çekirdek 3 saat + derin 4 saat; yatakta ve uyanık sayılmaz
    assert data["weight"] == (datetime(2026, 10, 29, 8, 0), 76.4)
    assert data["skipped"] == 0 and data["unknown"] == ["bilinmeyen"]     # başlık satırı tür sayılmaz


def _write(folder, name, text, age_s=0):
    p = folder / name
    p.write_text(text, encoding="utf-8")
    t = datetime.now().timestamp() - age_s
    os.utime(p, (t, t))
    return p


def test_folder_import_merges_without_losing_data(tmp_path):
    folder = tmp_path / "WellCrew"
    folder.mkdir()
    db.set_setting("shortcuts_dir", str(folder))
    db.upsert_metrics("2026-10-28", source="demo", steps=99999)              # eski örnek veri
    _write(folder, "saglik-2026-10-29.txt", SAMPLE + "adim;2026-10-28;2026-10-28;4000;count;\n", age_s=100)

    first = ss.import_new()
    assert first["files"] == 1 and first["days"] == ["2026-10-28", "2026-10-29"]
    assert db.metrics_between("2026-10-28", "2026-10-28")[0]["steps"] == 4000   # örnek veri gerçeğiyle değişti
    assert db.get_profile()["weight_kg"] == 76.4
    assert ss.import_new()["files"] == 0                                      # değişmeyen dosya tekrar okunmaz

    # Günün sadece bir kısmını kapsayan daha yeni bir dosya, tam günün değerini küçültmemeli
    _write(folder, "saglik-2026-10-30.txt", "adim;2026-10-29T20:00;2026-10-29T23:00;3000;count;\n"
                                            "hrv;2026-10-29T21:00;2026-10-29T21:01;70;ms;Saat\n")
    assert ss.import_new()["files"] == 1
    day = db.metrics_between("2026-10-29", "2026-10-29")[0]
    assert day["steps"] == 8432 and day["hrv_ms"] == 45.5 and day["source"] == "iphone"


def test_last_phone_time_is_the_files_time_not_the_import_time(tmp_path):
    folder = tmp_path / "WellCrew"
    folder.mkdir()
    db.set_setting("shortcuts_dir", str(folder))
    p = _write(folder, "saglik-2026-10-30.txt", SAMPLE, age_s=3 * 3600)           # telefon dosyayı 3 saat önce yazdı
    file_time = datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="seconds")
    ss.import_new()
    assert ss.last_phone_time() == file_time
    # Eski sürümün kaydında telefonun saati yoktu; dosya değişmese de bir sonraki kontrolde eklenir
    db.set_setting("shortcuts_last", {"ts": "2026-10-31T01:44:32", "files": 1, "days": ["2026-10-30"]})
    assert ss.import_new()["files"] == 0
    assert ss.last_phone_time() == file_time


def test_partial_oldest_day_and_sleep_without_times_are_ignored(tmp_path):
    folder = tmp_path / "WellCrew"
    folder.mkdir()
    db.set_setting("shortcuts_dir", str(folder))
    # 31 Ekim 21:00'de "son 3 gün": 28 Ekim sadece 21:00'den sonrasını içerir, atlanmalı
    _write(folder, "saglik-2026-10-31.txt", "adim;2026-10-28;2026-10-28;500;count;\n"
                                            "adim;2026-10-29;2026-10-29;9000;count;\n"
                                            "uyku;30.10.2026;30.10.2026;Çekirdek;;Saat\n")
    result = ss.import_new()
    assert result["days"] == ["2026-10-29"] and result["skipped"] == 1
    assert db.metrics_between("2026-10-28", "2026-10-28") == []
    assert db.metrics_between("2026-10-30", "2026-10-30") == []          # 0 saatlik uyku kaydı yazılmaz
    assert ss.cut_off_day("saglik.txt", {"2026-10-29": {}, "2026-10-30": {}}) is None     # kısa dosya: hepsi alınır


def test_import_is_paused_in_demo_mode_and_reports_missing_folder(tmp_path):
    db.set_setting("shortcuts_dir", str(tmp_path / "yok"))
    assert ss.import_new()["status"] == "no_folder"
    db.set_setting("demo_today", "2026-10-27")
    assert ss.import_new()["status"] == "demo"


def test_morning_check_waits_for_todays_phone_data():
    morning_at = lambda h: "morning" in scheduler.due(datetime(2026, 10, 30, h, 0))   # noqa: E731
    assert morning_at(7)                                   # telefon eşitlemesi yoksa eskisi gibi 07:00
    db.set_setting("shortcuts_last", {"ts": "2026-10-30T06:50:00", "files": 1, "days": ["2026-10-29"]})
    assert not morning_at(8)                               # bugünün uykusu henüz gelmedi: bekle
    assert morning_at(10)                                  # en geç 10:00'da çalışır
    db.upsert_metrics("2026-10-30", source="iphone", sleep_hours=7.2)
    assert morning_at(8)


NEW_TYPES = """egzersiz;2026-10-29T00:00:00+03:00;2026-10-30T00:00:00+03:00;42;min;
Yürüme + Koşu Mesafesi;2026-10-29T00:00:00+03:00;2026-10-30T00:00:00+03:00;6.250;m;
kilo;2026-10-29T08:00:00+03:00;2026-10-29T08:00:00+03:00;80,5;kg;
kilo;2026-10-29T21:00:00+03:00;2026-10-29T21:00:00+03:00;81,1;kg;
kilo;2026-10-30T08:00:00+03:00;2026-10-30T08:00:00+03:00;80,2;kg;
uyku;2026-10-29T23:30:00+03:00;2026-10-30T01:00:00+03:00;Çekirdek;;Saat
uyku;2026-10-30T01:00:00+03:00;2026-10-30T02:00:00+03:00;Derin;;Saat
uyku;2026-10-30T02:00:00+03:00;2026-10-30T03:30:00+03:00;REM;;Saat
uyku;2026-10-30T03:30:00+03:00;2026-10-30T03:45:00+03:00;Uyanık;;Saat
"""


def test_exercise_distance_daily_weight_and_sleep_stages():
    data = ss.parse_text(NEW_TYPES)
    day29, day30 = data["metrics"]["2026-10-29"], data["metrics"]["2026-10-30"]
    assert day29["exercise_min"] == 42 and day29["distance_km"] == 6.2      # 6.250 m (Türkçe binlik) = 6,25 km
    assert day29["weight_kg"] == 81.1 and day30["weight_kg"] == 80.2       # günün son tartısı
    assert data["weight"][1] == 80.2                                       # profile en yeni tartı yazılır
    assert day30["sleep_hours"] == 4.0                                     # uyanık sayılmaz
    assert day30["sleep_stages"] == {"cekirdek": 1.5, "derin": 1.0, "rem": 1.5, "uyanik": 0.25}
    assert data["unknown"] == []
    assert ss.sleep_stage("HKCategoryValueSleepAnalysisAsleepCore") == "cekirdek"
    assert ss.sleep_stage("3") == "cekirdek" and ss.sleep_stage("Yatakta") == "yatakta"


def test_sleep_stages_follow_the_longest_sleep(tmp_path):
    folder = tmp_path / "WellCrew"
    folder.mkdir()
    db.set_setting("shortcuts_dir", str(folder))
    _write(folder, "saglik-2026-10-30.txt", NEW_TYPES, age_s=100)
    ss.import_new()
    # Gecenin sadece bir kısmını içeren yeni dosya: uyku süresi ve evreleri küçülmemeli
    _write(folder, "saglik-2026-10-31.txt", "uyku;2026-10-30T02:00:00+03:00;2026-10-30T03:30:00+03:00;REM;;Saat\n")
    ss.import_new()
    row = db.metrics_between("2026-10-30", "2026-10-30")[0]
    assert row["sleep_hours"] == 4.0 and row["sleep_stages"]["derin"] == 1.0


EXTRA_TYPES = """kod;başlangıç;bitiş;değer;birim;kaynak
yurume_nabiz;2026-10-29T12:00:00+03:00;2026-10-29T12:00:00+03:00;96;count/min;Watch
Walking Heart Rate Average;2026-10-29T18:00:00+03:00;2026-10-29T18:00:00+03:00;100;count/min;Watch
solunum;2026-10-29T01:00:00+03:00;2026-10-29T01:00:00+03:00;14,5;count/min;Watch
solunum;2026-10-29T03:00:00+03:00;2026-10-29T03:00:00+03:00;15,5;count/min;Watch
kardiyo_toparlanma;2026-10-29T19:00:00+03:00;2026-10-29T19:01:00+03:00;27;count/min;Watch
Vücut Yağ Yüzdesi;2026-10-29T08:00:00+03:00;2026-10-29T08:00:00+03:00;0,215;%;Tartı
kat;2026-10-29T00:00:00+03:00;2026-10-30T00:00:00+03:00;12;count;iPhone
ayakta;2026-10-29T00:00:00+03:00;2026-10-30T00:00:00+03:00;1,5;sa;Watch
farkindalik;2026-10-29T21:00:00+03:00;2026-10-29T21:05:00+03:00;0;;Watch
Mindful Minutes;2026-10-29T22:00:00+03:00;2026-10-29T22:10:00+03:00;;;Watch
farkindalik;2026-10-29T23:00:00+03:00;2026-10-29T23:00:00+03:00;;;Watch
"""


def test_extra_health_types():
    """Koçun kullanmadığı ama ana ekranda gösterilen ek türler: ortalama, toplam, yüzde ve oturum süresi."""
    data = ss.parse_text(EXTRA_TYPES)
    day = data["metrics"]["2026-10-29"]
    assert day["walking_hr"] == 98 and day["resp_rate"] == 15.0 and day["cardio_recovery"] == 27
    assert day["body_fat"] == 21.5                       # oran (0,215) yüzdeye çevrilir
    assert day["flights"] == 12 and day["stand_min"] == 90
    assert day["mindful_min"] == 15                      # 5 + 10 dakikalık oturum; süresi 0 olan sayılmaz
    assert data["unknown"] == [] and data["skipped"] == 1
    # web adresine gelen metin aynı yolla veritabanına yazılır; toplamlar gün içinde küçülmez
    seen = {}
    ss.import_text(EXTRA_TYPES, "saglik-2026-10-30.txt", seen)
    ss.import_text("farkindalik;2026-10-29T21:00:00+03:00;2026-10-29T21:05:00+03:00;;;Watch\n",
                   "saglik-2026-10-30.txt", seen)
    row = db.metrics_between("2026-10-29", "2026-10-29")[0]
    assert row["mindful_min"] == 15 and row["flights"] == 12 and row["body_fat"] == 21.5


def test_web_shortcut_text_asks_for_every_type():
    from wellcrew.metrics import CORE, METRICS, shortcut_description
    web, icloud = shortcut_description(web=True), shortcut_description()
    assert all(f"kod: {m.code}" in web for m in METRICS)
    assert all(f"kod: {m.code}" in icloud for m in CORE) and "kod: farkindalik" not in icloud
    assert "Çıkılan Kat (Flights Climbed), günlere göre gruplanmış" in web


def test_sleep_started_before_midnight_counts_for_the_next_morning():
    text = ("uyku;2026-10-28T23:00:00+03:00;2026-10-28T23:45:00+03:00;Çekirdek;;Saat\n"
            "uyku;2026-10-28T23:45:00+03:00;2026-10-29T06:00:00+03:00;Derin;;Saat\n")
    m = ss.parse_text(text)["metrics"]
    assert m["2026-10-29"]["sleep_hours"] == 7.0
    assert "sleep_hours" not in m.get("2026-10-28", {})


def test_web_shortcut_sends_90_days_on_request():
    """Siteden "Son 3 ayı gönder": girdi gecmis ise son 90 gün, otomasyonda (girdi yok) son 3 gün."""
    from wellcrew.metrics import shortcut_description
    web, icloud = shortcut_description(web=True), shortcut_description()
    assert '"gecmis" ise 90, değilse 3' in web and "son Gün sayısı gün içinde" in web
    assert "gecmis" not in icloud


def test_ninety_days_from_the_phone_are_imported():
    """90 günlük metin (birkaç bin satır) sınırın altında kalır ve her gün içe aktarılır; en eski yarım gün atılır."""
    from datetime import date, timedelta
    end = date.today()
    lines = []
    for i in range(90):
        d = end - timedelta(days=i)
        lines.append(f"adim;{d}T00:00:00+03:00;{d}T23:59:00+03:00;{7000 + i};adım;iPhone")
        for h in range(30):                       # gece uyku evreleri
            lines.append(f"uyku;{d}T0{h % 6}:{h:02d}:00+03:00;{d}T0{h % 6}:{h:02d}:30+03:00;Çekirdek;;Saat")
        lines.append(f"hrv;{d}T07:00:00+03:00;{d}T07:01:00+03:00;55;ms;Saat")
    text = "\n".join(lines)
    assert len(text) < ss.MAX_TEXT
    r = ss.receive(text)
    assert r["status"] == "ok" and len(r["days"]) >= 89
    assert db.metrics_between(str(end - timedelta(days=88)), str(end - timedelta(days=88)))[0]["steps"] == 7088


def test_impossible_active_calories_are_dropped_and_cleared():
    """19 Aralık 2026: telefon 717 adım ve 1 dakika egzersizle 3.219 kcal aktif kalori gönderdi. Bu değer koçu
    yanıltmasın: kaydedilmez; daha önce kaydedildiyse sıradaki gönderimde silinir. Makul değer yine kabul edilir."""
    from datetime import date, timedelta
    assert ss.kcal_plausible(450, 6000, 40) and ss.kcal_plausible(900, None, None)
    assert not ss.kcal_plausible(3219, 717, 1)
    d = date.today() - timedelta(days=1)
    db.upsert_metrics(str(d), source="iphone", steps=717, exercise_min=1, active_kcal=3219)   # eski yanlış kayıt
    row = f"{d}T00:00:00+03:00;{d}T23:59:00+03:00"
    ss.receive(f"adim;{row};717;adım;iPhone\negzersiz;{row};1;dk;Saat\nkalori;{row};3219;kcal;Saat")
    assert db.metrics_between(str(d), str(d))[0]["active_kcal"] is None
    ss.receive(f"adim;{row};717;adım;iPhone\negzersiz;{row};1;dk;Saat\nkalori;{row};85;kcal;Saat")
    assert db.metrics_between(str(d), str(d))[0]["active_kcal"] == 85


def test_phone_text_is_kept_for_checking(tmp_path):
    """Telefonun gönderdiği ham metin kullanıcının klasöründe saklanır (son birkaç tane), yanlış bir değerin
    nereden geldiğine bakabilmek için."""
    from wellcrew import config
    d = datetime.now().date()
    for i in range(ss.RAW_KEEP + 2):
        ss.keep_raw(f"adim;{d}T00:00:00;{d}T23:00:00;{i};adım;iPhone", datetime(2026, 12, 19, 10, 0, i))
    kept = sorted((config.db_path().parent / "telefon-gelen").glob("saglik-*.txt"))
    assert len(kept) == ss.RAW_KEEP and kept[-1].read_text().endswith(f";{ss.RAW_KEEP + 1};adım;iPhone")
