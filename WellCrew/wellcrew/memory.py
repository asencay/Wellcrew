"""Uzun süreli hafıza (long-term memory): koçun kullanıcı hakkında kalıcı olarak bildikleri.

LangGraph'ın hafıza deposu (store) kullanılır. Her kayıt bir ad alanında (namespace) durur: ("memories", user_id);
bu yüzden bir kullanıcının hatıraları başkasına karışmaz. İki tür kayıt var:
  "kural": geri almalardan öğrenilen ("Akşam saatlerine antrenman koyma"); ajanlar bunlara kodla uyar (learning.py)
  "bilgi": kullanıcının sohbette söylediği ("Pazartesi akşamları futbol oynuyor"); koç cevap yazarken okur

Kısa süreli hafıza ise sohbet geçmişidir (chat tablosu): asistan son mesajları görür.
Depo SQLite dosyasında durur. PostgresStore da aynı arayüzü kullanır; sunucu büyürse yalnız open_store() değişir.
"""
from contextlib import contextmanager
from uuid import uuid4

from langgraph.store.sqlite import SqliteStore

from . import config


def user_id() -> str:
    folder = config.user_dir()
    return f"user-{folder.name}" if folder else "local"


def namespace() -> tuple[str, str]:
    return ("memories", user_id())


@contextmanager
def open_store():
    with SqliteStore.from_conn_string(str(config.db_path())) as store:
        store.setup()                  # tablo yoksa oluşturur
        yield store


def add(kind: str, text: str, **data) -> str:
    """Yeni bir hatıra yazar ve numarasını (key) döndürür."""
    key = uuid4().hex[:8]
    put({"id": key, "kind": kind, "text": text, **data})
    return key


def put(item: dict):
    """Hatırayı numarasıyla yazar (unutulan bir hatırayı geri getirirken de kullanılır)."""
    with open_store() as store:
        store.put(namespace(), item["id"], {k: v for k, v in item.items() if k != "id"})


def recall(kind: str | None = None) -> list[dict]:
    """Hatıralar, eskiden yeniye: [{'id', 'kind', 'text', ...}]. kind verilirse yalnız o tür."""
    with open_store() as store:
        items = store.search(namespace(), filter={"kind": kind} if kind else None, limit=200)
    return [{"id": i.key, **i.value} for i in sorted(items, key=lambda i: i.created_at)]


def forget(key: str) -> bool:
    with open_store() as store:
        found = store.get(namespace(), key) is not None
        store.delete(namespace(), key)
    return found
