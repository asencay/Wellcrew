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
