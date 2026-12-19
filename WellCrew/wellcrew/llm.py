"""Dil modeli bağlantısı.

LLM: Ollama'da çalışan gerçek model (ürünün kendisi).
APILLM: aynı işi OpenAI uyumlu bir bulut API'sinde yapan model (varsayılan EVREN). Ekran kartı olmayan bir
sunucuda (ör. Dell OptiPlex) kullanılır; .env dosyasında WELLCREW_LLM=api ile seçilir.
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


class APILLM:
    """OpenAI uyumlu bulut API'sindeki model. LLM ile aynı arayüz (chat, structured, embed, status).

    Örnekleme ayarları yine config.SAMPLING'den gelir; num_predict burada max_tokens olur. top_k OpenAI'nin
    standart alanı değildir ama vLLM tabanlı sunucular (EVREN gibi) kabul eder. Anahtar hiçbir yere yazdırılmaz."""
    is_fake = False
    FORMATS = ("json_schema", "json_object", "prompt")     # yapılandırılmış cevap için sırayla denenen yollar

    def __init__(self, model=None, base_url=None, api_key=None, session=None):
        self.model = model or config.API_MODEL
        self.embed_model = config.API_EMBED_MODEL
        self.base_url = (base_url or config.API_BASE_URL).rstrip("/")
        self._key = api_key if api_key is not None else config.API_KEY
        self._format = 0
        self._plain = False         # True: sunucu top_k ve ek alanları (API_EXTRA) reddetti, artık gönderilmez
        try:
            self._extra = json.loads(config.API_EXTRA or "{}")
        except ValueError:
            self._extra = {}
        if session is None:
            import requests
            session = requests.Session()
        self._http = session

    def _request(self, method, path, payload=None):
        if not self._key:
            raise LLMError("API anahtarı yok: .env dosyasına WELLCREW_API_KEY satırını yaz.")
        try:
            r = self._http.request(method, self.base_url + path, json=payload, timeout=config.API_TIMEOUT,
                                   headers={"Authorization": f"Bearer {self._key}"})
        except Exception as e:  # noqa: BLE001  (bağlantı yok, zaman aşımı...)
            raise LLMError(f"API'ye ulaşılamadı ({e.__class__.__name__}).") from e
        if r.status_code != 200:
            raise APIError(r.status_code, (r.text or "")[:300])
        return r.json()

    def _complete(self, messages, profile, temperature, num_predict, response_format=None):
        o = config.sampling(profile, temperature=temperature, num_predict=num_predict)
        payload = {"model": self.model, "messages": messages, "temperature": o["temperature"],
                   "top_p": o["top_p"], "max_tokens": o["num_predict"]}
        optional = {"top_k": o["top_k"], **self._extra}
        if not self._plain:
            payload.update(optional)
        if response_format:
            payload["response_format"] = response_format
        try:
            choice = self._choice(payload)
        except APIError as e:
            if self._plain or e.code not in (400, 422) or not _mentions(e.body, optional):
                raise
            self._plain = True          # sunucu bu ek alanları tanımıyor; bundan sonra hiç göndermez
            for k in optional:
                payload.pop(k, None)
            choice = self._choice(payload)
        text = _strip_thinking(choice.get("message", {}).get("content") or "")
        if not text and choice.get("finish_reason") == "length":
            # Model sınırı düşünerek doldurduysa bir kez daha, daha uzun sınırla dene.
            payload["max_tokens"] = max(2048, 3 * o["num_predict"])
            choice = self._choice(payload)
            text = _strip_thinking(choice.get("message", {}).get("content") or "")
        return text

    def _choice(self, payload):
        return self._request("POST", "/chat/completions", payload)["choices"][0]

    def chat(self, messages, profile="aciklama", temperature=None, num_predict=None) -> str:
        return self._complete(list(messages), profile, temperature, num_predict)

    def structured(self, messages, schema: type[BaseModel], profile="karar", temperature=None, num_predict=None):
        """Şemaya uyan JSON ister. Sunucu json_schema'yı tanımazsa json_object'e, o da olmazsa yalnız talimata geçer."""
        js = schema.model_json_schema()
        hint = {"role": "system", "content": "Answer only with one JSON object that matches this JSON schema: "
                                             + json.dumps(js, ensure_ascii=False)}
        msgs = list(messages)
        for attempt in range(2):
            while True:
                kind = self.FORMATS[self._format]
                fmt = ({"type": "json_schema", "json_schema": {"name": schema.__name__, "schema": js}}
                       if kind == "json_schema" else {"type": "json_object"} if kind == "json_object" else None)
                sent = msgs if kind == "json_schema" else [hint] + msgs
                try:
                    text = self._complete(sent, profile, temperature, num_predict, response_format=fmt)
                    break
                except APIError as e:
                    if e.code in (400, 422) and self._format < len(self.FORMATS) - 1:
                        self._format += 1           # bu biçimi tanımıyor; sonrakini dene (bir kez öğrenir)
                        continue
                    raise
            try:
                return schema.model_validate_json(_json_part(text))
            except ValidationError as e:
                msgs = msgs + [{"role": "assistant", "content": text},
                               {"role": "user", "content": f"Your JSON was invalid: {e.errors()[:2]}. "
                                                           "Answer again with valid JSON only."}]
        raise LLMError("Model geçerli bir cevap üretemedi.")

    def embed(self, texts):
        texts, out = list(texts), []
        for i in range(0, len(texts), 32):
            data = self._request("POST", "/embeddings", {"model": self.embed_model, "input": texts[i:i + 32]})
            out += [list(d["embedding"]) for d in sorted(data["data"], key=lambda d: d.get("index", 0))]
        return out

    def warm_up(self):
        pass        # bulutta model hep hazır; yüklenecek bir şey yok

    def status(self) -> dict:
        """API'ye ulaşılıyor mu, anahtar geçerli mi, model listede var mı? (Kredi harcamaz: yalnız model listesi.)"""
        base = {"ollama": False, "api": False, "model": False, "embed": False,
                "provider": self.base_url.split("//")[-1].split("/")[0]}
        try:
            data = self._request("GET", "/models")
        except APIError as e:
            if e.code in (404, 405):        # model listesi yoksa ulaşılabiliyor sayılır
                return {**base, "api": True, "model": True, "embed": True}
            return {**base, "error": f"API {e.code}: {e.body[:120]}"}
        except LLMError as e:
            return {**base, "error": str(e)}
        ids = {m.get("id") for m in data.get("data", []) if isinstance(m, dict)}
        return {**base, "api": True, "model": not ids or self.model in ids,
                "embed": not ids or self.embed_model in ids}


class APIError(LLMError):
    def __init__(self, code, body):
        super().__init__(f"API hatası {code}: {body[:200]}")
        self.code, self.body = code, body


def _mentions(body: str, fields) -> bool:
    """Hata mesajı gönderdiğimiz ek alanlardan birini ya da "tanınmayan alan" hatasını mı anlatıyor?"""
    b = (body or "").lower()
    return any(str(f).lower() in b for f in fields) or any(
        w in b for w in ("extra", "unknown", "unrecognized", "not permitted", "additional propert"))


def _strip_thinking(text: str) -> str:
    """Bazı modeller düşüncesini <think>...</think> içinde cevaba ekler; kullanıcıya yalnız cevap gider."""
    return re.sub(r"<think>.*?(</think>|$)", "", text, flags=re.S).strip()


def _json_part(text: str) -> str:
    """```json ... ``` çiti ya da JSON'dan önce/sonra yazı varsa yalnız JSON kısmını alır."""
    t = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", t, flags=re.S)
    if m:
        t = m.group(1).strip()
    if not t.startswith("{") and "{" in t and "}" in t:
        t = t[t.index("{"): t.rindex("}") + 1]
    return t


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
    if config.LLM_PROVIDER == "api":
        # Ayarlar'daki model adı Ollama içindir; API modeli .env'deki WELLCREW_API_MODEL'den gelir.
        return APILLM()
    return LLM(model=model)


def as_json(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)
