"""Dil modeli bağlantısı (llm.py): modele giden istek ve gelen cevabın okunması. Model yerine bu dosyadaki küçük
sunucu cevap verir; internete çıkılmaz."""
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from langchain_core.tools import tool
from pydantic import BaseModel

from wellcrew import config, llm

USER = [{"role": "user", "content": "selam"}]


class Answer(BaseModel):
    action: str
    minutes: int


@pytest.fixture
def server(monkeypatch):
    """replies: sırayla dönecek cevaplar; calls: gelen istekler."""
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            srv.calls.append((self.path, self.headers, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            message = srv.replies.pop(0)
            message = {"role": "assistant", "content": message} if isinstance(message, str) else message
            body = json.dumps({"id": "1", "object": "chat.completion", "created": 1, "model": "m1", "choices": [
                {"index": 0, "message": message, "finish_reason": "stop"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"object": "list", "data": [{"id": "m1", "object": "model"}]}).encode())

        def log_message(self, *args):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.replies, srv.calls = [], []
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(config, "LLM_PROVIDER", "api")
    monkeypatch.setattr(config, "API_BASE_URL", f"http://127.0.0.1:{srv.server_port}/v1")
    monkeypatch.setattr(config, "API_KEY", "test-key")
    monkeypatch.setattr(config, "API_MODEL", "m1")
    llm.chat_model.cache_clear()
    yield srv
    srv.shutdown()
    llm.chat_model.cache_clear()


def test_chat_sends_sampling_settings_and_key(server):
    server.replies = ["<think>hmm</think>  Merhaba "]
    assert llm.LLM().chat(USER, profile="soru") == "Merhaba"            # düşünce kısmı kullanıcıya gitmez
    path, headers, body = server.calls[0]
    s = config.SAMPLING["soru"]
    assert path == "/v1/chat/completions" and headers["Authorization"] == "Bearer test-key"
    assert (body["temperature"], body["top_p"], body["top_k"]) == (s["temperature"], s["top_p"], s["top_k"])
    assert body["thinking"] is False
    server.replies = ["thought\nTamam, taşıdım."]                         # Gemma'nın başa bıraktığı not da gitmez
    assert llm.LLM().chat(USER) == "Tamam, taşıdım."


def test_structured_asks_for_a_form_and_retries_once(server):
    server.replies = ["olmadı", '{"action": "koşu", "minutes": 30}']
    r = llm.LLM().structured(USER, Answer)
    assert (r.action, r.minutes) == ("koşu", 30)
    assert server.calls[0][2]["response_format"]["json_schema"]["name"] == "Answer"
    assert "invalid" in server.calls[1][2]["messages"][-1]["content"]
    server.replies = ["olmadı", "yine olmadı"]
    with pytest.raises(llm.LLMError):
        llm.LLM().structured(USER, Answer)


def test_no_more_requests_at_once_than_the_provider_allows(server):
    """25 Aralık: EVREN sınırı 2 isteğe indirdi; fazlası 429 alıyor ve koç hazır cümleye düşüyordu."""
    busy, most, lock = 0, 0, threading.Lock()

    class Slow(list):
        def pop(self, i):
            nonlocal busy, most
            with lock:
                busy += 1
                most = max(most, busy)
            time.sleep(0.1)
            with lock:
                busy -= 1
            return "Merhaba"

    server.replies = Slow()
    with ThreadPoolExecutor(6) as pool:
        answers = list(pool.map(lambda _: llm.LLM().chat(USER), range(6)))
    assert answers == ["Merhaba"] * 6 and most == config.API_PARALLEL


def test_model_can_choose_a_tool(server):
    @tool
    def move_workout(event_id: str, new_start: str) -> str:
        """Move a workout."""

    server.replies = [{"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "type": "function", "function": {
        "name": "move_workout", "arguments": '{"event_id": "7", "new_start": "2026-12-24T20:00"}'}}]}]
    answer = llm.LLM().bind_tools([move_workout]).invoke(USER)
    assert answer.tool_calls[0]["name"] == "move_workout" and answer.tool_calls[0]["args"]["event_id"] == "7"
    assert server.calls[0][2]["tools"][0]["function"]["description"] == "Move a workout."


def test_status_and_fake_model(server, monkeypatch):
    assert llm.LLM().status() == {"ok": True, "model": "m1"}
    monkeypatch.setattr(config, "API_MODEL", "listede-yok")                    # listede yok ama sunucu çalışıyor
    assert llm.LLM().status()["ok"] is True
    monkeypatch.setattr(config, "API_BASE_URL", "http://127.0.0.1:9/v1")       # kapalı adres
    llm.chat_model.cache_clear()
    assert llm.LLM().status()["ok"] is False
    monkeypatch.setattr(config, "FAKE_LLM", True)
    assert llm.get_llm().is_fake
