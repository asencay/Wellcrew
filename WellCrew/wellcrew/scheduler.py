"""Zamanlayıcı: ajanları kullanıcı bir şey demeden, zamanı gelince çalıştırır.

- Her dakika: iPhone kestirmesinin iCloud Drive'a bıraktığı yeni sağlık verisi dosyalarını içe aktarır
- Her sabah 07:00'den sonra: sabah kontrolü (günde bir kez). Telefondan veri geliyorsa bugünün uykusu
  ve HRV'si gelene kadar en geç 10:00'a kadar bekler.
- Pazar 19:00'dan sonra: gelecek haftanın planlaması (haftada bir kez)
Uygulama (Streamlit) açıkken arka planda çalışır. Ayrıca tek başına da çalıştırılabilir:
python -m wellcrew.scheduler
Demo tarihi seçiliyken çalışmaz (demo sırasında takvim kendi kendine değişmesin diye).

Giriş açık web sürümünde (WELLCREW_AUTH=google) web sunucusu her dakika tick_all() çalıştırır: aynı işler her
kullanıcı için, o kullanıcının kendi veritabanında yapılır. Telefon verisi orada klasörden okunmaz; telefon
kişiye özel adrese kendisi gönderir (/api/saglik/...).
"""
import threading
import time
import traceback
from datetime import datetime

from . import config, db

MORNING_HOUR = 7
PHONE_WAIT_UNTIL = 10         # telefondan bugünün verisi gelmediyse sabah kontrolü en geç bu saatte çalışır
WEEKLY_HOUR = 19
_started = False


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
            head_coach.morning(llm=model())
        elif job == "weekly":
            head_coach.weekly(llm=model())
    return jobs


def model():
    """Kullanıcının Ayarlar > Yapay zekâ seçimi: "Yalnız kurallar" seçiliyse kendiliğinden yapılan işler de
    kurallarla yapılır (sayfalardaki gibi)."""
    from .llm import FakeLLM, get_llm
    if config.FAKE_LLM or db.get_setting("force_fake_llm", False):
        return FakeLLM()
    return get_llm(db.get_setting("model") or None)


def tick_all() -> dict:
    """Giriş açık web: aydınlatma metnini onaylamış her kullanıcı için tick(). Bir kullanıcının hatası
    ötekileri durdurmaz."""
    from . import accounts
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


def _loop(interval):
    while True:
        try:
            tick()
        except Exception:
            traceback.print_exc()
        time.sleep(interval)


def start_background(interval=60):
    """Arka planda bir kez başlatır (Streamlit her yenilemede tekrar başlatmasın diye)."""
    global _started
    if not _started:
        _started = True
        threading.Thread(target=_loop, args=(interval,), daemon=True, name="wellcrew-scheduler").start()


def main():
    db.init_db()
    print("WellCrew zamanlayıcı çalışıyor (durdurmak için Ctrl+C).")
    _loop(60)


if __name__ == "__main__":
    main()
