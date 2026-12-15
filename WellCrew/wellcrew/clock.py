"""Bugünün tarihi ve saati.

Demo ve testlerde "bugün" değiştirilebilir:
- ortam değişkeni: WELLCREW_TODAY=2026-10-27
- ya da arayüzdeki demo tarihi (veritabanında 'demo_today' ayarı)
Demo tarihi varken saat hep 07:30 kabul edilir (sabah kontrolü saati).
"""
import os
from datetime import date, datetime, time, timedelta

DEMO_TIME = time(7, 30)


def _override():
    v = os.getenv("WELLCREW_TODAY")
    if v:
        return date.fromisoformat(v)
    from . import db
    try:
        v = db.get_setting("demo_today")
    except Exception:
        v = None
    return date.fromisoformat(v) if v else None


def today() -> date:
    return _override() or date.today()


def now() -> datetime:
    d = _override()
    return datetime.combine(d, DEMO_TIME) if d else datetime.now().replace(microsecond=0)


def monday_of(d: date) -> date:
    return d - timedelta(days=d.weekday())


def next_monday(d: date) -> date:
    """d'den sonraki ilk pazartesi (pazar planlaması bu haftayı planlar)."""
    return d + timedelta(days=7 - d.weekday())


WEEKDAYS = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]
MONTHS = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül",
          "Ekim", "Kasım", "Aralık"]


def nice_date(d) -> str:
    """'2026-10-27' -> '27 Ekim Salı'"""
    d = date.fromisoformat(d[:10]) if isinstance(d, str) else d
    return f"{d.day} {MONTHS[d.month - 1]} {WEEKDAYS[d.weekday()]}"


def nice_time(ts: str) -> str:
    """'2026-10-27T18:00' -> '27 Ekim Salı 18:00'"""
    return f"{nice_date(ts)} {ts[11:16]}"


def relative(text: str, today: date) -> str:
    """Koçun cümlesindeki bugünün ve yarının tarihini 'bugün' ve 'yarın' yapar ('25 Kasım Çarşamba 16:30' ->
    'yarın 16:30'); kartta ve sohbette cümle kısa dursun."""
    for d, word in ((today, "bugün"), (today + timedelta(days=1), "yarın")):
        text = text.replace(nice_date(d), word)
    return text
