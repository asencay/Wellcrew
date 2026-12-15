"""WellCrew ayarları: dosya yolları, model adları ve karar eşikleri.

Ayarların çoğu ortam değişkeniyle (environment variable) değiştirilebilir.
Örnek: WELLCREW_MODEL=gemma3:4b
"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("WELLCREW_DATA", ROOT / "data"))
DB_PATH = DATA_DIR / "wellcrew.db"
CHROMA_DIR = DATA_DIR / "chroma"
KNOWLEDGE_DIR = ROOT / "knowledge"
CREDENTIALS_DIR = ROOT / "credentials"  # Google OAuth dosyaları burada durur
RESULTS_DIR = ROOT / "results"


def clean_path(text) -> Path:
    """Dosya Gezgini'nden "Yol olarak kopyala" ile alınan yolun başındaki ve sonundaki boşluk ve tırnakları atar."""
    return Path(str(text).strip().strip("\"'")).expanduser()

# Dil modeli (Ollama)
MODEL = os.getenv("WELLCREW_MODEL", "qwen2.5:7b")
EMBED_MODEL = os.getenv("WELLCREW_EMBED_MODEL", "nomic-embed-text")
OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")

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
}
# Hangi ajan hangi ayarı kullanır (Ayarlar > Sistem'deki tablo için)
SAMPLING_USERS = {
    "karar": "Baş Koç (yönlendirme), Kayıt, Toparlanma (durum bildirimi), Güvenlik, Öğrenme",
    "soru": "Antrenman, Beslenme, Toparlanma ajanlarının bilgi soruları (RAG)",
    "aciklama": "Baş Koç'un sabah kontrolü ve haftalık plan açıklamaları",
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
