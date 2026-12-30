"""Dil modeli (LLM) bağlantısı: LangChain'in sohbet modelleriyle.

LLM:     gerçek model. WELLCREW_LLM=api ise OpenAI uyumlu bir API'de (EVREN'de gemma-4-31b, ChatOpenAI ile),
         değilse bu bilgisayardaki Ollama'da (ChatOllama ile) çalışır. Ajanlar hangisi olduğunu bilmez.
FakeLLM: modelsiz yedek (hazır kurallar). Testlerde ve modele ulaşılamadığında kullanılır.

Modelden üç şey isteriz:
  chat()        serbest metin (koçun cümleleri)
  structured()  bir forma (schemas.py) uyan JSON: niyet, antrenman kaydı... Program bunu güvenle okur.
  bind_tools()  araç kullanabilen model: cevap yerine "şu aracı şu değerlerle çağır" diyebilir (agents/assistant.py)
"""
import hashlib
import math
import re
from functools import lru_cache

import httpx
from langchain_ollama import ChatOllama, OllamaEmbeddings
from langchain_openai import ChatOpenAI, OpenAIEmbeddings
from pydantic import BaseModel, ValidationError

from . import config


class LLMError(Exception):
    pass


@lru_cache(maxsize=1)
def connections() -> httpx.Client:
    """API'ye aynı anda en çok bu kadar istek gider (EVREN fazlasını 429 ile geri çevirir); sonraki istek sırasını bekler."""
    return httpx.Client(limits=httpx.Limits(max_connections=config.API_PARALLEL))


@lru_cache(maxsize=32)
def chat_model(model: str, profile: str, num_predict: int | None = None):
    """Örnekleme (sampling) ayarları modele burada verilir; değerleri ve anlamları config.SAMPLING'de."""
    s = config.sampling(profile, num_predict=num_predict)
    if config.LLM_PROVIDER == "api":
        return ChatOpenAI(
            model=model, base_url=config.API_BASE_URL, api_key=config.API_KEY,
            temperature=s["temperature"],                               # 0: hep en olası kelime; büyüdükçe çeşitlenir
            top_p=s["top_p"],                                           # olasılık toplamı p olan kelimelerden seç
            extra_body={"top_k": s["top_k"], **config.API_EXTRA},       # yalnız en olası k kelimeden seç
            max_tokens=s["num_predict"],
            timeout=config.API_TIMEOUT, max_retries=4, http_client=connections())
    return ChatOllama(
        model=model, base_url=config.OLLAMA_HOST,
        temperature=s["temperature"], top_p=s["top_p"], top_k=s["top_k"], num_predict=s["num_predict"])


class LLM:
    is_fake = False

    def __init__(self, model: str | None = None):
        self.api = config.LLM_PROVIDER == "api"
        self.model = model or (config.API_MODEL if self.api else config.MODEL)
        self.embed_model = config.API_EMBED_MODEL if self.api else config.EMBED_MODEL

    def chat(self, messages, profile="aciklama", num_predict=None) -> str:
        return text_of(chat_model(self.model, profile, num_predict).invoke(list(messages)))

    def structured(self, messages, schema: type[BaseModel], profile="karar", num_predict=None):
        """Modelden, verilen şemaya (forma) uyan bir cevap ister. Bozuk cevapta bir kez daha dener."""
        form = schema.model_json_schema()
        model = chat_model(self.model, profile, num_predict)
        model = (model.bind(response_format={"type": "json_schema",
                                             "json_schema": {"name": schema.__name__, "schema": form}})
                 if self.api else model.bind(format=form))
        messages = list(messages)
        for _ in range(2):
            text = text_of(model.invoke(messages))
            try:
                return schema.model_validate_json(text)
            except ValidationError as e:
                messages += [{"role": "assistant", "content": text},
                             {"role": "user", "content": f"Your JSON was invalid: {e.errors()[:2]}. "
                                                         "Answer again with valid JSON only."}]
        raise LLMError("Model geçerli bir cevap üretemedi.")

    def bind_tools(self, tools, profile="ajan"):
        return chat_model(self.model, profile).bind_tools(tools)

    def embed(self, texts) -> list[list[float]]:
        """Metinleri anlam vektörlerine çevirir (RAG araması için)."""
        if self.api:
            model = OpenAIEmbeddings(model=self.embed_model, base_url=config.API_BASE_URL, api_key=config.API_KEY,
                                     check_embedding_ctx_length=False, chunk_size=32,
                                     model_kwargs={"encoding_format": "float"})
        else:
            model = OllamaEmbeddings(model=self.embed_model, base_url=config.OLLAMA_HOST)
        return model.embed_documents(list(texts))

    def status(self) -> dict:
        """Modele ulaşılıyor mu? (Yalnız model listesini sorar, cevap üretmez.)"""
        try:
            if self.api:
                # Sunucu cevap veriyorsa yeter: EVREN, çalışan bir modeli listesinden çıkarabiliyor (28 Aralık)
                chat_model(self.model, "karar").root_client.models.list()
                return {"ok": True, "model": self.model}
            import ollama
            names = {m.model.removesuffix(":latest") for m in ollama.Client(host=config.OLLAMA_HOST).list().models}
            return {"ok": self.model in names, "model": self.model}
        except Exception as e:  # noqa: BLE001 - bağlantı yok, anahtar yanlış...
            return {"ok": False, "model": self.model, "error": f"{type(e).__name__}: {str(e)[:150]}"}


def text_of(message) -> str:
    """Modelin cevabındaki metin. Modelin kendi notu kullanıcıya gitmez: <think>...</think> ya da başta tek başına
    duran "thought" satırı (Gemma bazen araç kullandıktan sonra bunu bırakıyor)."""
    text = message.content if isinstance(message.content, str) else message.text
    return re.sub(r"<think>.*?(</think>|$)|\A\s*thought[ \t]*\n", "", text, flags=re.S).strip()


class FakeLLM:
    """Modelsiz yedek: formları hazır kurallarla doldurur, serbest metin yazmaz (çağıran hazır cümleyi kullanır)."""
    is_fake = True
    model = embed_model = "kural-tabanli"

    def chat(self, messages, profile="aciklama", num_predict=None) -> str:
        return ""

    def structured(self, messages, schema: type[BaseModel], profile="karar", num_predict=None):
        from . import rule_parser
        user_text = next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")
        handler = getattr(rule_parser, f"fake_{schema.__name__}", None)
        if handler is None:
            raise LLMError(f"Kural tabanlı modelde {schema.__name__} için kural yok.")
        return schema.model_validate(handler(user_text, messages))

    def embed(self, texts):
        return [_hash_embedding(t) for t in texts]

    def status(self) -> dict:
        return {"ok": False, "model": self.model}


def _hash_embedding(text, dim=384):
    """Kelime torbası vektörü: anlam değil kelime örtüşmesi yakalar (yalnızca test ve yedek için)."""
    v = [0.0] * dim
    for w in re.findall(r"\w+", text.lower()):
        for token in (w, w[:5]):
            v[int(hashlib.md5(token.encode()).hexdigest(), 16) % dim] += 1.0
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def get_llm():
    return FakeLLM() if config.FAKE_LLM else LLM()
