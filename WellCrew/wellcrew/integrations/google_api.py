"""Google Calendar ve Google Tasks bağlantısı (API).

Her kullanıcı Ayarlar > Hesap'tan kendi Google Takvim'ini bağlar (web/auth.py). İzin anahtarı o kullanıcının
klasöründe durur (google_token.json, yalnız sunucunun okuyabileceği izinle). İstemci kimliği ve gizli anahtarı
.env'de durur, kullanıcı klasörlerinde değil.

İzinler (scopes): sadece takvim etkinlikleri ve yapılacaklar listeleri.
"""
import html
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .. import config

SCOPES = ["https://www.googleapis.com/auth/calendar.events",
          "https://www.googleapis.com/auth/tasks"]
TZ = "Europe/Istanbul"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
USER_TOKEN = "google_token.json"
RECONNECT = "Google Takvim izni yenilenmeli. Ayarlar > Hesap'tan yeniden bağlan."
RETRIES = 2                 # Google "meşgul" derse kaç kez yeniden denenir
OURS = "WellCrew koçunun planı"       # koçun etkinliklerinin açıklaması bu satırla başlar; üstündeki yazı kullanıcının notudur


def user_token_file(folder=None) -> Path | None:
    """Kullanıcının izin dosyası; giriş kapalıyken (tek kullanıcı) None. Dosya hep kullanıcının kendi klasöründedir:
    örnek veri açıkken de (data/users/3/ornek, services/sample.py) bir üstteki klasörden okunur."""
    folder = folder if folder is not None else config.user_dir()
    if folder is None:
        return None
    folder = Path(folder)
    return (folder.parent if folder.name == "ornek" else folder) / USER_TOKEN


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


def state() -> str:
    """Kullanıcının Google bağlantısı: 'off' (bağlı değil), 'on', 'expired' (izin bitti, yeniden bağlanmalı)."""
    path = user_token_file()
    if path is None or not path.exists():
        return "off"
    return "expired" if json.loads(path.read_text(encoding="utf-8")).get("expired") else "on"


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


def credentials():
    """Kullanıcının kayıtlı iznini yükler; süresi dolmuşsa yeniler."""
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    path = user_token_file()
    if path is None or not path.exists():
        raise PermissionError("Google Takvim bağlı değil. Ayarlar > Hesap'tan bağlayabilirsin.")
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("expired"):
        raise PermissionError(RECONNECT)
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
        _write_private(path, {**data, "expired": True})
        raise PermissionError(RECONNECT) from e
    _write_private(path, {**data, "token": creds.token,
                          "expiry": creds.expiry.isoformat(timespec="seconds") if creds.expiry else None})
    return creds


def calendar_service():
    from googleapiclient.discovery import build
    return build("calendar", "v3", credentials=credentials(), cache_discovery=False)


def tasks_service():
    from googleapiclient.discovery import build
    return build("tasks", "v1", credentials=credentials(), cache_discovery=False)


def _status(error: Exception) -> int:
    """Google'ın hata kodu: 404 ve 410 etkinliğin olmadığını, 409 aynı numaranın kullanıldığını söyler."""
    return int(getattr(getattr(error, "resp", None), "status", 0))


def _run(request, gone_ok: bool = False):
    """İsteği gönderir. gone_ok: etkinlik Google'da yoksa hata yerine None döner."""
    from googleapiclient.errors import HttpError
    try:
        return request.execute(num_retries=RETRIES)
    except HttpError as e:
        if gone_ok and _status(e) in (404, 410):
            return None
        raise


# --- takvim ------------------------------------------------------------------------------

def _to_rfc3339(local_ts: str) -> str:
    dt = datetime.fromisoformat(local_ts).replace(tzinfo=ZoneInfo(TZ))
    return dt.isoformat()


def _to_local(value: dict):
    if "dateTime" not in value:
        return None                      # tüm gün süren etkinlik
    dt = datetime.fromisoformat(value["dateTime"].replace("Z", "+00:00")).astimezone(ZoneInfo(TZ))
    return dt.strftime("%Y-%m-%dT%H:%M")


def _event(item: dict) -> dict | None:
    """Google'ın etkinliğinden kullandıklarımız. Silinmiş ya da tüm gün süren etkinlik için None."""
    if item.get("status") == "cancelled" or not _to_local(item["start"]):
        return None
    text = re.sub(r"<br\s*/?>|</p>|</li>", "\n", item.get("description") or "")       # Google açıklamayı HTML verebilir
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    return {"id": item["id"], "title": item.get("summary", "(başlıksız)"), "start": _to_local(item["start"]),
            "end": _to_local(item["end"]), "note": text.split(OURS)[0].strip(),
            "ours": "wellcrew" in item.get("extendedProperties", {}).get("private", {})}


def list_events(service, start: str, end: str) -> list[dict]:
    out, page = [], None
    while True:
        r = _run(service.events().list(calendarId="primary", timeMin=_to_rfc3339(start), timeMax=_to_rfc3339(end),
                                       singleEvents=True, orderBy="startTime", pageToken=page))
        out += filter(None, map(_event, r.get("items", [])))
        page = r.get("nextPageToken")
        if not page:
            return out


def get_event(service, event_id: str) -> dict | None:
    item = _run(service.events().get(calendarId="primary", eventId=event_id), gone_ok=True)
    return _event(item) if item else None


def _times(ev: dict) -> dict:
    return {k: {"dateTime": _to_rfc3339(ev[k]), "timeZone": TZ} for k in ("start", "end")}


def _description(ev: dict) -> str:
    """Etkinliğin açıklaması: kullanıcının notu, koçun etkinliğinde altına hareketler."""
    details, lines = ev.get("details") or {}, []
    if ev.get("created_by_agent"):
        lines = [OURS] + [f"- {x['name']}" + (f": {x['sets']}x{x['reps']}" if x.get("sets") else "")
                          + (f", {x['weight_kg']:g} kg" if x.get("weight_kg") else "") for x in details.get("exercises", [])]
    return "\n\n".join(filter(None, [details.get("note", ""), "\n".join(lines)]))


def _body(ev: dict) -> dict:
    return {"summary": ev["title"], "description": _description(ev), **_times(ev),
            "extendedProperties": {"private": {"wellcrew": "1", "kind": ev.get("kind", ""),
                                               "intensity": ev.get("intensity") or ""}}}


def insert_event(service, ev: dict):
    from googleapiclient.errors import HttpError
    try:
        _run(service.events().insert(calendarId="primary", body={"id": ev["id"], **_body(ev)}))
    except HttpError as e:
        if _status(e) != 409:
            raise
        # Bu etkinlik daha önce yazılıp silinmiş: Google silineni saklar, aynı numarayla geri açılır
        _run(service.events().patch(calendarId="primary", eventId=ev["id"], body={"status": "confirmed", **_body(ev)}))


def patch_event(service, ev: dict, fields: dict) -> bool:
    """Değişen alanları yazar. WellCrew'un etkinliği bütünüyle yazılır; kullanıcının Google'daki kendi etkinliğinde
    yalnız değişen alana dokunulur. Etkinlik Google'da silinmişse False döner."""
    new = {**ev, **fields}
    if ev["kind"] != "external":
        body = _body(new)
    else:
        body = {**({"summary": new["title"]} if "title" in fields else {}),
                **({"description": _description(new)} if "details" in fields else {}),
                **(_times(new) if "start" in fields or "end" in fields else {})}
    return _run(service.events().patch(calendarId="primary", eventId=ev["id"], body=body), gone_ok=True) is not None


def delete_event(service, event_id: str):
    _run(service.events().delete(calendarId="primary", eventId=event_id), gone_ok=True)


# --- yapılacaklar (Google Tasks) ----------------------------------------------------------

def find_or_create_tasklist(service, title: str) -> str:
    for tl in _run(service.tasklists().list(maxResults=100)).get("items", []):
        if tl["title"] == title:
            return tl["id"]
    return _run(service.tasklists().insert(body={"title": title}))["id"]


def insert_task(service, list_id: str, title: str, notes: str = "") -> str:
    return _run(service.tasks().insert(tasklist=list_id, body={"title": title, "notes": notes}))["id"]


def delete_task(service, list_id: str, task_id: str):
    _run(service.tasks().delete(tasklist=list_id, task=task_id), gone_ok=True)
