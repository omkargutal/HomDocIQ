"""Company AI server (OpenAI-style): retries, pausing, limits on calls at once. A stand-in server is used."""
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from backend import config
from backend.ai import llm, ollama_client
from backend.validation.schema_validator import ClassificationAnswer

GOOD = {"document_type": "Closing Disclosure (CD)", "confidence": "High", "topic": "made-up loan closing",
        "evidence": ["Disbursement Date"]}


@pytest.fixture
def server(monkeypatch):
    state = {"mode": "ok", "seen": [], "busy": 0, "now": 0, "most": 0}
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            state["seen"].append((self.path, self.headers.get("Authorization"), body))
            if state["busy"]:                    # answers "busy" this many times, then works
                state["busy"] -= 1
                self.send_response(503)
                self.end_headers()
                return
            if state["mode"] == "slow":
                with lock:
                    state["now"] += 1
                    state["most"] = max(state["most"], state["now"])
                threading.Event().wait(0.1)      # not time.sleep: the tests switch that off
                with lock:
                    state["now"] -= 1
            if state["mode"] == "down":
                self.send_response(503)
                self.end_headers()
                return
            if state["mode"] == "no_schema" and "response_format" in body:
                self.send_response(400)
                self.end_headers()
                return
            content = "<think>x</think>```json\n" + json.dumps(GOOD) + "\n```"
            out = json.dumps({"choices": [{"message": {"content": content}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    monkeypatch.setattr(config, "AI_BASE_URL", f"http://127.0.0.1:{httpd.server_port}/v1")
    monkeypatch.setattr(config, "AI_API_KEY", "made-up-key")
    monkeypatch.setattr(config, "AI_MODEL", "qwen-test")
    monkeypatch.setattr(config, "AI_PROVIDER", "auto")
    monkeypatch.setattr(llm, "_server_down_until", 0.0)
    monkeypatch.setattr(llm, "_failures", 0)
    monkeypatch.setattr(ollama_client, "ask", lambda *a, **k: ClassificationAnswer(**{**GOOD, "topic": "local"}))
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)       # no waiting between tries
    yield state
    httpd.shutdown()


def test_server_answers_first(server):
    llm.reset_used()
    answer = llm.ask("classify", "made-up text", ClassificationAnswer)
    assert answer.label == "Loan documents (Closing Disclosure)" and answer.topic == "made-up loan closing"
    path, auth, body = server["seen"][0]
    assert path == "/v1/chat/completions" and auth == "Bearer made-up-key" and body["model"] == "qwen-test"
    assert llm.used() == ["qwen-test (company server)"]


def test_server_without_schema_support(server):
    server["mode"] = "no_schema"
    assert llm.ask("classify", "made-up text", ClassificationAnswer).topic == "made-up loan closing"
    assert "response_format" not in server["seen"][1][2]


def test_busy_server_is_tried_again(server):
    server["busy"] = 2
    llm.reset_used()
    assert llm.ask("classify", "made-up text", ClassificationAnswer).topic == "made-up loan closing"
    assert len(server["seen"]) == 3
    assert llm.used() == ["qwen-test (company server)"]


def test_server_down_is_not_swapped_for_the_slow_local_model(server, monkeypatch):
    """auto mode: a failing server gives an error (the document is tried again in a later run);
    after many failures in a row calls pause instead of waiting on the server each time."""
    server["mode"] = "down"
    monkeypatch.setattr(config, "AI_CONCURRENCY", 1)
    monkeypatch.setattr(config, "AI_RETRIES", 3)
    for _ in range(3):
        with pytest.raises(ollama_client.AIError, match="503"):
            llm.ask("classify", "made-up text", ClassificationAnswer)
    assert len(server["seen"]) == 9                     # 3 tries each
    with pytest.raises(ollama_client.AIError, match="paused"):
        llm.ask("classify", "made-up text", ClassificationAnswer)
    assert len(server["seen"]) == 9


def test_local_model_when_no_server_is_set_up(server, monkeypatch):
    monkeypatch.setattr(config, "AI_BASE_URL", "")
    llm.reset_used()
    assert llm.ask("classify", "made-up text", ClassificationAnswer).topic == "local"
    assert llm.used() == ["qwen3.5:9b (local)"]


def test_calls_at_once_are_capped(server, monkeypatch):
    server["mode"] = "slow"
    monkeypatch.setattr(llm, "_in_flight", threading.BoundedSemaphore(3))
    with ThreadPoolExecutor(10) as pool:
        answers = list(pool.map(lambda _: llm.ask("classify", "made-up text", ClassificationAnswer), range(12)))
    assert len(answers) == 12 and 1 < server["most"] <= 3


def test_server_only_mode_reports_errors(server, monkeypatch):
    server["mode"] = "down"
    monkeypatch.setattr(config, "AI_PROVIDER", "server")
    with pytest.raises(ollama_client.AIError, match="503"):
        llm.ask("classify", "made-up text", ClassificationAnswer)


def test_named_http_exception_only(monkeypatch):
    monkeypatch.setattr(config, "AI_ALLOW_HTTP", {"8.8.4.4"})
    llm._check_server_url("http://8.8.4.4:30216/v1")
    with pytest.raises(ollama_client.AIError):
        llm._check_server_url("http://8.8.8.8:30216/v1")


def test_public_http_address_is_refused(server, monkeypatch):
    monkeypatch.setattr(config, "AI_BASE_URL", "http://example.com/v1")
    monkeypatch.setattr(config, "AI_PROVIDER", "server")
    with pytest.raises(ollama_client.AIError, match="https"):
        llm.ask("classify", "made-up text", ClassificationAnswer)
