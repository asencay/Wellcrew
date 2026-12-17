"""WellCrew ayarları: dosya yolları, model adları ve karar eşikleri.

Ayarların çoğu ortam değişkeniyle (environment variable) değiştirilebilir.
Örnek: WELLCREW_MODEL=gemma3:4b
Aynı değerler WellCrew klasöründeki .env dosyasına da yazılabilir (örnek: .env.example).
"""
import os
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_env_file(path) -> None:
    """.env dosyasındaki ANAHTAR=değer satırlarını ortam değişkeni yapar. Zaten tanımlı olanlara dokunmaz.
    API anahtarı gibi gizli değerler kodda değil bu dosyada durur; .env GitHub'a gitmez (.gitignore)."""
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip().removeprefix("export ").strip()
        if key:
            os.environ.setdefault(key, value.strip().strip("\"'"))


load_env_file(ROOT / ".env")
DATA_DIR = Path(os.getenv("WELLCREW_DATA", ROOT / "data"))
DB_PATH = DATA_DIR / "wellcrew.db"
CHROMA_DIR = DATA_DIR / "chroma"
KNOWLEDGE_DIR = ROOT / "knowledge"
CREDENTIALS_DIR = ROOT / "credentials"  # Google OAuth dosyaları burada durur
RESULTS_DIR = ROOT / "results"

# --- birden çok kullanıcı (web sürümü, 16 Aralık 2026) ------------------------------------------------------
# Giriş açıkken (WELLCREW_AUTH=google) her kullanıcının verisi kendi klasöründe, kendi veritabanında durur:
# data/users/<numara>/wellcrew.db. Web sunucusu her isteği, isteği yapan kullanıcının klasörüne yönlendirir
# (as_user). Streamlit arayüzü ve testler tek kullanıcılı kalır: DB_PATH.
_USER_DIR: ContextVar = ContextVar("wellcrew_user_dir", default=None)
REQUIRE_USER = False     # web sunucusu giriş açıkken True yapar: kullanıcısı belli olmayan veritabanı erişimi hatadır


def user_dir() -> Path | None:
    """Şu anki işin (isteğin) kullanıcı klasörü; tek kullanıcılı çalışmada None."""
    return _USER_DIR.get()


def db_path() -> Path:
    folder = _USER_DIR.get()
    if folder is not None:
        return folder / "wellcrew.db"
    if REQUIRE_USER:
        raise RuntimeError("Kullanıcısı belli olmayan veritabanı erişimi: giriş açıkken her iş bir kullanıcıya ait.")
    return DB_PATH


@contextmanager
def as_user(folder):
    """Bu blok içindeki bütün veritabanı işleri verilen kullanıcı klasöründe yapılır."""
    token = _USER_DIR.set(Path(folder))
    try:
        yield
    finally:
        _USER_DIR.reset(token)


def users_dir() -> Path:
    return DATA_DIR / "users"


def accounts_db() -> Path:
    return DATA_DIR / "accounts.db"


AUTH = os.getenv("WELLCREW_AUTH", "").strip().lower()        # "" = giriş yok (tek kullanıcı), "google"
PUBLIC_URL = os.getenv("WELLCREW_PUBLIC_URL", "").strip().rstrip("/")   # sitenin internetteki https adresi
GOOGLE_CLIENT_ID = os.getenv("WELLCREW_GOOGLE_CLIENT_ID", "").strip()
GOOGLE_CLIENT_SECRET = os.getenv("WELLCREW_GOOGLE_CLIENT_SECRET", "").strip()
ADMIN_EMAIL = os.getenv("WELLCREW_ADMIN_EMAIL", "").strip().lower()   # davet ekleyip çıkarabilen hesap
MAX_USERS = int(os.getenv("WELLCREW_MAX_USERS", "6"))       # yönetici + 5 deneme kullanıcısı
SESSION_DAYS = int(os.getenv("WELLCREW_SESSION_DAYS", "30"))
# Yasal metinlerde (/yasal) görünen veri sorumlusu ve başvuru adresi. Adres boşsa "seni davet eden proje ekibi" yazar.
CONTROLLER = os.getenv("WELLCREW_CONTROLLER", "WellCrew proje ekibi").strip()
CONTACT_EMAIL = os.getenv("WELLCREW_CONTACT_EMAIL", "").strip()


def clean_path(text) -> Path:
    """Dosya Gezgini'nden "Yol olarak kopyala" ile alınan yolun başındaki ve sonundaki boşluk ve tırnakları atar."""
    return Path(str(text).strip().strip("\"'")).expanduser()

# Dil modeli (Ollama)
MODEL = os.getenv("WELLCREW_MODEL", "qwen2.5:7b")
EMBED_MODEL = os.getenv("WELLCREW_EMBED_MODEL", "nomic-embed-text")
OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")

# Dil modeli nerede çalışsın?
#   "ollama": bu bilgisayarda (Ollama, ekran kartı gerekir).
#   "api":    OpenAI uyumlu bir bulut API'sinde. Varsayılan adres EVREN'in (Savunma Sanayii Başkanlığı'nın yerli
#             yapay zekâ altyapısı); anahtar .env dosyasında WELLCREW_API_KEY satırında durur.
LLM_PROVIDER = os.getenv("WELLCREW_LLM", "ollama").strip().lower()
API_BASE_URL = os.getenv("WELLCREW_API_BASE", "https://evren-llmapi.ssyz.org.tr/v1")
API_KEY = os.getenv("WELLCREW_API_KEY", "")
API_MODEL = os.getenv("WELLCREW_API_MODEL", "gemma-4-31b")
API_EMBED_MODEL = os.getenv("WELLCREW_API_EMBED_MODEL", "qwen3-embedding-8b")
API_TIMEOUT = float(os.getenv("WELLCREW_API_TIMEOUT", "90"))
# Her isteğe eklenen alanlar (JSON). Varsayılan: düşünen (thinking) modellerde düşünmeyi kapatır; cevap kısa ve
# hızlı gelir. Sağlayıcı bu alanı tanımazsa .env'de WELLCREW_API_EXTRA={} yazılır.
API_EXTRA = os.getenv("WELLCREW_API_EXTRA", '{"thinking": false}')

# Örnekleme (sampling) ayarları: model her adımda bir sonraki kelime parçasını (token) nasıl seçsin?
# Bütün ajanların model ayarları burada, tek yerde durur (Ayarlar > Sistem'de de görünür).
#   temperature: 0 = her seferinde en olası kelime (hep aynı cevap); büyüdükçe cevap çeşitlenir ama uydurma riski artar.
#   top_k:       her adımda sadece en olası k kelime arasından seçilir (1 = yalnız en olası kelime).
#   top_p:       olasılıkları toplamı p'ye ulaşan en olası kelimeler arasından seçilir (1.0 = sınır yok).
#   num_predict: cevabın en fazla kaç token olabileceği (uzunluk sınırı; çağıran yer daha kısa isteyebilir).
SAMPLING = {
    # Karar ve yapılandırılmış veri (JSON): yönlendirme, kayıt, durum bildirimi, güvenlik taraması, öğrenme.
    # Aynı mesaja hep aynı kararı versin diye tamamen deterministik.
    "karar": dict(temperature=0.0, top_k=1, top_p=1.0, num_predict=700),
    # Bilgi sorusu (RAG): cevap bilgi parçalarına sadık kalsın diye çok düşük rastgelelik.
    "soru": dict(temperature=0.1, top_k=20, top_p=0.8, num_predict=400),
    # Kısa açıklamalar (sabah kontrolü nedeni, haftalık plan girişi): biraz daha doğal dil.
    "aciklama": dict(temperature=0.2, top_k=40, top_p=0.9, num_predict=300),
    # Koçun kendi veri yorumu: bütün veriyi okuyup eğilimi anlatır ve fikir verir. Sayılar koddan gelir.
    "yorum": dict(temperature=0.3, top_k=40, top_p=0.9, num_predict=450),
}
# Hangi ajan hangi ayarı kullanır (Ayarlar > Sistem'deki tablo için)
SAMPLING_USERS = {
    "karar": "Baş Koç (yönlendirme), Kayıt, Toparlanma (durum bildirimi), Güvenlik, Öğrenme",
    "soru": "Antrenman, Beslenme, Toparlanma ajanlarının bilgi soruları (RAG)",
    "aciklama": "Baş Koç'un sabah kontrolü ve haftalık plan açıklamaları",
    "yorum": "Baş Koç'un veri yorumu (bütün ölçümler, antrenmanlar ve öğünler)",
}


def sampling(profile: str, **override) -> dict:
    """Bir profilin örnekleme ayarları; çağıran yer num_predict gibi bir değeri değiştirebilir."""
    opts = dict(SAMPLING[profile])
    opts.update({k: v for k, v in override.items() if v is not None})
    return opts


# "1" ise gerçek model yerine kural tabanlı sahte model kullanılır (test ve internetsiz demo)
FAKE_LLM = os.getenv("WELLCREW_FAKE_LLM") == "1"

# Takvim: "local" (bilgisayardaki takvim tablosu) ya da "google" (Google Calendar + Tasks)
CALENDAR_BACKEND = os.getenv("WELLCREW_CALENDAR", "local")

# Karar eşikleri
READINESS_LOW = 45            # hazırlık skoru bunun altındaysa "düşük"
LOW_STREAK_FOR_DELOAD = 3     # üst üste kaç düşük gün hafif haftaya çevirir
LEARN_THRESHOLD = 2           # aynı sebeple kaç geri alma bir kurala dönüşür
MIN_KCAL = 1200               # güvenlik: bunun altındaki kalori hedefleri engellenir
MAX_LOSS_KG_PER_WEEK = 1.0    # güvenlik: haftada bundan hızlı kilo verme hedefi engellenir
DEFAULT_TRAINING_MINUTES = 60
LIGHT_SESSION_MINUTES = 30

# Takvimde antrenman koyulabilecek saat aralığı (memory kuralları daraltabilir)
DAY_START_HOUR = 7
DAY_END_HOUR = 22
