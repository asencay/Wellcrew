"""Apple Health export.zip içe aktarımı: yanlış yol ya da bozuk dosya traceback yerine anlaşılır hata vermeli."""
import zipfile
from datetime import date

import pytest

from wellcrew import config, db
from wellcrew.integrations import apple_health as ah
from wellcrew.integrations import shortcuts_sync as ss


def _export_xml():
    day = date.today().isoformat()
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<HealthData locale="tr_TR">\n'
            f' <Record type="HKQuantityTypeIdentifierStepCount" sourceName="iPhone" '
            f'startDate="{day} 10:00:00 +0300" endDate="{day} 10:05:00 +0300" value="1200"/>\n</HealthData>\n')


def test_quotes_and_spaces_from_explorer_are_ignored(tmp_path):
    assert config.clean_path(f'  "{tmp_path}"  ') == tmp_path


def test_file_or_folder_with_export_is_imported(tmp_path):
    (tmp_path / "export.xml").write_text(_export_xml(), encoding="utf-8")
    assert ah.import_file(f'"{tmp_path / "export.xml"}"')["days"] == 1      # dosya yolu, tırnaklı
    assert ah.import_file(tmp_path)["days"] == 1                            # klasör: içindeki export.xml alınır
    with zipfile.ZipFile(tmp_path / "export.zip", "w") as z:
        z.writestr("apple_health_export/export.xml", _export_xml())
    assert ah.find_export(tmp_path).name == "export.zip"                    # zip varsa o tercih edilir
    assert ah.import_file(tmp_path)["days"] == 1
    assert db.metrics_between(date.today().isoformat(), date.today().isoformat())[0]["steps"] == 1200


def test_wrong_paths_give_readable_errors(tmp_path):
    (tmp_path / "bos").mkdir()
    (tmp_path / "bozuk.zip").write_text("zip değil", encoding="utf-8")
    (tmp_path / "icsiz.zip").touch()
    with zipfile.ZipFile(tmp_path / "icsiz.zip", "w") as z:
        z.writestr("baska.txt", "x")
    (tmp_path / "bozuk.xml").write_text("<HealthData><Record", encoding="utf-8")
    for wrong in (tmp_path / "bos", tmp_path / "yok.zip", tmp_path / "bozuk.zip", tmp_path / "icsiz.zip",
                  tmp_path / "bozuk.xml"):
        with pytest.raises(ah.ExportError):
            ah.import_file(wrong)


def test_phone_folder_is_recognized(tmp_path):
    other = tmp_path / "Belgeler"
    other.mkdir()
    assert not ss.is_phone_folder(other) and not ss.is_phone_folder(tmp_path / "yok")
    (other / "saglik-2026-10-30.txt").write_text("adim;2026-10-30;2026-10-30;1;count;\n", encoding="utf-8")
    assert ss.is_phone_folder(other)
    empty = tmp_path / "WellCrew"
    empty.mkdir()
    assert ss.is_phone_folder(empty)                       # kestirme henüz çalışmamış olsa da klasörün adı yeter
    db.set_setting("shortcuts_dir", f'"{empty}"')          # tırnaklı yapıştırılan yol da bulunur
    assert ss.find_folder() == empty


def test_export_reads_extra_types(tmp_path):
    day = date.today().isoformat()
    rec = ('<Record type="{t}" sourceName="Watch" unit="{u}" startDate="{d} {a} +0300" endDate="{d} {b} +0300" '
           'value="{v}"/>')
    rows = [("HKQuantityTypeIdentifierWalkingHeartRateAverage", "count/min", "12:00:00", "12:00:00", "101"),
            ("HKQuantityTypeIdentifierRespiratoryRate", "count/min", "03:00:00", "03:00:00", "15.2"),
            ("HKQuantityTypeIdentifierBodyFatPercentage", "%", "08:00:00", "08:00:00", "0.2"),
            ("HKQuantityTypeIdentifierFlightsClimbed", "count", "10:00:00", "10:10:00", "4"),
            ("HKQuantityTypeIdentifierFlightsClimbed", "count", "15:00:00", "15:10:00", "3"),
            ("HKQuantityTypeIdentifierAppleStandTime", "min", "11:00:00", "11:05:00", "5"),
            ("HKCategoryTypeIdentifierMindfulSession", "", "21:00:00", "21:07:00", "HKCategoryValueNotApplicable")]
    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n<HealthData locale="tr_TR">\n'
           + "\n".join(rec.format(t=t, u=u, d=day, a=a, b=b, v=v) for t, u, a, b, v in rows) + "\n</HealthData>\n")
    (tmp_path / "export.xml").write_text(xml, encoding="utf-8")
    ah.import_file(tmp_path / "export.xml")
    row = db.metrics_between(day, day)[0]
    assert row["walking_hr"] == 101 and row["resp_rate"] == 15.2 and row["body_fat"] == 20.0
    assert row["flights"] == 7 and row["stand_min"] == 5 and row["mindful_min"] == 7
