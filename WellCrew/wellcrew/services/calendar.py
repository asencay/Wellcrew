"""Takvim ve yapılacaklar listesi.

İki arka uç (backend) var, ikisi de aynı fonksiyonları sunar:
- LocalCalendar: kullanıcının veritabanında duran takvim (Google Takvim'ini bağlamayanlar için)
- GoogleCalendar: Google Calendar ve Google Tasks. WellCrew'un etkinlikleri veritabanında da durur (ayna), çünkü
  hareketler ve ağırlıklar Google'da tutulmaz. Kullanıcının Google'da yaptığı değişiklik okurken aynaya yazılır.
Takvim MCP sunucusu bu fonksiyonları araç olarak sunar.
"""
import traceback
import uuid
from datetime import date, datetime, timedelta
from functools import cached_property

from .. import clock, config, db


def new_id() -> str:
    # Google'ın kabul ettiği karakterler: 0-9 ve a-v. uuid4().hex sadece 0-9 ve a-f içerir.
    return uuid.uuid4().hex


def manual(ev: dict) -> bool:
    """Kullanıcının WellCrew takviminden kendisinin eklediği etkinlik mi?"""
    return bool((ev.get("details") or {}).get("manual"))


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
        """Listeyi yazar. Liste zaten varsa yalnız değişen maddeleri ekler ve siler."""
        titles = {it["title"] for it in items}
        old = [row for row in db.task_items(list_title) if row["batch_id"] == batch_id]
        self._remove([row for row in old if row["title"] not in titles])
        have = {row["title"] for row in old}
        db.add_task_items(list_title, [it for it in items if it["title"] not in have], batch_id)

    def delete_tasks(self, batch_id):
        self._remove([row for row in db.task_items() if row["batch_id"] == batch_id])

    def _remove(self, rows):
        db.delete_task_items([row["id"] for row in rows])


class GoogleCalendar(LocalCalendar):
    """Değişiklik önce Google'a, sonra veritabanına yazılır: Google'a ulaşılamazsa iş hiç yapılmamış olur ve iki taraf
    birbirini tutar. Okurken ulaşılamazsa takvimin veritabanındaki son hâli görünür."""
    name = "google"

    def __init__(self):
        from ..integrations import google_api
        self.g = google_api

    @cached_property
    def cal(self):
        return self.g.calendar_service()

    @cached_property
    def tasks(self):
        return self.g.tasks_service()

    def list_events(self, start, end):
        mine = super().list_events(start, end)
        try:
            items = self.g.list_events(self.cal, start, end if "T" in end else end + "T23:59")
            here = {it["id"] for it in items}
            for ev in mine:
                if ev["external_id"] and ev["id"] not in here:       # kullanıcı Google'da silmiş ya da başka güne almış
                    moved = self.g.get_event(self.cal, ev["id"])
                    if moved:
                        self._from_google(moved)
                    else:
                        db.delete_event(ev["id"])
            only_here = [ev for ev in mine if not ev["external_id"]]      # Google'a hiç yazılmamış olanlar
            return sorted(only_here + list(filter(None, map(self._from_google, items))), key=lambda e: e["start"])
        except Exception:  # noqa: BLE001 - internet ya da izin sorunu
            traceback.print_exc()
            return mine

    def _from_google(self, it: dict) -> dict | None:
        """Google'daki etkinlik. WellCrew'unkiyse ayrıntıları veritabanından gelir, değişen saati oraya yazılır."""
        ev = db.get_event(it["id"])
        if not ev:                       # ours: sitede artık olmayan bir plandan kalmış (ör. kapatılan örnek veri)
            return None if it["ours"] else {
                "id": it["id"], "title": it["title"], "start": it["start"], "end": it["end"], "kind": "external",
                "intensity": None, "created_by_agent": False, "details": {"note": it["note"]}, "external_id": it["id"]}
        changed = {k: it[k] for k in ("title", "start", "end") if it[k] != ev[k]}
        if it["note"] != ev["details"].get("note", ""):
            changed["details"] = {**ev["details"], "note": it["note"]}
        if changed:
            db.update_event(ev["id"], **changed)
        return {**ev, **changed}

    def get_event(self, event_id):
        ev = db.get_event(event_id)
        if not ev:
            it = self.g.get_event(self.cal, event_id)
            ev = self._from_google(it) if it else None
        return ev

    def create_event(self, ev):
        self.g.insert_event(self.cal, ev)
        return super().create_event({**ev, "external_id": ev["id"]})

    def update_event(self, event_id, **fields):
        ev = self.get_event(event_id)
        if ev["external_id"] and not self.g.patch_event(self.cal, ev, fields):
            db.delete_event(event_id)                       # kullanıcı Google'da silmiş
            raise ValueError(f"Etkinlik bulunamadı: {event_id}")
        db.update_event(event_id, **fields)
        return {**ev, **fields}

    def delete_event(self, event_id):
        ev = self.get_event(event_id)
        if ev and ev["external_id"]:
            self.g.delete_event(self.cal, event_id)
        db.delete_event(event_id)

    def create_tasks(self, list_title, items, batch_id):
        super().create_tasks(list_title, items, batch_id)
        self.send_tasks(list_title)

    def send_tasks(self, list_title):
        """Listenin Google'a henüz yazılmamış maddelerini yazar."""
        new = [row for row in db.task_items(list_title) if not row["external_id"]]
        list_id = self.g.find_or_create_tasklist(self.tasks, list_title) if new else None
        for row in new:
            task_id = self.g.insert_task(self.tasks, list_id, row["title"], row["notes"])
            db.set_task_external(row["id"], f"{list_id}|{task_id}")

    def _remove(self, rows):
        for row in rows:
            if row["external_id"]:
                self.g.delete_task(self.tasks, *row["external_id"].split("|"))
        super()._remove(rows)


def get_calendar():
    """Kullanıcı Google Takvim'ini bağladıysa o, bağlamadıysa (ya da izni bittiyse) sitenin kendi takvimi. İzni bitince
    plan WellCrew'da sürer; Ayarlar > Hesap "Yeniden bağla" der."""
    from ..integrations import google_api
    return GoogleCalendar() if google_api.state() == "on" else LocalCalendar()


# --- Google'a geçiş ---------------------------------------------------------------------

def push(days: int = 60):
    """Google Takvim bağlanınca: koçun ve kullanıcının WellCrew'daki önümüzdeki etkinliklerini ve son alışveriş listesini
    Google'a yazar. Daha önce yazılmış olanları günceller (izin kesikken değişmiş olabilir)."""
    cal, now = GoogleCalendar(), clock.now()
    for ev in db.events_between(f"{now:%Y-%m-%dT%H:%M}", f"{now + timedelta(days=days):%Y-%m-%dT%H:%M}"):
        if not (ev["created_by_agent"] or manual(ev)) or ev["intensity"] == "iptal":
            continue
        if ev["external_id"]:
            if not cal.g.patch_event(cal.cal, ev, {}):
                db.delete_event(ev["id"])
        else:
            cal.g.insert_event(cal.cal, ev)
            db.update_event(ev["id"], external_id=ev["id"])
    rows = db.task_items()
    if rows:
        cal.send_tasks(rows[-1]["list_title"])


def withdraw(since: str = "2000-01-01"):
    """push'un tersi: WellCrew'un bu veritabanından Google'a yazdığı, since'ten sonraki etkinlikleri ve listeleri
    Google'dan siler. Site örnek veriye geçerken ya da örnek veri kapanırken kullanılır (services/sample.py)."""
    cal = GoogleCalendar()
    for ev in db.events_between(since, "2100-01-01"):
        if ev["external_id"]:
            cal.g.delete_event(cal.cal, ev["id"])
            db.update_event(ev["id"], external_id=None)
    for row in db.task_items():
        if row["external_id"]:
            cal.g.delete_task(cal.tasks, *row["external_id"].split("|"))
            db.set_task_external(row["id"], None)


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
