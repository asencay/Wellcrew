"""Takvim MCP sunucusu: takvim etkinlikleri ve yapılacaklar listesi (alışveriş listesi).

Arka uç ayarlardan seçilir: yerel takvim ya da Google Calendar + Google Tasks.
Çalıştırma: python -m wellcrew.mcp_servers.calendar_server

Güvenlik kuralı sunucunun içinde: ajanlar SADECE kendi oluşturdukları etkinlikleri
taşıyabilir, değiştirebilir ya da silebilir. Kullanıcının kendi etkinliklerine dokunulamaz.
"""
from datetime import date

from mcp.server.fastmcp import FastMCP

from wellcrew.mcp_servers import per_user, setup_process
from wellcrew.services import calendar

mcp = FastMCP("wellcrew-calendar", log_level="WARNING")
TOOLS = {}


def tool(fn):
    TOOLS[fn.__name__] = fn
    mcp.tool()(per_user(fn))          # MCP üzerinden gelen çağrı, _meta'daki kullanıcının veritabanında çalışır
    return fn


def _own_event(cal, event_id):
    ev = cal.get_event(event_id)
    if not ev:
        raise ValueError(f"Etkinlik bulunamadı: {event_id}")
    if not ev["created_by_agent"]:
        raise ValueError("Bu etkinliği WellCrew oluşturmadı; ajanlar ona dokunamaz.")
    return ev


@tool
def list_events(start: str, end: str) -> dict:
    """Tarih aralığındaki bütün etkinlikler (kullanıcının kendi etkinlikleri dahil). YYYY-MM-DD ya da YYYY-MM-DDTHH:MM."""
    return {"events": calendar.get_calendar().list_events(start, end)}


@tool
def free_slots(day: str, minutes: int, earliest_hour: int | None = None, latest_start_hour: int | None = None,
               avoid_slots: list[str] | None = None, preferred_hour: int | None = None, skip_event: str = "") -> dict:
    """O gün verilen süre kadar boş olan başlangıç saatleri, tercih edilen saate yakın olan önce. skip_event: yeri boş
    sayılacak etkinlik (saati değişecek olan)."""
    events = [e for e in calendar.get_calendar().list_events(day, day) if e["id"] != skip_event]
    slots = calendar.free_slots(date.fromisoformat(day), minutes, events, earliest_hour, latest_start_hour,
                                avoid_slots or (), preferred_hour)
    return {"slots": slots}


@tool
def create_event(title: str, start: str, end: str, kind: str = "training", intensity: str = "normal",
                 details: dict | None = None) -> dict:
    """Takvime WellCrew etkinliği ekler. kind: training, cardio, light, mealprep."""
    ev = {"id": calendar.new_id(), "title": title, "start": start, "end": end, "kind": kind,
          "intensity": intensity, "created_by_agent": True, "details": details or {}}
    return {"event": calendar.get_calendar().create_event(ev)}


@tool
def move_event(event_id: str, new_start: str, new_end: str) -> dict:
    """WellCrew'un oluşturduğu bir etkinliği başka bir saate taşır."""
    cal = calendar.get_calendar()
    _own_event(cal, event_id)
    return {"event": cal.update_event(event_id, start=new_start, end=new_end)}


@tool
def update_event(event_id: str, title: str | None = None, intensity: str | None = None,
                 details: dict | None = None) -> dict:
    """WellCrew'un oluşturduğu bir etkinliğin başlığını, yoğunluğunu ya da ayrıntılarını değiştirir."""
    cal = calendar.get_calendar()
    _own_event(cal, event_id)
    fields = {k: v for k, v in {"title": title, "intensity": intensity, "details": details}.items() if v is not None}
    return {"event": cal.update_event(event_id, **fields)}


@tool
def delete_event(event_id: str) -> dict:
    """WellCrew'un oluşturduğu bir etkinliği siler."""
    cal = calendar.get_calendar()
    _own_event(cal, event_id)
    cal.delete_event(event_id)
    return {"deleted": event_id}


@tool
def create_task_list(list_title: str, items: list[dict], batch_id: str | None = None) -> dict:
    """Yapılacaklar listesine maddeler ekler (ör. alışveriş listesi). items: [{title, notes}]. batch_id: daha önce
    yazılan listeyi yeni maddelere göre günceller."""
    batch_id = batch_id or calendar.new_id()
    calendar.get_calendar().create_tasks(list_title, items, batch_id)
    return {"batch_id": batch_id, "count": len(items)}


@tool
def delete_task_list(batch_id: str) -> dict:
    """create_task_list ile eklenen maddeleri siler."""
    calendar.get_calendar().delete_tasks(batch_id)
    return {"deleted": batch_id}


def main():
    setup_process()
    mcp.run()


if __name__ == "__main__":
    main()
