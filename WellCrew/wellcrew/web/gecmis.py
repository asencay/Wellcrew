"""Ayarlar > Hesap > Apple Sağlık > "Geçmiş veriler": iPhone'un Sağlık uygulamasından dışa aktarılan dosyayı
(zip ya da xml) sitede yükler. Telefondan da bilgisayardan da çalışır; iCloud ya da başka bir uygulama gerekmez.
Aynı düğme örnek veri dosyasını da (json, services/sample.py) kabul eder.

iPhone'da: Sağlık > sağ üstte profil resmi > "Tüm Sağlık Verilerini Dışa Aktar". Oluşan dosyanın adı Türkçe
telefonda "dışa aktarılan.zip" olur.

Akış: dosya kullanıcının kendi klasörüne geçici olarak yazılır, arka planda okunur (apple_health.import_file: son
120 günün günlük özetleri ve antrenmanlar) ve okununca hemen silinir. Rotalar (konum) ve EKG dosyaları okunmaz.
Büyük dosyanın okunması yarım dakika sürebilir; sayfa durumu GET ile sorar. Aynı anda tek dosya okunur (küçük
sunucunun belleği ve işlemcisi yetsin diye); sıradaki bekler.
"""
import secrets
import threading
import time
import traceback
import zipfile
from contextlib import nullcontext
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from starlette.requests import ClientDisconnect

from .. import clock, config, db
from ..integrations import apple_health
from ..llm import get_llm
from ..services import sample

router = APIRouter()
MAX_UPLOAD = 1024 ** 3            # bayt (1 GB). Telefonun zip'i genelde 10-100 MB olur.
DAYS = 120                        # son kaç günün verisi alınır
PREFIX = "saglik-yukleme-"        # geçici dosyaların adı
SETTING = "health_export_last"    # son yüklemenin sonucu (kullanıcının veritabanında)
NOT_HEALTH = ("Bu bir Apple Sağlık dosyası değil. iPhone'da Sağlık > profil resmi > Tüm Sağlık Verilerini Dışa "
              "Aktar ile oluşan zip dosyasını seç.")
_jobs: dict = {}                  # kullanıcı klasörü -> {"state": "sirada" | "okuyor", "records": okunan kayıt}
_jobs_lock = threading.Lock()
_one = threading.Lock()           # aynı anda tek dosya okunur


def _key() -> str:
    return str(config.user_dir() or "")


def _folder() -> Path:
    """Geçici dosyanın yazılacağı yer: kullanıcının klasörü (giriş kapalıyken data/)."""
    folder = config.user_dir() or config.DATA_DIR
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _set(key: str, **values):
    with _jobs_lock:
        if key in _jobs:
            _jobs[key].update(values)


def _clean_old(folder: Path):
    """Sunucu okuma sırasında kapanırsa geçici dosya kalabilir; bir saatten eskiyse silinir."""
    for p in folder.glob(PREFIX + "*"):
        try:
            if time.time() - p.stat().st_mtime > 3600:
                p.unlink()
        except OSError:
            pass


def view() -> dict:
    """Hesap bölümündeki "Geçmiş veriler" satırı: okunuyor mu, en son ne yüklendi, örnek veri mi açık."""
    if db.get_setting("sample"):
        return {"state": "ornek"}
    with _jobs_lock:
        job = dict(_jobs.get(_key()) or {})
    if job:
        return {"state": job["state"], "records": job.get("records", 0)}
    last = db.get_setting(SETTING) or {}
    return last if last.get("state") in ("bitti", "hata") else {"state": "yok"}


def _kind(path: Path) -> str | None:
    """Dosyanın başına bakıp zip mi, xml mi, örnek veri (json) mi olduğunu söyler (adına güvenilmez)."""
    with open(path, "rb") as f:
        head = f.read(64)
    if head.startswith(b"PK\x03\x04"):
        return ".zip"
    start = head.lstrip(b"\xef\xbb\xbf \t\r\n")
    return ".xml" if start.startswith(b"<") else ".json" if start.startswith(b"{") else None


def _check(path: Path) -> Path:
    """Dosyayı hemen denetler; hatalıysa kullanıcıya beklemeden söylenir. Doğru uzantılı yolu döndürür."""
    kind = _kind(path)
    if kind is None:
        raise apple_health.ExportError(NOT_HEALTH)
    if kind == ".zip":
        try:
            with zipfile.ZipFile(path) as z:
                apple_health.export_entry(z)
        except zipfile.BadZipFile as e:
            raise apple_health.ExportError("Zip dosyası bozuk ya da yarım inmiş. Dışa aktarmayı yeniden yap.") from e
    if kind == ".json":
        if config.user_dir() is None:
            raise apple_health.ExportError("Bu dosya yalnız Google ile girilen bir hesaba yüklenir.")
        try:
            sample.read(path, clock.today())
        except (ValueError, KeyError, TypeError) as e:
            raise apple_health.ExportError(NOT_HEALTH) from e
    return path.rename(path.with_suffix(kind))


def _work(key: str, folder: Path | None, path: Path):
    """Arka planda: dosyayı okur, veritabanına yazar, dosyayı siler. Yeni iş parçacığı isteğin kullanıcısını
    bilmez; o yüzden kullanıcı klasörü açıkça verilir (config.as_user)."""
    with config.as_user(folder) if folder else nullcontext():
        result = None
        try:
            with _one:
                _set(key, state="okuyor")
                if path.suffix == ".json":
                    sample.load(folder, path, get_llm())
                else:
                    r = apple_health.import_file(path, days=DAYS, progress=lambda n: _set(key, records=n))
                    result = {"state": "bitti", "at": db.now(), "days": r["days"], "first": r["first"],
                              "last": r["last"], "workouts": r["workouts"]}
        except apple_health.ExportError as e:
            result = {"state": "hata", "at": db.now(), "text": str(e)}
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            result = {"state": "hata", "at": db.now(), "text": "Dosya okunurken bir sorun çıktı. Yeniden dene."}
        finally:
            path.unlink(missing_ok=True)
        try:
            if result:
                db.set_setting(SETTING, result)
        finally:
            with _jobs_lock:
                _jobs.pop(key, None)


@router.get("/api/hesap/saglik-dosyasi")
def api_history_state():
    return view()


@router.post("/api/hesap/ornek-kapat")
def api_sample_off():
    """Örnek veriyi kapatır; site yine kullanıcının kendi verisini gösterir."""
    sample.close()
    return {"next": "/"}


@router.post("/api/hesap/saglik-dosyasi")
async def api_history_upload(request: Request):
    """Dosyanın kendisi isteğin gövdesinde gelir (application/octet-stream); sayfa yükleme yüzdesini gösterir."""
    size = request.headers.get("content-length")
    if size and size.isdigit() and int(size) > MAX_UPLOAD:
        raise HTTPException(413, "Dosya çok büyük (1 GB'tan fazla).")
    if await run_in_threadpool(db.demo_mode):
        raise HTTPException(409, "Önce yüklediğin dosyayı kaldır, sonra yenisini yükle.")
    key, user_folder = _key(), config.user_dir()
    with _jobs_lock:
        if key in _jobs:
            raise HTTPException(409, "Önceki dosya hâlâ okunuyor. Bitince yeniden dene.")
        _jobs[key] = {"state": "yukleniyor", "records": 0}
    folder = await run_in_threadpool(_folder)
    part = folder / f"{PREFIX}{secrets.token_hex(6)}.part"
    started = False
    try:
        await run_in_threadpool(_clean_old, folder)
        total = 0
        with open(part, "wb") as f:
            async for chunk in request.stream():
                total += len(chunk)
                if total > MAX_UPLOAD:
                    raise HTTPException(413, "Dosya çok büyük (1 GB'tan fazla).")
                f.write(chunk)
        if total == 0:
            raise HTTPException(400, "Dosya boş geldi. Yeniden seç.")
        try:
            path = await run_in_threadpool(_check, part)
        except apple_health.ExportError as e:
            raise HTTPException(422, str(e)) from e
        _set(key, state="sirada")
        threading.Thread(target=_work, args=(key, user_folder, path), name="saglik-dosyasi", daemon=True).start()
        started = True
        return JSONResponse(view(), status_code=202)
    except ClientDisconnect:
        return JSONResponse({"detail": "Yükleme yarıda kaldı."}, status_code=400)
    finally:
        if not started:
            part.unlink(missing_ok=True)
            with _jobs_lock:
                _jobs.pop(key, None)
