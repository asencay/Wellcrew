"""Google Takvim ve Google Yapılacaklar ile iki yönlü eşleşme. Google'ın yerine, etkinlikleri bellekte tutan ve
Google'ın hata kodlarını (404, 409, 410) veren bir sahtesi konur; internete çıkılmaz."""
import json
from datetime import timedelta
from types import SimpleNamespace

import pytest
from googleapiclient.errors import HttpError

from wellcrew import clock, config, db
from wellcrew.agents import head_coach
from wellcrew.integrations import google_api
from wellcrew.services import actions, calendar, demo_data, sample


class FakeGoogle:
    """service.events().insert(...).execute() gibi çağrılara cevap verir."""

    def __init__(self):
        self.items, self.tasks_, self.lists, self.down, self.calls = {}, {}, {}, False, 0

    def answer(self, job):
        def execute(num_retries=0):
            self.calls += 1
            if self.down:
                raise ConnectionError("internet yok")
            return job()
        return SimpleNamespace(execute=execute)

    @staticmethod
    def error(status):
        raise HttpError(SimpleNamespace(status=status, reason=""), b"")

    def events(self):
        def live(event_id):
            if event_id not in self.items:
                self.error(404)
            return self.items[event_id]

        def insert(calendarId, body):
            return self.answer(lambda: self.error(409) if body["id"] in self.items
                               else self.items.update({body["id"]: {"status": "confirmed", **body}}))

        def patch(calendarId, eventId, body):
            def job():
                if live(eventId)["status"] == "cancelled" and body.get("status") != "confirmed":
                    self.error(404)
                self.items[eventId].update(body)
                return self.items[eventId]
            return self.answer(job)

        def delete(calendarId, eventId):
            def job():
                if live(eventId)["status"] == "cancelled":
                    self.error(410)
                self.items[eventId]["status"] = "cancelled"
            return self.answer(job)

        def list(calendarId, timeMin, timeMax, **_):
            return self.answer(lambda: {"items": [i for i in self.items.values() if i["status"] != "cancelled"
                                                  and i["start"]["dateTime"] < timeMax and i["end"]["dateTime"] > timeMin]})
        return SimpleNamespace(insert=insert, patch=patch, delete=delete, list=list,
                               get=lambda calendarId, eventId: self.answer(lambda: live(eventId)))

    def tasklists(self):
        def insert(body):
            return self.answer(lambda: self.lists.update({body["title"]: body["title"]}) or {"id": body["title"]})
        return SimpleNamespace(insert=insert, list=lambda maxResults: self.answer(
            lambda: {"items": [{"id": t, "title": t} for t in self.lists]}))

    def tasks(self):
        def insert(tasklist, body):
            def job():
                self.tasks_[str(len(self.tasks_) + 1)] = body["title"]
                return {"id": str(len(self.tasks_))}
            return self.answer(job)
        return SimpleNamespace(insert=insert, delete=lambda tasklist, task: self.answer(
            lambda: self.tasks_.pop(task, None) or self.error(404)))

    # --- kullanıcının Google'da yaptıkları

    def titles(self) -> set[str]:
        return {i["summary"] for i in self.items.values() if i["status"] != "cancelled"}

    def move(self, event_id, start, end):
        self.items[event_id].update(google_api._times({"start": start, "end": end}))


@pytest.fixture
def google(monkeypatch, tmp_path):
    """Google Takvim'i bağlı bir kullanıcı."""
    fake, home = FakeGoogle(), tmp_path / "users" / "1"
    monkeypatch.setattr(google_api, "calendar_service", lambda: fake)
    monkeypatch.setattr(google_api, "tasks_service", lambda: fake)
    home.mkdir(parents=True)
    with config.as_user(home):
        db.init_db()
        yield fake


def connect():
    google_api.save_web_tokens(config.user_dir(), {"refresh_token": "r", "access_token": "a",
                                                   "scope": " ".join(google_api.SCOPES)})
    calendar.push()


def workout(tb) -> dict:
    """Örnek haftanın yarından sonraki ilk antrenmanı."""
    today = clock.today()
    week = tb.call("calendar", "list_events", start=str(today + timedelta(days=1)), end=str(today + timedelta(days=6)))
    return next(e for e in week["events"] if e["kind"] == "training")


def test_connecting_writes_the_plan_and_the_shopping_list(google, tb, llm):
    today = demo_data.load("normal", toolbox=tb, llm=llm)
    lessons = {e["title"] for e in db.events_between(str(today), str(today + timedelta(days=6))) if e["kind"] == "external"}
    ev = workout(tb)
    assert google.items == {} and calendar.get_calendar().name == "local"
    connect()
    assert calendar.get_calendar().name == "google"
    assert ev["title"] in google.titles() and not lessons & google.titles()
    assert google_api.OURS in google.items[ev["id"]]["description"]
    assert set(google.tasks_.values()) == {t["title"] for t in db.task_items()}
    before = dict(google.items)
    connect()                                                          # yeniden bağlanmak hiçbir şeyi ikilemez
    assert google.items.keys() == before.keys()
    assert len(google.tasks_) == len(db.task_items())


def test_changes_go_both_ways(google, tb, llm):
    demo_data.load("normal", toolbox=tb, llm=llm)
    connect()
    ev = workout(tb)
    day = ev["start"][:10]
    # koç taşır: Google'da da taşınır, geri alınınca geri gelir
    tb.call("calendar", "move_event", event_id=ev["id"], new_start=f"{day}T20:00", new_end=f"{day}T21:00")
    assert google.items[ev["id"]]["start"]["dateTime"].startswith(f"{day}T20:00")
    # kullanıcı Google'da saatini değiştirir ve not yazar: WellCrew bunu görür, hareketler kaybolmaz
    google.move(ev["id"], f"{day}T21:00", f"{day}T22:00")
    google.items[ev["id"]]["description"] = "Havlu al<br>" + google.items[ev["id"]]["description"]
    seen = workout(tb)
    assert seen["start"] == f"{day}T21:00" and seen["details"]["note"] == "Havlu al" and seen["details"]["exercises"]
    assert db.get_event(ev["id"]) == seen
    # koç hafifletir: kullanıcının notu Google'da kalır
    tb.call("calendar", "update_event", event_id=ev["id"], title="WellCrew · Hafif")
    assert google.items[ev["id"]]["description"].startswith("Havlu al\n\n" + google_api.OURS)
    # başka haftaya alınırsa bu haftada görünmez; Google'da silinirse WellCrew'dan da kalkar
    google.move(ev["id"], f"{clock.today() + timedelta(days=10)}T18:00", f"{clock.today() + timedelta(days=10)}T19:00")
    assert workout(tb)["id"] != ev["id"] and db.get_event(ev["id"])
    google.items[ev["id"]]["status"] = "cancelled"
    tb.call("calendar", "list_events", start=str(clock.today()), end=str(clock.today() + timedelta(days=12)))
    assert db.get_event(ev["id"]) is None


def test_undo_restores_an_event_deleted_from_google(google, tb, llm):
    """Koçun eklediği seans geri alınınca Google'dan da silinir; aynı numara yeniden yazılabilir (409)."""
    demo_data.load("dusuk_gun", toolbox=tb, llm=llm)
    connect()
    ids = head_coach.morning(clock.today(), tb, llm, force=True)["action_ids"]
    added = next(a["payload"]["event"]["id"] for a in map(db.get_action, ids) if a["action_type"] == "create_event")
    assert google.items[added]["status"] == "confirmed"
    assert actions.undo(ids[0], "saat_uymuyor", toolbox=tb, llm=llm)["ok"]
    assert google.items[added]["status"] == "cancelled" and db.get_event(added) is None
    google_api.insert_event(google, {"id": added, "title": "Yeniden", "start": "2026-12-25T10:00", "end": "2026-12-25T11:00"})
    assert google.items[added]["status"] == "confirmed"


def test_users_own_google_events_are_seen_and_only_the_changed_field_is_written(google, tb):
    connect()
    day = str(clock.today() + timedelta(days=1))
    times = google_api._times({"start": f"{day}T10:00", "end": f"{day}T11:00"})
    google.items["dis"] = {"id": "dis", "status": "confirmed", "summary": "Dişçi", "description": "<b>Kat 3</b>", **times}
    seen = tb.call("calendar", "list_events", start=day, end=day)["events"]
    assert [(e["title"], e["kind"], e["details"]["note"]) for e in seen] == [("Dişçi", "external", "Kat 3")]
    with pytest.raises(Exception, match="oluşturmadı"):                # ajanlar dokunamaz
        tb.call("calendar", "delete_event", event_id="dis")
    calendar.get_calendar().update_event("dis", start=f"{day}T12:00", end=f"{day}T13:00")
    assert google.items["dis"]["start"]["dateTime"].startswith(f"{day}T12:00")
    assert google.items["dis"]["description"] == "<b>Kat 3</b>" and "extendedProperties" not in google.items["dis"]


def test_without_internet_the_calendar_still_opens_and_nothing_is_half_done(google, tb, llm):
    demo_data.load("normal", toolbox=tb, llm=llm)
    connect()
    ev = workout(tb)
    google.down = True
    assert workout(tb) == ev
    with pytest.raises(Exception, match="internet yok"):
        tb.call("calendar", "move_event", event_id=ev["id"], new_start=ev["start"][:11] + "20:00", new_end=ev["start"][:11] + "21:00")
    assert db.get_event(ev["id"])["start"] == ev["start"]


def test_expired_permission_keeps_the_plan_in_wellcrew(google, tb, llm):
    demo_data.load("normal", toolbox=tb, llm=llm)
    connect()
    path = google_api.user_token_file()
    path.write_text(json.dumps({**json.loads(path.read_text()), "expired": True}))
    assert google_api.state() == "expired" and calendar.get_calendar().name == "local"
    ev = workout(tb)
    tb.call("calendar", "move_event", event_id=ev["id"], new_start=ev["start"][:11] + "20:00", new_end=ev["start"][:11] + "21:00")
    connect()                                                          # yeniden bağlanınca Google yeni saati alır
    assert google_api.state() == "on" and google.items[ev["id"]]["start"]["dateTime"][11:16] == "20:00"


def test_sample_data_and_own_plan_never_mix_in_google(google, tb):
    """Örnek veri açılınca Google'da onun planı, kapanınca yine kullanıcının kendi planı durur."""
    tomorrow = clock.today() + timedelta(days=1)
    make = lambda title: tb.call("calendar", "create_event", title=title, start=f"{tomorrow}T18:00",        # noqa: E731
                                 end=f"{tomorrow}T19:00")["event"]
    connect()
    make("Kendi antrenmanım")
    home = config.user_dir()
    sample.leave_google(since=str(clock.today()))
    (home / "ornek").mkdir()
    with config.as_user(home / "ornek"):
        db.init_db()
        db.set_setting("sample", True)
        assert google_api.state() == "on"                              # izin kendi klasöründen okunur
        make("Örnek antrenman")
        assert google.titles() == {"Örnek antrenman"}
        sample.close()
    assert google.titles() == {"Kendi antrenmanım"} and not (home / "ornek").exists()
