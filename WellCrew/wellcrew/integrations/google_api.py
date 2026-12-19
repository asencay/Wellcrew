"""Google Calendar ve Google Tasks bağlantısı (API).

İki çalışma şekli var:
- Tek kullanıcı (Streamlit ve giriş kapalı web): Google Cloud Console'da "Masaüstü uygulaması" OAuth istemcisi
  oluşturup indirilen dosyayı credentials/credentials.json olarak kaydet. İlk bağlanmada tarayıcı açılır, izin
  verince credentials/token.json oluşur. Ayrıntılar: README.md, "Google bağlantısı".
- Birden çok kullanıcı (giriş açık web, WELLCREW_AUTH=google): her kullanıcı Ayarlar > Hesap'tan kendi Google
  Takvim'ini bağlar (web/auth.py). İzin anahtarı o kullanıcının klasöründe durur (google_token.json, yalnız
  sunucunun okuyabileceği izinle). İstemci kimliği ve gizli anahtarı .env'de durur, kullanıcı klasörlerinde değil.

İzinler (scopes): sadece takvim etkinlikleri ve yapılacaklar listeleri.
"""
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .. import config

SCOPES = ["https://www.googleapis.com/auth/calendar.events",
          "https://www.googleapis.com/auth/tasks"]
TZ = "Europe/Istanbul"
CLIENT_FILE = config.CREDENTIALS_DIR / "credentials.json"
TOKEN_FILE = config.CREDENTIALS_DIR / "token.json"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
USER_TOKEN = "google_token.json"


def has_client_file() -> bool:
    return CLIENT_FILE.exists()


# --- birden çok kullanıcı: kişiye özel izin anahtarı -----------------------------------------------------

def user_token_file(folder=None) -> Path | None:
    """Kullanıcının izin dosyası; tek kullanıcılı çalışmada None."""
    folder = folder if folder is not None else config.user_dir()
    return Path(folder) / USER_TOKEN if folder is not None else None


def _write_private(path: Path, data: dict):
    """Dosyayı yalnız sunucunun okuyabileceği izinle (600) yazar."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def save_web_tokens(folder, tokens: dict) -> list[str]:
    """Google'ın token adresinden dönen cevabı kullanıcının klasörüne kaydeder; verilen izinleri döndürür.
    Google yenileme anahtarını (refresh_token) yalnız ilk izinde verir; gelmezse eskisi korunur."""
    path = user_token_file(folder)
    old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    refresh = tokens.get("refresh_token") or old.get("refresh_token")
    if not refresh:
        raise PermissionError("Google kalıcı izin vermedi. Ayarlar > Hesap'tan yeniden bağlan.")
    scopes = (tokens.get("scope") or "").split() or old.get("scopes", [])
    expiry = datetime.now(timezone.utc) + timedelta(seconds=int(tokens.get("expires_in", 3600)) - 60)
    _write_private(path, {"refresh_token": refresh, "token": tokens.get("access_token"),
                          "expiry": expiry.replace(tzinfo=None).isoformat(timespec="seconds"), "scopes": scopes})
    return scopes


def user_connected(folder=None) -> bool:
    path = user_token_file(folder)
    return path is not None and path.exists()


def forget_user_token(folder=None, revoke=True):
    """Kullanıcının Google bağlantısını keser: izni Google'da da geri alır (olmazsa yine de dosyayı siler)."""
    path = user_token_file(folder)
    if path is None or not path.exists():
        return
    if revoke:
        try:
            import requests
            token = json.loads(path.read_text(encoding="utf-8")).get("refresh_token")
            if token:
                requests.post(REVOKE_URL, data={"token": token}, timeout=10)
        except Exception:  # noqa: BLE001 - Google'a ulaşılamasa da bağlantı bu tarafta kesilir
            pass
    path.unlink(missing_ok=True)


def _user_credentials(path: Path):
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    if not path.exists():
        raise PermissionError("Google Takvim bağlı değil. Ayarlar > Hesap'tan bağlayabilirsin.")
    data = json.loads(path.read_text(encoding="utf-8"))
    creds = Credentials(token=data.get("token"), refresh_token=data.get("refresh_token"), token_uri=TOKEN_URL,
                        client_id=config.GOOGLE_CLIENT_ID, client_secret=config.GOOGLE_CLIENT_SECRET,
                        scopes=data.get("scopes") or SCOPES,
                        expiry=datetime.fromisoformat(data["expiry"]) if data.get("expiry") else None)
    if creds.valid:
        return creds
    try:
        creds.refresh(Request())
    except RefreshError as e:
        # İzin geri alınmış ya da süresi dolmuş (Google "Testing" modunda 7 günde bir): kullanıcı yeniden bağlamalı
        from .. import db
        db.set_setting("google_reconnect", True)
        raise PermissionError("Google Takvim izni yenilenmeli. Ayarlar > Hesap'tan yeniden bağlan.") from e
    _write_private(path, {**data, "token": creds.token,
                          "expiry": creds.expiry.isoformat(timespec="seconds") if creds.expiry else None})
    return creds


def credentials(interactive=False):
    """Kayıtlı izni yükler; süresi dolmuşsa yeniler. interactive=True ise tarayıcıda izin ister."""
    path = user_token_file()
    if path is not None:              # giriş açık web: bu kullanıcının kendi izni
        return _user_credentials(path)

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
