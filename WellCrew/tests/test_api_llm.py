"""Bulut modeli (APILLM, ör. EVREN): istek biçimi, yedek yollar ve hata durumları.

Ağa çıkmaz: istekler sahte bir oturuma (Session) gider, cevaplar sırayla buradan döner.
"""
import json
import os

import pytest
from pydantic import BaseModel

from wellcrew import config, llm


class Resp:
    def __init__(self, code=200, data=None, text=""):
        self.status_code, self._data = code, data
        self.text = text or json.dumps(data or {})

    def json(self):
        return self._data


class Session:
    """Verilen cevapları sırayla döner ve gönderilen istekleri saklar."""

    def __init__(self, *responses):
        self.responses, self.calls = list(responses), []

    def request(self, method, url, json=None, timeout=None, headers=None):
        self.calls.append({"method": method, "url": url, "json": json, "headers": headers})
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def reply(text, finish="stop"):
    return Resp(200, {"choices": [{"message": {"content": text}, "finish_reason": finish}]})


def make(*responses, key="test-key"):
    s = Session(*responses)
    return llm.APILLM(model="m1", base_url="https://api.example/v1/", api_key=key, session=s), s


class Answer(BaseModel):
    action: str
    minutes: int


USER = [{"role": "user", "content": "selam"}]


def test_chat_sends_model_sampling_and_key_header():
    m, s = make(reply("  Merhaba  "))
    assert m.chat(USER, profile="soru") == "Merhaba"
    call = s.calls[0]
    assert call["url"] == "https://api.example/v1/chat/completions"
    assert call["headers"]["Authorization"] == "Bearer test-key"
    body, o = call["json"], config.SAMPLING["soru"]
    assert body["model"] == "m1" and body["messages"] == USER
    assert (body["temperature"], body["top_p"], body["top_k"]) == (o["temperature"], o["top_p"], o["top_k"])
    assert body["max_tokens"] == o["num_predict"]
    assert body["thinking"] is False          # varsayılan ek alan: düşünmeyi kapat


def test_thinking_text_is_removed_and_an_empty_cut_answer_is_retried():
    m, s = make(reply("<think>uzun bir düşünce", finish="length"), reply("<think>kısa</think>Tamam"))
    assert m.chat(USER) == "Tamam"
    assert s.calls[1]["json"]["max_tokens"] >= 2048


def test_structured_reads_fenced_json_and_asks_again_after_invalid_json():
    m, s = make(reply('```json\n{"action": "move", "minutes": "çok"}\n```'),
                reply('Cevap: {"action": "move", "minutes": 30}'))
    assert m.structured(USER, Answer) == Answer(action="move", minutes=30)
    fmt = s.calls[0]["json"]["response_format"]
    assert fmt["type"] == "json_schema" and fmt["json_schema"]["schema"]["title"] == "Answer"
    assert "invalid" in s.calls[1]["json"]["messages"][-1]["content"]


def test_structured_falls_back_when_json_schema_is_not_supported():
    m, s = make(Resp(400, None, "response_format json_schema not supported"),
                reply('{"action": "keep", "minutes": 0}'),
                reply('{"action": "rest", "minutes": 5}'))
    assert m.structured(USER, Answer).action == "keep"
    second = s.calls[1]["json"]
    assert second["response_format"] == {"type": "json_object"}
    assert "JSON schema" in second["messages"][0]["content"]       # şema talimat olarak eklendi
    assert m.structured(USER, Answer).action == "rest"              # bir kez öğrendi: doğrudan json_object
    assert s.calls[2]["json"]["response_format"] == {"type": "json_object"}


def test_unknown_optional_fields_are_dropped_once():
    m, s = make(Resp(422, None, '{"detail": "Extra inputs are not permitted: thinking"}'), reply("a"), reply("b"))
    assert m.chat(USER) == "a"
    assert "thinking" not in s.calls[1]["json"] and "top_k" not in s.calls[1]["json"]
    assert m.chat(USER) == "b"
    assert "thinking" not in s.calls[2]["json"]


def test_other_errors_become_llm_errors():
    m, _ = make(Resp(401, None, "invalid api key"))
    with pytest.raises(llm.LLMError):
        m.chat(USER)
    m, _ = make(ConnectionError("ağ yok"))
    with pytest.raises(llm.LLMError):
        m.chat(USER)


def test_missing_key_never_calls_the_api():
    m, s = make(key="")
    with pytest.raises(llm.LLMError, match="WELLCREW_API_KEY"):
        m.chat(USER)
    assert m.status()["api"] is False
    assert s.calls == []


def test_embed_sends_batches_and_keeps_order():
    def batch(start, n):
        return Resp(200, {"data": [{"index": i, "embedding": [float(start + i)]} for i in reversed(range(n))]})
    m, s = make(batch(0, 32), batch(32, 8))
    assert m.embed([f"t{i}" for i in range(40)]) == [[float(i)] for i in range(40)]
    assert [len(c["json"]["input"]) for c in s.calls] == [32, 8]
    assert s.calls[0]["json"]["model"] == config.API_EMBED_MODEL
    assert s.calls[0]["url"].endswith("/embeddings")


def test_status_only_reads_the_model_list_and_never_shows_the_key():
    m, s = make(Resp(200, {"data": [{"id": "m1"}, {"id": config.API_EMBED_MODEL}]}))
    st = m.status()
    assert st["api"] and st["model"] and st["embed"] and not st["ollama"]
    assert s.calls[0]["method"] == "GET" and s.calls[0]["url"].endswith("/models")
    m, _ = make(Resp(200, {"data": [{"id": "baska-model"}]}))
    assert m.status()["model"] is False
    m, _ = make(Resp(403, None, "terms_not_accepted"))
    st = m.status()
    assert st["api"] is False and "403" in st["error"]
    assert "test-key" not in json.dumps(st)


def test_get_llm_uses_the_api_model_when_selected(monkeypatch):
    monkeypatch.setattr(config, "FAKE_LLM", False)
    monkeypatch.setattr(config, "LLM_PROVIDER", "api")
    llm.get_llm.cache_clear()
    try:
        m = llm.get_llm("gemma3:12b")           # Ayarlar'daki Ollama model adı API'de kullanılmaz
        assert isinstance(m, llm.APILLM) and m.model == config.API_MODEL and not m.is_fake
    finally:
        llm.get_llm.cache_clear()


def test_env_file_fills_only_missing_values(tmp_path, monkeypatch):
    for name in ("WELLCREW_TEST_A", "WELLCREW_TEST_C"):
        monkeypatch.setenv(name, "x")           # testten sonra eski hâline dönsün diye önce kaydedilir
        monkeypatch.delenv(name)
    monkeypatch.setenv("WELLCREW_TEST_B", "zaten")
    f = tmp_path / ".env"
    f.write_text('# yorum\nWELLCREW_TEST_A="bir"\nexport WELLCREW_TEST_B=iki\nWELLCREW_TEST_C=uc=3\nbozuk satir\n',
                 encoding="utf-8")
    config.load_env_file(f)
    assert os.environ["WELLCREW_TEST_A"] == "bir"
    assert os.environ["WELLCREW_TEST_B"] == "zaten"
    assert os.environ["WELLCREW_TEST_C"] == "uc=3"
    config.load_env_file(tmp_path / "yok.env")  # dosya yoksa sessizce geçer
