"""Zamanlayıcı: ajanları kullanıcı bir şey demeden, zamanı gelince çalıştırır.

- Her dakika: iPhone kestirmesinin iCloud Drive'a bıraktığı yeni sağlık verisi dosyalarını içe aktarır
- Her sabah 07:00'den sonra: sabah kontrolü (günde bir kez). Telefondan veri geliyorsa bugünün uykusu
  ve HRV'si gelene kadar en geç 10:00'a kadar bekler.
- Pazar 19:00'dan sonra: gelecek haftanın planlaması (haftada bir kez)
Web sunucusu her dakika tick_all() çalıştırır: giriş açıkken (WELLCREW_AUTH=google) aynı işler her kullanıcı için,
o kullanıcının kendi veritabanında yapılır. Örnek veri dosyası yüklüyse her sabah onun yeni günü de eklenir.
Sabit demo gününde (`demo` komutu) çalışmaz.
"""
import traceback
from datetime import datetime

from . import clock, config, db

MORNING_HOUR = 7
PHONE_WAIT_UNTIL = 10         # telefondan bugünün verisi gelmediyse sabah kontrolü en geç bu saatte çalışır
WEEKLY_HOUR = 19


def due(now: datetime) -> list[str]:
    jobs = []
    today = now.date().isoformat()
    if now.hour >= MORNING_HOUR and db.get_setting("last_morning") != today:
        from .integrations import shortcuts_sync
        if now.hour >= PHONE_WAIT_UNTIL or not shortcuts_sync.waiting_for_phone(today):
            jobs.append("morning")
    if now.weekday() == 6 and now.hour >= WEEKLY_HOUR and db.get_setting("last_weekly") != today:
        jobs.append("weekly")
    return jobs


def import_phone_data():
    """Telefondan gelen dosyaları içe aktarır; bir hata sabah kontrolünü engellemesin diye yakalanır."""
    try:
        from .integrations import shortcuts_sync
        return shortcuts_sync.import_new()
    except Exception:
        traceback.print_exc()
        return None


def tick():
    if db.get_setting("demo_today"):
        return []
    if config.user_dir() is None:        # tek kullanıcı: iCloud klasöründeki dosyalar
        import_phone_data()
    if not db.get_setting("scheduler_enabled", True):
        return []
    from .agents import head_coach
    jobs = due(datetime.now())
    for job in jobs:
        if job == "morning":
            if db.get_setting("sample"):
                from .services import sample
                sample.new_day(clock.today())
            head_coach.morning(llm=model())
        elif job == "weekly":
            head_coach.weekly(llm=model())
    return jobs


def model():
    """Kullanıcının Ayarlar > Yapay zekâ seçimi: "Yalnız kurallar" seçiliyse kendiliğinden yapılan işler de
    kurallarla yapılır (sayfalardaki gibi)."""
    from .llm import FakeLLM, get_llm
    return FakeLLM() if db.get_setting("force_fake_llm", False) else get_llm()


def tick_all() -> dict:
    """Aydınlatma metnini onaylamış her kullanıcı için tick(). Bir kullanıcının hatası ötekileri durdurmaz."""
    from . import accounts
    if not config.AUTH:                  # giriş kapalı: tek kullanıcı
        return {"local": tick()}
    done = {}
    for user in accounts.users():
        if accounts.needs_consent(user):
            continue
        with config.as_user(accounts.folder(user)):
            try:
                done[user["id"]] = tick()
            except Exception:
                traceback.print_exc()
    return done

