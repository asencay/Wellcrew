"""Hesaplar (web sürümü): kullanıcılar, davetliler, oturumlar ve telefonun veri gönderdiği gizli adresler.

Her kullanıcının sağlık verisi kendi klasöründe, kendi veritabanında durur (data/users/<numara>/wellcrew.db).
Bu modülün veritabanı (data/accounts.db) yalnız kimin kim olduğunu tutar. Parola yok: giriş Google ile yapılır.

- Davet: deneme sürümünde yalnız davet edilen Gmail adresleri hesap açabilir (yönetici her zaman davetli).
- Oturum: girişten sonra tarayıcıya rastgele bir anahtar (çerez) verilir; veritabanında anahtarın kendisi değil,
  özeti (SHA-256) durur. Veritabanı ele geçse bile oturum çalınamaz.
- Telefon anahtarı: Apple Sağlık kestirmesi veriyi /api/saglik/<anahtar> adresine gönderir. Anahtar kişiye özel ve
  tahmin edilemez; kullanıcı Ayarlar'dan yenileyebilir (eski adres o an çalışmaz olur).
"""
import hashlib
import re
import secrets
import shutil
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

from . import config, db

CONSENT_VERSION = "2026-12-16"      # aydınlatma ve açık rıza metinlerinin sürümü; metin değişirse yeniden onay istenir
CONSENT_DATE = "16 Aralık 2026"     # aynı sürüm, /yasal sayfasında görünen hâli
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL UNIQUE,
    google_sub TEXT UNIQUE,
    name TEXT,
    created_at TEXT NOT NULL,
    last_login TEXT,
    consent_at TEXT,
    consent_version TEXT,
    phone_token TEXT UNIQUE
);
CREATE TABLE IF NOT EXISTS invites (
    email TEXT PRIMARY KEY,
    added_at TEXT NOT NULL,
    added_by TEXT
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pending (
    kind TEXT NOT NULL,
    token_hash TEXT PRIMARY KEY,
    data TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS site (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


class AccountError(ValueError):
    """Kullanıcıya gösterilebilecek, Türkçe bir hesap hatası."""


def _now() -> datetime:
    return datetime.now().replace(microsecond=0)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


@contextmanager
def connect():
    path = config.accounts_db()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init():
    with connect() as c:
        c.executescript(SCHEMA)


def norm_email(email: str) -> str:
    email = (email or "").strip().lower()
    if not EMAIL_RE.match(email) or len(email) > 254:
        raise AccountError("Geçerli bir e-posta adresi yaz.")
    return email


# --- davetliler ----------------------------------------------------------------------------------------

def invites() -> list[str]:
    with connect() as c:
        return [r["email"] for r in c.execute("SELECT email FROM invites ORDER BY added_at, email")]


def is_invited(email: str) -> bool:
    email = (email or "").strip().lower()
    if config.ADMIN_EMAIL and email == config.ADMIN_EMAIL:
        return True
    with connect() as c:
        return c.execute("SELECT 1 FROM invites WHERE email=?", (email,)).fetchone() is not None


def invite(email: str, by: str = "") -> str:
    email = norm_email(email)
    with connect() as c:
        taken = c.execute("SELECT COUNT(*) FROM invites").fetchone()[0]
        if not c.execute("SELECT 1 FROM invites WHERE email=?", (email,)).fetchone():
            if taken + 1 >= config.MAX_USERS:        # yönetici de bir kullanıcı
                raise AccountError(f"Deneme sürümünde en çok {config.MAX_USERS - 1} kişi davet edilebilir.")
            c.execute("INSERT INTO invites (email, added_at, added_by) VALUES (?, ?, ?)",
                      (email, _now().isoformat(), by))
    return email


def uninvite(email: str):
    """Daveti geri alır. O adresle açılmış hesap varsa durur; silmek için delete_user."""
    with connect() as c:
        c.execute("DELETE FROM invites WHERE email=?", ((email or "").strip().lower(),))


# --- kullanıcılar --------------------------------------------------------------------------------------

def _user(row) -> dict | None:
    if row is None:
        return None
    u = dict(row)
    u["admin"] = bool(config.ADMIN_EMAIL) and u["email"] == config.ADMIN_EMAIL
    return u


def get_user(user_id: int) -> dict | None:
    with connect() as c:
        return _user(c.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone())


def find_user(email: str = "", sub: str = "") -> dict | None:
    """Google hesabının değişmez numarasıyla (sub), yoksa e-postayla bulur."""
    with connect() as c:
        row = c.execute("SELECT * FROM users WHERE google_sub=?", (sub,)).fetchone() if sub else None
        if row is None and email:
            row = c.execute("SELECT * FROM users WHERE email=?", (email.strip().lower(),)).fetchone()
        return _user(row)


def users() -> list[dict]:
    with connect() as c:
        return [_user(r) for r in c.execute("SELECT * FROM users ORDER BY id")]


def folder(user: dict | int) -> Path:
    """Kullanıcının veri klasörü: data/users/<numara>."""
    uid = user if isinstance(user, int) else user["id"]
    return config.users_dir() / str(int(uid))


def create_user(email: str, sub: str, name: str = "") -> dict:
    """Davetli bir Gmail adresi için hesap açar: kayıt, boş veritabanı ve telefon anahtarı. Açık rıza ayrıca
    give_consent ile kaydedilir (kayıt sayfasında kutular işaretlenince)."""
    email = norm_email(email)
    if not is_invited(email):
        raise AccountError("Bu Gmail adresi davetli değil.")
    if find_user(email, sub):
        raise AccountError("Bu hesap zaten var.")
    with connect() as c:
        if c.execute("SELECT COUNT(*) FROM users").fetchone()[0] >= config.MAX_USERS:
            raise AccountError("Deneme sürümü dolu.")
        cur = c.execute("INSERT INTO users (email, google_sub, name, created_at, phone_token) VALUES (?, ?, ?, ?, ?)",
                        (email, sub or None, (name or "")[:80], _now().isoformat(), secrets.token_urlsafe(24)))
        uid = cur.lastrowid
    home = folder(uid)
    home.mkdir(parents=True, exist_ok=True)
    with config.as_user(home):
        db.init_db()
    return get_user(uid)


def update_login(user_id: int, name: str = "", sub: str = ""):
    with connect() as c:
        c.execute("UPDATE users SET last_login=?, name=COALESCE(NULLIF(?, ''), name), "
                  "google_sub=COALESCE(google_sub, NULLIF(?, '')) WHERE id=?",
                  (_now().isoformat(), (name or "")[:80], sub or "", user_id))


def give_consent(user_id: int, version: str = CONSENT_VERSION):
    with connect() as c:
        c.execute("UPDATE users SET consent_at=?, consent_version=? WHERE id=?", (_now().isoformat(), version, user_id))


def needs_consent(user: dict) -> bool:
    return user.get("consent_version") != CONSENT_VERSION


def delete_user(user_id: int):
    """Hesabı ve kullanıcının bütün verisini siler (oturumlar, klasör, veritabanı). Geri alınamaz."""
    user = get_user(user_id)
    if user is None:
        return
    with connect() as c:
        c.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
        c.execute("DELETE FROM users WHERE id=?", (user_id,))
    shutil.rmtree(folder(user_id), ignore_errors=True)


# --- oturumlar -----------------------------------------------------------------------------------------

def new_session(user_id: int) -> str:
    """Yeni oturum açar; tarayıcıya verilecek anahtarı döndürür (veritabanında yalnız özeti durur)."""
    token = secrets.token_urlsafe(32)
    now = _now()
    with connect() as c:
        c.execute("DELETE FROM sessions WHERE expires_at < ?", (now.isoformat(),))
        c.execute("INSERT INTO sessions (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                  (_hash(token), user_id, now.isoformat(), (now + timedelta(days=config.SESSION_DAYS)).isoformat()))
    return token


def session_user(token: str | None) -> dict | None:
    if not token or len(token) > 200:
        return None
    with connect() as c:
        row = c.execute("SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id "
                        "WHERE s.token_hash=? AND s.expires_at > ?", (_hash(token), _now().isoformat())).fetchone()
    return _user(row)


def end_session(token: str | None):
    if token:
        with connect() as c:
            c.execute("DELETE FROM sessions WHERE token_hash=?", (_hash(token),))


# --- telefon anahtarı ----------------------------------------------------------------------------------

def user_by_phone_token(token: str) -> dict | None:
    if not token or len(token) > 100:
        return None
    with connect() as c:
        return _user(c.execute("SELECT * FROM users WHERE phone_token=?", (token,)).fetchone())


def new_phone_token(user_id: int) -> str:
    token = secrets.token_urlsafe(24)
    with connect() as c:
        c.execute("UPDATE users SET phone_token=? WHERE id=?", (token, user_id))
    return token


# --- sitenin herkes için ortak ayarları (örneğin yöneticinin paylaştığı kestirme bağlantısı) ----------------

def site_get(key: str, default: str = "") -> str:
    with connect() as c:
        row = c.execute("SELECT value FROM site WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def site_set(key: str, value: str):
    with connect() as c:
        if value:
            c.execute("INSERT INTO site (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                      (key, value))
        else:
            c.execute("DELETE FROM site WHERE key=?", (key,))


# --- kısa ömürlü kayıtlar (Google girişi sırasında) ----------------------------------------------------

def put_pending(kind: str, data: str, minutes: int = 15) -> str:
    """Google'a gidip dönene kadar (ya da kayıt sayfası onaylanana kadar) saklanan kısa ömürlü bilgi."""
    token = secrets.token_urlsafe(32)
    now = _now()
    with connect() as c:
        c.execute("DELETE FROM pending WHERE created_at < ?", ((now - timedelta(minutes=minutes)).isoformat(),))
        c.execute("INSERT INTO pending (kind, token_hash, data, created_at) VALUES (?, ?, ?, ?)",
                  (kind, _hash(token), data, now.isoformat()))
    return token


def take_pending(kind: str, token: str | None, minutes: int = 15, keep: bool = False) -> str | None:
    """Kaydı bir kez verir ve siler (keep=True ise silmez). Süresi geçmişse None."""
    if not token or len(token) > 200:
        return None
    limit = (_now() - timedelta(minutes=minutes)).isoformat()
    with connect() as c:
        row = c.execute("SELECT data FROM pending WHERE kind=? AND token_hash=? AND created_at >= ?",
                        (kind, _hash(token), limit)).fetchone()
        if row is not None and not keep:
            c.execute("DELETE FROM pending WHERE token_hash=?", (_hash(token),))
    return row["data"] if row else None


# --- sunum için örnek veri -----------------------------------------------------------------------------

def _account(email: str) -> dict:
    """Komut satırındaki hesap: Gmail adresi ya da "yonetici" (.env'deki WELLCREW_ADMIN_EMAIL)."""
    if email in ("yonetici", "yönetici"):
        email = config.ADMIN_EMAIL
    user = find_user(email=email) if email else None
    if user is None:
        raise AccountError("Bu adresle açılmış bir hesap yok. Kişi önce siteye bir kez Google ile girip "
                           "kaydolmalı.")
    return user


def load_demo(email: str, scenario: str = "dusuk_gun") -> dict:
    """Sunum için bir hesaba örnek veri yükler. Hesabın veritabanı önce yedeklenir (klasöründeki yedek/), sonra
    boşaltılıp örnek veriyle doldurulur ve sabah kontrolü çalışır. Örnek veride takvim yereldir: kişinin Google
    Takvim'ine hiçbir şey yazılmaz. Başka hesaplara ve tek kullanıcılı veritabanına dokunulmaz.
    Geri almak için remove_demo (komut: ornek-sil)."""
    from . import scheduler
    from .agents import head_coach
    from .services import demo_data
    from .toolbox import DirectToolbox
    if scenario not in demo_data.SCENARIOS:
        raise AccountError("Senaryo şunlardan biri olmalı: " + ", ".join(demo_data.SCENARIOS))
    user = _account(email)
    with config.as_user(folder(user)):
        db.init_db()
        copy = db.backup()
        tb, llm = DirectToolbox(), scheduler.model()
        today = demo_data.load(scenario, toolbox=tb, llm=llm)
        head_coach.morning(today, tb, llm, force=True)
    return {"email": user["email"], "backup": str(copy), "today": today.isoformat()}


def remove_demo(email: str) -> dict:
    """Hesaptaki örnek veriyi ve onunla denerken oluşan kayıtları siler (önce yedek alır). Gerçek ölçümler kalır."""
    from .services import demo_data
    user = _account(email)
    with config.as_user(folder(user)):
        return {"email": user["email"], **demo_data.clear()}


# --- terminalden: python -m wellcrew.accounts ----------------------------------------------------------

def main(argv=None):
    """Yönetici için kısa komutlar (sunucuda, terminalden):
    python -m wellcrew.accounts liste              davetliler ve hesaplar
    python -m wellcrew.accounts davet ad@gmail.com
    python -m wellcrew.accounts davet-sil ad@gmail.com
    python -m wellcrew.accounts ornek yonetici [senaryo]   sunum için hesaba örnek veri (önce yedek alınır;
                                                           hesaptaki kayıtlar silinir, Google Takvim'e yazılmaz)
    python -m wellcrew.accounts ornek-sil yonetici         örnek veriyi kaldırır (gerçek ölçümler kalır)
    "yonetici" yerine herhangi bir hesabın Gmail adresi de yazılabilir."""
    import sys
    args = list(sys.argv[1:] if argv is None else argv)
    init()
    if not args or args[0] == "liste":
        print("Yönetici:", config.ADMIN_EMAIL or "(WELLCREW_ADMIN_EMAIL boş)")
        print("Davetliler:", ", ".join(invites()) or "yok")
        for u in users():
            state = "onaylı" if not needs_consent(u) else "onay bekliyor"
            print(f"  #{u['id']} {u['email']} ({state}, son giriş {u['last_login'] or '-'})")
        return 0
    if args[0] in ("davet", "davet-sil") and len(args) == 2:
        try:
            if args[0] == "davet":
                print("Davet edildi:", invite(args[1], by="terminal"))
            else:
                uninvite(args[1])
                print("Davet geri alındı.")
        except AccountError as e:
            print(e)
            return 1
        return 0
    if (args[0] == "ornek" and len(args) in (2, 3)) or (args[0] == "ornek-sil" and len(args) == 2):
        try:
            if args[0] == "ornek":
                done = load_demo(*args[1:])
                print(f"Örnek veri yüklendi: {done['email']} (örnek gün {done['today']}). Yedek: {done['backup']}")
            else:
                done = remove_demo(args[1])
                print(f"Örnek veri kaldırıldı: {done['email']}. Yedek: {done['backup']}")
        except AccountError as e:
            print(e)
            return 1
        return 0
    print(main.__doc__)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
