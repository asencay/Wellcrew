"""Google Calendar ve Google Tasks bağlantısı (API).

Kurulum (bir kez): Google Cloud Console'da "Masaüstü uygulaması" OAuth istemcisi oluşturup
indirilen dosyayı credentials/credentials.json olarak kaydet. İlk bağlanmada tarayıcı açılır,
izin verince credentials/token.json oluşur. Ayrıntılar: README.md, "Google bağlantısı".

İzinler (scopes): sadece takvim etkinlikleri ve yapılacaklar listeleri.
"""
import json
from datetime import datetime
from zoneinfo import ZoneInfo

from .. import config

SCOPES = ["https://www.googleapis.com/auth/calendar.events",
          "https://www.googleapis.com/auth/tasks"]
TZ = "Europe/Istanbul"
CLIENT_FILE = config.CREDENTIALS_DIR / "credentials.json"
TOKEN_FILE = config.CREDENTIALS_DIR / "token.json"


def has_client_file() -> bool:
    return CLIENT_FILE.exists()


def credentials(interactive=False):
    """Kayıtlı izni yükler; süresi dolmuşsa yeniler. interactive=True ise tarayıcıda izin ister."""
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow

    creds = None
    if TOKEN_FILE.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)
    if creds and creds.valid:
        return creds
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
    elif interactive:
        if not CLIENT_FILE.exists():
            raise FileNotFoundError(f"{CLIENT_FILE} bulunamadı. README'deki Google adımlarını izle.")
        flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_FILE), SCOPES)
        creds = flow.run_local_server(port=0)
    else:
        raise PermissionError("Google'a bağlı değilsin. Ayarlar sekmesinden 'Google'a bağlan' düğmesine bas.")
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_FILE.write_text(creds.to_json())
    return creds


def is_connected() -> bool:
    try:
        credentials()
        return True
    except Exception:
        return False


def calendar_service():
    from googleapiclient.discovery import build
    return build("calendar", "v3", credentials=credentials(), cache_discovery=False)


def tasks_service():
    from googleapiclient.discovery import build
    return build("tasks", "v1", credentials=credentials(), cache_discovery=False)


# --- takvim ------------------------------------------------------------------------------

def _to_rfc3339(local_ts: str) -> str:
    dt = datetime.fromisoformat(local_ts).replace(tzinfo=ZoneInfo(TZ))
    return dt.isoformat()


def _to_local(value: dict):
    if "dateTime" not in value:
        return None                      # tüm gün süren etkinlik
    dt = datetime.fromisoformat(value["dateTime"].replace("Z", "+00:00")).astimezone(ZoneInfo(TZ))
    return dt.strftime("%Y-%m-%dT%H:%M")


def list_events(service, start: str, end: str) -> list[dict]:
    out, page = [], None
    while True:
        r = service.events().list(calendarId="primary", timeMin=_to_rfc3339(start), timeMax=_to_rfc3339(end),
                                  singleEvents=True, orderBy="startTime", pageToken=page).execute()
        for it in r.get("items", []):
            s, e = _to_local(it["start"]), _to_local(it["end"])
            if s and e and it.get("status") != "cancelled":
                out.append({"id": it["id"], "title": it.get("summary", "(başlıksız)"), "start": s, "end": e})
        page = r.get("nextPageToken")
        if not page:
            return out


def _body(ev: dict) -> dict:
    details = ev.get("details") or {}
    lines = [f"- {x['name']}: {x.get('sets')}x{x.get('reps')}" + (f" @ {x['weight_kg']} kg" if x.get("weight_kg") else "")
             for x in details.get("exercises", [])]
    description = "WellCrew tarafından oluşturuldu. Geri almak için WellCrew > Koçun yaptıkları.\n" + "\n".join(lines)
    return {"summary": ev["title"], "description": description,
            "start": {"dateTime": _to_rfc3339(ev["start"]), "timeZone": TZ},
            "end": {"dateTime": _to_rfc3339(ev["end"]), "timeZone": TZ},
            "extendedProperties": {"private": {"wellcrew": "1", "kind": ev.get("kind", ""),
                                               "intensity": ev.get("intensity") or ""}}}


def insert_event(service, ev: dict):
    service.events().insert(calendarId="primary", body={"id": ev["id"], **_body(ev)}).execute()


def patch_event(service, ev: dict):
    service.events().patch(calendarId="primary", eventId=ev["id"], body=_body(ev)).execute()


def delete_event(service, event_id: str):
    service.events().delete(calendarId="primary", eventId=event_id).execute()


# --- yapılacaklar (Google Tasks) ----------------------------------------------------------

def find_or_create_tasklist(service, title: str) -> str:
    for tl in service.tasklists().list(maxResults=100).execute().get("items", []):
        if tl["title"] == title:
            return tl["id"]
    return service.tasklists().insert(body={"title": title}).execute()["id"]


def insert_task(service, list_id: str, title: str, notes: str = "") -> str:
    return service.tasks().insert(tasklist=list_id, body={"title": title, "notes": notes}).execute()["id"]


def delete_task(service, list_id: str, task_id: str):
    service.tasks().delete(tasklist=list_id, task=task_id).execute()


def save_client_file(content: bytes):
    """Arayüzden yüklenen credentials.json dosyasını kaydeder (önce JSON olduğunu kontrol eder)."""
    data = json.loads(content)
    if "installed" not in data:
        raise ValueError("Bu dosya 'Masaüstü uygulaması' türünde bir OAuth istemcisi değil.")
    CLIENT_FILE.parent.mkdir(parents=True, exist_ok=True)
    CLIENT_FILE.write_bytes(content)
