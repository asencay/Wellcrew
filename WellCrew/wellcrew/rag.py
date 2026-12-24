"""RAG (Retrieval-Augmented Generation): bilgi tabanından ilgili parçaları bulup modele vermek.

1. knowledge/ klasöründeki .md dosyaları (ve indirilen kaynaklar, knowledge/sources/*.txt)
   başlıklara göre parçalara (chunk) bölünür.
2. Her parça embedding modeliyle (nomic-embed-text) bir sayı dizisine (vektöre) çevrilir ve
   ChromaDB vektör veritabanına yazılır.
3. Soru geldiğinde soru da vektöre çevrilir; anlamca en yakın parçalar bulunur ve kaynaklarıyla
   birlikte dil modeline verilir. Model cevabı bu parçalara dayanarak yazar.
"""
import hashlib
import math
import re
import threading
from concurrent.futures import ThreadPoolExecutor

from . import config
from .llm import get_llm
from .rule_parser import fold

MAX_CHARS = 900
_LOCK = threading.Lock()


def _split_long(text, limit=MAX_CHARS):
    """Uzun metni paragraf sınırlarından bölerek yaklaşık `limit` karakterlik parçalar yapar."""
    parts, cur = [], ""
    for para in re.split(r"\n\s*\n", text):
        para = para.strip()
        if not para:
            continue
        while len(para) > limit:                       # tek paragraf çok uzunsa cümle sınırından kes
            cut = para.rfind(". ", 0, limit)
            cut = cut + 1 if cut > limit // 3 else limit
            parts.append(para[:cut].strip())
            para = para[cut:].strip()
        if len(cur) + len(para) > limit and cur:
            parts.append(cur)
            cur = para
        else:
            cur = (cur + "\n\n" + para).strip()
    if cur:
        parts.append(cur)
    return parts


SOURCE_START = ("Key facts", "Overview")
SOURCE_END = ("References", "Related", "Resources", "More on ")


def clean_source(text: str) -> str:
    """İndirilen web sayfasından menü ve sayfa sonu kalıntılarını atar, asıl metni bırakır."""
    head, sep, body = text.partition("## Metin")
    if not sep:
        return text
    lines = [line.strip(" \t\r\xa0") for line in body.splitlines()]
    lines = ["" if line == "-" else line for line in lines]
    start = next((i for i, line in enumerate(lines) if line in SOURCE_START), 0)
    end = next((i for i, line in enumerate(lines) if i > start and line.startswith(SOURCE_END)), len(lines))
    body = re.sub(r"\n{3,}", "\n\n", "\n".join(lines[start:end])).strip()
    return f"{head}{sep}\n\n{body}\n"


def readable(part: str) -> bool:
    """Parça cümlelerden mi oluşuyor? Kitaplardaki tablolar, yazar listeleri ve kısa kırıntılar aramaya girmez."""
    sentences = len(re.findall(r"[^\W\d_][)”\"’]*[.!?:](?=\s|$)|•|^- ", part, flags=re.M))
    words = re.findall(r"[^\W\d_]{2,}", part)
    letters = sum(len(w) for w in words) / max(1, len(re.sub(r"\s", "", part)))
    small = sum(w[0].islower() for w in words) / max(1, len(words))
    return len(words) >= 25 and letters > 0.75 and small > 0.6 and sentences >= len(part) / 500 and part.count("%") < 8


def load_chunks() -> list[dict]:
    chunks = []
    files = sorted(config.KNOWLEDGE_DIR.glob("*.md")) + sorted(config.SOURCES_DIR.glob("*.txt"))
    for path in files:
        text = path.read_text(encoding="utf-8")
        if path.suffix == ".txt":
            text = clean_source(text)
        title = next((line[2:].strip() for line in text.splitlines() if line.startswith("# ")), path.stem)
        short = re.search(r"^Kısa ad: (.+)\n", text, flags=re.M)        # cevabın altında kaynak olarak yazan ad
        refs = ""
        m = re.search(r"^## Kaynaklar\s*\n(.*)", text, flags=re.S | re.M)
        if m:
            refs = m.group(1).strip()
            text = text[:m.start()]
        url = re.search(r"^Kaynak:\s*(\S+)", text, flags=re.M)        # indirilen kaynak dosyaları
        sections = re.split(r"^## ", text, flags=re.M)
        for i, sec in enumerate(sections):
            heading, _, body = sec.partition("\n")
            body = body.strip()
            if i == 0 or len(body) < 40:        # ilk bölüm yalnız başlık, not ve adres
                continue
            for j, part in enumerate(p for p in _split_long(body) if path.suffix == ".md" or readable(p)):
                chunks.append({"id": f"{path.stem}-{i}-{j}", "title": title, "section": heading.strip(" #"),
                               "name": short.group(1) if short else title.replace(":", ","), "text": part, "file": path.name,
                               "refs": refs or (url.group(1) if url else "")})
    return chunks


def _cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


STOPWORDS = {fold(w) for w in {"bir", "ben", "sen", "bu", "şu", "ve", "ile", "için", "ama", "çok", "daha", "gibi", "kadar",
             "ne", "nasıl", "neden", "mı", "mi", "mu", "mü", "mıyım", "miyim", "olmalı", "yapmalıyım", "yapmalı",
             "the", "and", "for", "of", "to", "in", "is", "are"}}


def _words(text):
    return set(w for w in re.findall(r"\w+", text.lower()) if len(w) > 2 and w not in STOPWORDS)


def _stems(text):
    """Kelimelerin ilk 5 harfi: Türkçe ekleri kabaca atar ('kardiyoyu', 'kardiyo' -> 'kardi')."""
    return {w[:5] for w in _words(fold(text))}


def keyword_overlap(query: str, chunk: dict) -> float:
    """Sorudaki kelime köklerinin kaçta kaçı parçada geçiyor (0-1)."""
    q = _stems(query)
    if not q:
        return 0.0
    return len(q & _stems(chunk["title"] + " " + chunk["section"] + " " + chunk["text"])) / len(q)


class KnowledgeBase:
    """Arama iki adımlı (hibrit): önce embedding ile anlamca en yakın 8 parça bulunur, sonra sorudaki
    kelimelerle örtüşmeye göre yeniden sıralanır. Embedding modeli Türkçede zayıf kalsa da
    'kardiyo', 'protein' gibi anahtar kelimeler doğru parçayı öne çıkarır."""

    CANDIDATES = 24         # benzerliğe göre ilk 24 parça; anahtar kelimelerle yeniden sıralanıp ilk 3'ü seçilir
    KEYWORD_WEIGHT = 0.3
    VERSION = "2"           # parçalama ya da embedding biçimi değişince vektörler yeniden hesaplansın

    def __init__(self, llm=None):
        self.llm = llm or get_llm()
        self.chunks = load_chunks()
        self.by_id = {c["id"]: c for c in self.chunks}
        model = "fake" if self.llm.is_fake else getattr(self.llm, "embed_model", config.EMBED_MODEL)
        self.collection_name = "kb_" + re.sub(r"[^a-zA-Z0-9_-]", "_", model)[:50]
        # nomic-embed-text, belge ve soru için farklı ön ek bekler (model kartındaki kullanım şekli)
        self.prefixes = ("search_document: ", "search_query: ") if "nomic" in model else ("", "")
        self.doc_hash = hashlib.md5((self.VERSION + "".join(c["id"] + c["text"] for c in self.chunks)).encode()
                                    ).hexdigest()
        self.mode = None            # "chroma", "memory" ya da "keyword"
        self._collection = None
        self._vectors = None

    def _doc_text(self, c):
        return f"{self.prefixes[0]}{c['title']} - {c['section']}: {c['text']}"

    def build(self, force=False):
        """Vektör veritabanını hazırlar. Dosyalar değişmediyse eski vektörleri kullanır."""
        try:
            self._build_chroma(force)
            self.mode = "chroma"
        except ImportError:
            self._vectors = list(zip(self.llm.embed([self._doc_text(c) for c in self.chunks]), self.chunks))
            self.mode = "memory"
        return self

    def _build_chroma(self, force):
        import chromadb
        client = chromadb.PersistentClient(path=str(config.CHROMA_DIR))
        name, meta = self.collection_name, {"hnsw:space": "cosine", "hash": self.doc_hash}
        if name in {c.name for c in client.list_collections()}:
            ready = client.get_collection(name)
            if not force and ready.metadata == meta and ready.count() == len(self.chunks):
                self._collection = ready
                return
            client.delete_collection(name)
        col = client.create_collection(name, metadata=meta)
        batches = [self.chunks[i:i + 32] for i in range(0, len(self.chunks), 32)]
        with ThreadPoolExecutor(4) as pool:                  # vektörler aynı anda dört pakette hesaplanır
            vectors = pool.map(lambda batch: self.llm.embed([self._doc_text(c) for c in batch]), batches)
            for batch, vec in zip(batches, vectors):
                col.add(ids=[c["id"] for c in batch], documents=[c["text"] for c in batch], embeddings=vec,
                        metadatas=[{"title": c["title"], "section": c["section"]} for c in batch])
        self._collection = col

    def _rerank(self, query, scored, k):
        """scored: [(benzerlik, parça)]. Kelime örtüşmesini ekleyip en iyi k parçayı döndürür."""
        final = [(sim + self.KEYWORD_WEIGHT * keyword_overlap(query, c), sim, c) for sim, c in scored]
        final.sort(key=lambda x: -x[0])
        return [{**c, "score": round(f, 3), "similarity": round(sim, 3)} for f, sim, c in final[:k]]

    def search(self, query: str, k: int = 3) -> list[dict]:
        """Soruya en yakın k parça. Embedding modeli çalışmazsa kelime eşleşmesine geçer."""
        with _LOCK:                              # iki kullanıcı aynı anda ilk soruyu sorarsa dizin bir kez kurulsun
            if self.mode is None:
                try:
                    self.build()
                except Exception:
                    self.mode = "keyword"
        try:
            if self.mode == "chroma":
                n = min(max(self.CANDIDATES, k), len(self.chunks))
                r = self._collection.query(query_embeddings=self.llm.embed([self.prefixes[1] + query]), n_results=n)
                scored = [(1 - d, self.by_id[i]) for i, d in zip(r["ids"][0], r["distances"][0]) if i in self.by_id]
                return self._rerank(query, scored, k)
            if self.mode == "memory":
                q = self.llm.embed([self.prefixes[1] + query])[0]
                scored = sorted(((_cosine(q, v), c) for v, c in self._vectors), key=lambda x: -x[0])
                return self._rerank(query, scored[:self.CANDIDATES], k)
        except Exception:
            self.mode = "keyword"
        scored = sorted(((keyword_overlap(query, c), c) for c in self.chunks), key=lambda x: -x[0])
        return [{**c, "score": round(s, 3)} for s, c in scored[:k] if s > 0]


_kb = None


def get_kb():
    global _kb
    if _kb is None:
        _kb = KnowledgeBase()
    return _kb


def reset_kb():
    global _kb
    _kb = None


def format_context(hits: list[dict]) -> str:
    return "\n\n".join(f"[{i}] {h['title']} > {h['section']}\n{h['text']}" for i, h in enumerate(hits, 1))


def references(hits: list[dict]) -> list[str]:
    """Bulunan parçaların dosyalarındaki bilimsel kaynaklar (tekrarsız)."""
    out = []
    for h in hits:
        for line in h["refs"].splitlines():
            line = line.lstrip("- ").strip()
            if line and line not in out:
                out.append(line)
    return out
