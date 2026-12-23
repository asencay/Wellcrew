"""Veritabanı güncellemesi: eski veritabanına yeni sütunlar eklenir, kayıtlar silinmez."""
import sqlite3

import pytest

from wellcrew import db
from wellcrew.metrics import METRICS

NEW = [m.key for m in METRICS[9:]]            # ilk dokuz türden sonra eklenenler


def _columns():
    with db.connect() as c:
        return {r["name"] for r in c.execute("PRAGMA table_info(daily_metrics)")}


def test_old_database_gets_the_new_columns_and_keeps_its_rows():
    with db.connect() as c:                       # yeni sağlık sütunları gelmeden önceki hâli
        for col in NEW:
            c.execute(f"ALTER TABLE daily_metrics DROP COLUMN {col}")
    assert not set(NEW) & _columns()
    db.upsert_metrics("2026-12-01", source="iphone", steps=8000)

    db.init_db()

    assert set(NEW) <= _columns()
    rows = db.metrics_between("2026-12-01", "2026-12-01")
    assert rows[0]["steps"] == 8000 and rows[0]["walking_hr"] is None


def test_a_column_added_a_moment_earlier_by_another_process_is_not_an_error():
    with db.connect() as c:
        db._add_column(c, "daily_metrics", "walking_hr", "REAL")      # zaten var: sessizce geçer
        with pytest.raises(sqlite3.OperationalError):
            db._add_column(c, "olmayan_tablo", "x", "REAL")           # başka hatalar gizlenmez
