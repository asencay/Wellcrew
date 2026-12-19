"""Testler gerçek dil modeli ve internet olmadan çalışır (kural tabanlı model, yerel takvim)."""
import os
import sys
from pathlib import Path

os.environ["WELLCREW_FAKE_LLM"] = "1"
os.environ["WELLCREW_MCP"] = "0"
os.environ["WELLCREW_OFFLINE"] = "1"
# Testler bilgisayardaki .env'nin giriş ayarlarından etkilenmesin (OptiPlex'te giriş açık: WELLCREW_AUTH=google).
# config.load_env_file zaten tanımlı değişkenlere dokunmaz; boş değerler bu yüzden config'ten önce yazılır.
# Girişi deneyen testler bu ayarları kendileri verir (test_accounts.py).
for _key in ("WELLCREW_AUTH", "WELLCREW_PUBLIC_URL", "WELLCREW_GOOGLE_CLIENT_ID", "WELLCREW_GOOGLE_CLIENT_SECRET",
             "WELLCREW_ADMIN_EMAIL", "WELLCREW_CONTACT_EMAIL", "WELLCREW_CONTROLLER"):
    os.environ[_key] = ""
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402

from wellcrew import config, db, scheduler  # noqa: E402

# Arka plandaki zamanlayıcı testlerde başlamasın. Arayüz testleri sayfaları açınca zamanlayıcı da başlıyordu;
# her dakika veritabanına baktığı için başka bir testin geçici veritabanını kilitleyebiliyordu
# (Windows'ta "database is locked" hatası, 23 Kasım 2026). Zamanlayıcının kararları test_shortcuts_sync.py'de
# scheduler.due() ile denenir.
scheduler._started = True


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    """Her test boş bir veritabanıyla başlar."""
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(config, "CHROMA_DIR", tmp_path / "chroma")
    monkeypatch.setattr(config, "RESULTS_DIR", tmp_path / "results")
    from wellcrew import rag, toolbox
    rag.reset_kb()
    toolbox.set_toolbox(None)
    db.init_db()
    yield


@pytest.fixture
def tb():
    from wellcrew.toolbox import DirectToolbox
    return DirectToolbox()


@pytest.fixture
def llm():
    from wellcrew.llm import FakeLLM
    return FakeLLM()
