"""Örnek veri: siteyi dolu göstermek için uydurma bir kullanıcı (scripts/make_sample.py'nin yazdığı dosya).

Dosyada yalnız ham veri vardır: profil, haftalık ders programı ve her gün için telefonun göndereceği iki paket
(sabah: uyku, HRV, nabız; akşam: adım, egzersiz, öğünler). Yüklenince geçmiş günler sırayla yaşatılır; haftalık
planları, taşınan antrenmanları ve öğrenilen kuralları gerçek ajanlar üretir. Sonraki günler zamanı gelince eklenir
(scheduler.py).

Örnek veri kullanıcının klasöründeki "ornek" klasöründe, ayrı bir veritabanındadır; kendi verisine dokunulmaz.
Bu klasör varken site onu gösterir (accounts.folder); kapatınca silinir.
"""
import json
import re
import shutil
import traceback
from datetime import date, timedelta
from pathlib import Path

from .. import catalog, clock, config, db, memory
from ..agents import head_coach
from ..llm import FakeLLM
from ..toolbox import DirectToolbox
from ..integrations import google_api
from . import actions, calendar
from .calendar import LocalCalendar, new_id

NAME, FILE = "ornek", "ornek-veri.json"


def read(path: Path, today: date) -> dict:
    """Dosyayı okur. Tarihleri tam haftalarla kaydırır ki dosyadaki gösteri günü bugüne en yakın haftaya gelsin."""
    text = path.read_text(encoding="utf-8")
    weeks = round((today - date.fromisoformat(json.loads(text)["show_day"])).days / 7)
    return json.loads(re.sub(r"\d{4}-\d\d-\d\d", lambda m: str(date.fromisoformat(m[0]) + timedelta(weeks=weeks)), text))


def add_day(day: date, data: dict):
    """Bir sabah gelenler: dünden kalanlar (akşam paketi, öğünler, yapılan antrenman) ve bu sabahın ölçümleri."""
    before = data["days"].get(str(day - timedelta(days=1)))
    if before:
        d = str(day - timedelta(days=1))
        db.upsert_metrics(d, source="demo", **before["evening"])
        db.add_water(d, before["water_ml"], source="demo")
        for slot, name in before["meals"].items():
            kcal, protein = catalog.dish_nutrition(name)
            db.add_meal(d, slot, name.lower(), 1, "porsiyon", kcal, protein, source="demo")
        for ev in db.events_between(d, d) if before["training"] else []:
            if ev["created_by_agent"] and ev["kind"] in ("training", "cardio", "light"):
                log_training(d, ev, before["training"] == "fewer_reps", data["start_weights"])
    if str(day) in data["days"]:
        db.upsert_metrics(str(day), source="demo", **data["days"][str(day)]["morning"])


def log_training(day: str, ev: dict, fewer_reps: bool, start_weights: dict):
    """Takvimdeki antrenmanı yapılmış olarak kaydeder. fewer_reps: hedefin 2 tekrar altında (ağırlık artmaz)."""
    if ev["kind"] != "training":
        minutes = int(ev["end"][11:13]) * 60 + int(ev["end"][14:16]) - int(ev["start"][11:13]) * 60 - int(ev["start"][14:16])
        db.add_workout(day, "yürüyüş", duration_min=minutes, source="demo")
        return
    for e in ev["details"]["exercises"]:
        db.add_workout(day, e["name"], e["weight_kg"] or start_weights.get(e["name"]), e["sets"],
                       e["reps"] - 2 * fewer_reps, source="demo")


def load(home: Path, path: Path, llm):
    """Dosyadaki geçmişi yaşatıp kullanıcının "ornek" klasörüne koyar. Geçmişi kurallarla, bugünü verilen modelle."""
    today = clock.today()
    data = read(path, today)
    folder = home / "hazirlanan" / NAME              # bitince yerine taşınır: yarım veri görünmez
    shutil.rmtree(folder.parent, ignore_errors=True)
    folder.mkdir(parents=True)
    (folder / FILE).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tb, rules = DirectToolbox(), FakeLLM()
    with config.as_user(folder):
        db.init_db()
        db.set_setting("sample", True)
        db.set_setting("profile_confirmed", True)
        db.save_profile(data["profile"])
        days = [date.fromisoformat(d) for d in data["days"]]
        for monday in (d for d in days if d.weekday() == 0):
            for weekday, start, end, title in data["week"]:
                d = monday + timedelta(days=weekday)
                LocalCalendar().create_event({"id": new_id(), "title": title, "start": f"{d}T{start}", "end": f"{d}T{end}",
                                              "kind": "external", "created_by_agent": False})
        for day in (d for d in days if d <= today):
            db.set_setting("demo_today", str(day))                        # ajanlar o sabahtaymış gibi çalışır
            add_day(day, data)
            if day == today:
                break
            done = head_coach.morning(day, tb, rules, force=True)["action_ids"]
            if done and str(day) in data["undo"]:
                actions.undo(done[0], data["undo"][str(day)], toolbox=tb, llm=rules)
            if day.weekday() == 6:
                head_coach.weekly(day, tb, rules)
        for text in data["told_coach"]:
            memory.add("bilgi", text)
        db.set_setting("demo_today", None)
        head_coach.morning(today, tb, llm, force=True)
    leave_google(since=str(today))               # Google Takvim bağlıysa orada da bu plan görünsün
    folder.rename(home / NAME)
    folder.parent.rmdir()
    with config.as_user(home / NAME):
        join_google()


def new_day(today: date):
    """Zamanlayıcı her sabah, sabah kontrolünden önce çağırır: son eklenen günden bu yana geçen günleri ekler."""
    data = json.loads((config.user_dir() / FILE).read_text(encoding="utf-8"))
    nights = [r["date"] for r in db.metrics_between(min(data["days"]), str(today)) if r["sleep_hours"]]
    last = date.fromisoformat(nights[-1])
    for i in range((today - last).days):
        add_day(last + timedelta(days=i + 1), data)


def close():
    """Örnek veriyi siler; site (ve bağlıysa Google Takvim) yine kullanıcının kendi planını gösterir."""
    if db.get_setting("sample"):
        folder = config.user_dir()
        leave_google()
        shutil.rmtree(folder)
        with config.as_user(folder.parent):
            join_google()


def join_google():
    """Açık olan veritabanının planını Google Takvim'e yazar (bağlıysa)."""
    if google_api.state() == "on":
        _try(calendar.push)


def leave_google(**since):
    """Açık olan veritabanının planını Google Takvim'den siler (bağlıysa)."""
    if google_api.state() == "on":
        _try(calendar.withdraw, **since)


def _try(job, **args):
    try:
        job(**args)
    except Exception:  # noqa: BLE001 - Google'a ulaşılamasa da site veriyi değiştirir
        traceback.print_exc()
