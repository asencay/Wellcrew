"""Takvim ve yapılacaklar listesi.

İki arka uç (backend) var, ikisi de aynı fonksiyonları sunar:
- LocalCalendar: bilgisayardaki veritabanında duran takvim (internetsiz, demo ve testler için)
- GoogleCalendar: Google Calendar ve Google Tasks. Ajanın oluşturduğu etkinliklerin ayrıntıları
  yerel veritabanında da tutulur (ayna), çünkü Google'a sadece başlık ve saat yazılır.
Takvim MCP sunucusu bu fonksiyonları araç olarak sunar.
"""
import uuid
from datetime import date, datetime, timedelta

from .. import clock, config, db


def new_id() -> str:
    # Google'ın kabul ettiği karakterler: 0-9 ve a-v. uuid4().hex sadece 0-9 ve a-f içerir.
    return uuid.uuid4().hex


class LocalCalendar:
    name = "local"

    def list_events(self, start: str, end: str) -> list[dict]:
        return db.events_between(start, end)

    def get_event(self, event_id):
        return db.get_event(event_id)

    def create_event(self, ev: dict) -> dict:
        db.add_event(ev)
        return db.get_event(ev["id"])

    def update_event(self, event_id, **fields) -> dict:
        db.update_event(event_id, **fields)
        return db.get_event(event_id)

    def delete_event(self, event_id):
        db.delete_event(event_id)

    def create_tasks(self, list_title, items, batch_id):
        db.add_task_items(list_title, items, batch_id)

    def delete_tasks(self, batch_id):
        db.delete_task_batch(batch_id)


class GoogleCalendar(LocalCalendar):
    name = "google"

    def __init__(self):
        from ..integrations import google_api
        self.g = google_api
        self.cal = google_api.calendar_service()
        self.tasks = google_api.tasks_service()

    def list_events(self, start, end):
        end = end if "T" in end else end + "T23:59"
        items = self.g.list_events(self.cal, start, end)
        out = []
        for it in items:
            mirror = db.get_event(it["id"])
            if mirror:                                   # ajanın oluşturduğu etkinlik
                mirror.update(start=it["start"], end=it["end"], title=it["title"])
                out.append(mirror)
            else:                                        # kullanıcının kendi etkinliği
                out.append({"id": it["id"], "title": it["title"], "start": it["start"], "end": it["end"],
                            "kind": "external", "intensity": None, "created_by_agent": False, "details": {},
                            "external_id": it["id"]})
        return out

    def create_event(self, ev):
        self.g.insert_event(self.cal, ev)
        db.add_event({**ev, "external_id": ev["id"]})
        return db.get_event(ev["id"])

    def update_event(self, event_id, **fields):
        db.update_event(event_id, **fields)
        ev = db.get_event(event_id)
        self.g.patch_event(self.cal, ev)
        return ev

    def delete_event(self, event_id):
        self.g.delete_event(self.cal, event_id)
        db.delete_event(event_id)

    def create_tasks(self, list_title, items, batch_id):
        list_id = self.g.find_or_create_tasklist(self.tasks, list_title)
        db.add_task_items(list_title, items, batch_id)
        for row in db.task_items(list_title):
            if row["batch_id"] == batch_id and not row["external_id"]:
                task_id = self.g.insert_task(self.tasks, list_id, row["title"], row["notes"])
                with db.connect() as c:
                    c.execute("UPDATE task_items SET external_id=? WHERE id=?", (f"{list_id}|{task_id}", row["id"]))

    def delete_tasks(self, batch_id):
        for row in db.task_items():
            if row["batch_id"] == batch_id and row["external_id"]:
                list_id, task_id = row["external_id"].split("|")
                self.g.delete_task(self.tasks, list_id, task_id)
        db.delete_task_batch(batch_id)


def backend_name() -> str:
    return db.get_setting("calendar_backend", config.CALENDAR_BACKEND)


def get_calendar():
    if backend_name() != "google":
        return LocalCalendar()
    if config.user_dir() is None:
        return GoogleCalendar()
    try:
        return GoogleCalendar()
    except PermissionError:
        # Giriş açık web: bu kullanıcının Google izni geçersiz. Koç çalışmaya devam etsin diye plan yerel takvime
        # yazılır; Ayarlar > Hesap "Yeniden bağlan" der (google_reconnect ayarı).
        db.set_setting("google_reconnect", True)
        return LocalCalendar()


def push_local_events(days: int = 14) -> int:
    """Google Takvim yeni bağlandığında: ajanın yerel takvimdeki önümüzdeki etkinliklerini Google'a da yazar.
    Böylece bağlantıdan önce yapılan plan kaybolmaz (Google bağlıyken takvim Google'dan okunur)."""
    from ..integrations import google_api
    service = google_api.calendar_service()
    start = clock.now()
    n = 0
    for ev in db.events_between(start.strftime("%Y-%m-%dT%H:%M"),
                                (start + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M")):
        if ev.get("created_by_agent") and not ev.get("external_id") and ev.get("intensity") != "iptal":
            google_api.insert_event(service, ev)
            db.update_event(ev["id"], external_id=ev["id"])
            n += 1
    return n


# --- boş zaman bulma ------------------------------------------------------------------

def slot_of(hour: int) -> str:
    return "morning" if hour < 12 else "afternoon" if hour < 17 else "evening"


def overlaps(start: datetime, end: datetime, events: list[dict]) -> bool:
    for ev in events:
        if ev.get("kind") == "allday" or ev.get("intensity") == "iptal":
            continue
        s, e = datetime.fromisoformat(ev["start"]), datetime.fromisoformat(ev["end"])
        if start < e and s < end:
            return True
    return False


def free_slots(day: date, minutes: int, events: list[dict], earliest_hour=None, latest_start_hour=None,
               avoid_slots=(), preferred_hour=None, now: datetime | None = None) -> list[str]:
    """O gün `minutes` dakikalık boş başlangıç saatleri (30 dakikada bir), tercih edilen saate yakın olan önce.

    Etkinliklerin arasında 15 dakika boşluk bırakılır (yol ve hazırlık için).
    """
    earliest = max(config.DAY_START_HOUR, earliest_hour if earliest_hour is not None else 0)
    latest = min(config.DAY_END_HOUR * 60 - minutes,
                 (latest_start_hour if latest_start_hour is not None else 23) * 60)
    now = now or clock.now()
    buffer = timedelta(minutes=15)
    out = []
    t = earliest * 60
    while t <= latest:
        start = datetime.combine(day, datetime.min.time()) + timedelta(minutes=t)
        end = start + timedelta(minutes=minutes)
        if (start > now and slot_of(start.hour) not in avoid_slots
                and not overlaps(start - buffer, end + buffer, events)):
            out.append(start.strftime("%Y-%m-%dT%H:%M"))
        t += 30
    if preferred_hour is not None:
        out.sort(key=lambda s: abs(int(s[11:13]) * 60 + int(s[14:16]) - preferred_hour * 60))
    return out
