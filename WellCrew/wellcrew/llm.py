"""Dil modeli bağlantısı.

LLM: Ollama'da çalışan gerçek model (ürünün kendisi).
FakeLLM: modelsiz çalışan kural tabanlı yedek. Testlerde, internetsiz demoda ve
değerlendirmede "LLM'siz temel model" (baseline) olarak kullanılır.
"""
import hashlib
import json
import math
import re
from functools import lru_cache

from pydantic import BaseModel, ValidationError

from . import config


class LLMError(Exception):
    pass


class LLM:
    is_fake = False

    def __init__(self, model=None, host=None):
        import ollama
        self.model = model or config.MODEL
        self.client = ollama.Client(host=host or config.OLLAMA_HOST)

    def chat(self, messages, profile="aciklama", temperature=None, num_predict=None) -> str:
        """Serbest metin cevabı. Örnekleme ayarları (temperature, top_k, top_p) config.SAMPLING'den gelir."""
        opts = config.sampling(profile, temperature=temperature, num_predict=num_predict)
        r = self.client.chat(model=self.model, messages=messages, options=opts)
        return r.message.content.strip()

    def structured(self, messages, schema: type[BaseModel], profile="karar", temperature=None, num_predict=None):
        """Modelden, verilen şemaya (forma) uyan bir cevap ister. Bozuk cevapta bir kez daha dener."""
        msgs = list(messages)
        for attempt in range(2):
            r = self.client.chat(model=self.model, messages=msgs, format=schema.model_json_schema(),
                                 options=config.sampling(profile, temperature=temperature, num_predict=num_predict))
            text = r.message.content
            try:
                return schema.model_validate_json(text)
            except ValidationError as e:
                msgs = msgs + [{"role": "assistant", "content": text},
                               {"role": "user", "content": f"Your JSON was invalid: {e.errors()[:2]}. "
                                                           "Answer again with valid JSON only."}]
        raise LLMError("Model geçerli bir cevap üretemedi.")

    def embed(self, texts):
        r = self.client.embed(model=config.EMBED_MODEL, input=list(texts))
        return [list(v) for v in r.embeddings]

    def warm_up(self):
        """Modeli ekran kartının belleğine yükler (boş istek, cevap üretmez). Büyük model ilk kez yüklenirken
        yarım dakikadan uzun sürebilir; sohbet açılınca çağrılır ki ilk mesaj bu kadar beklemesin."""
        self.client.generate(model=self.model, prompt="")

    def status(self) -> dict:
        """Ollama açık mı, model ve embedding modeli indirilmiş mi?"""
        try:
            names = {m.model for m in self.client.list().models}
        except Exception as e:
            return {"ollama": False, "model": False, "embed": False, "error": str(e)}

        def has(name):
            return name in names or f"{name}:latest" in names
        return {"ollama": True, "model": has(self.model), "embed": has(config.EMBED_MODEL),
                "installed": sorted(names)}


class FakeLLM:
    """Modelsiz yedek: cevapları basit kurallarla üretir."""
    is_fake = True
    model = "kural-tabanli"

    def chat(self, messages, profile="aciklama", temperature=None, num_predict=None) -> str:
        # Gerçek model yokken metin üretmeyiz; çağıran taraf hazır şablonları kullanır.
        return ""

    def structured(self, messages, schema: type[BaseModel], profile="karar", temperature=None, num_predict=None):
        from . import rule_parser
        user_text = next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")
        handler = getattr(rule_parser, f"fake_{schema.__name__}", None)
        if handler is None:
            raise LLMError(f"Kural tabanlı modelde {schema.__name__} için kural yok.")
        return schema.model_validate(handler(user_text, messages))

    def embed(self, texts):
        return [_hash_embedding(t) for t in texts]

    def warm_up(self):
        pass

    def status(self) -> dict:
        return {"ollama": False, "model": False, "embed": False, "fake": True}


def _hash_embedding(text, dim=384):
    """Kelime torbası vektörü: anlam değil kelime örtüşmesi yakalar (yalnızca test ve yedek için)."""
    v = [0.0] * dim
    for w in re.findall(r"\w+", text.lower()):
        for token in (w, w[:5]):
            h = int(hashlib.md5(token.encode()).hexdigest(), 16)
            v[h % dim] += 1.0
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


@lru_cache(maxsize=4)
def get_llm(model: str | None = None):
    if config.FAKE_LLM:
        return FakeLLM()
    return LLM(model=model)


def as_json(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)
