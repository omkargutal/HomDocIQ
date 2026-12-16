"""Company AI server (OpenAI-style) with the local model as backup. A stand-in server is used."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from backend import config
from backend.ai import llm, ollama_client
from backend.validation.schema_validator import ClassificationAnswer

GOOD = {"document_type": "Closing Disclosure (CD)", "confidence": "High", "topic": "made-up loan closing",
        "evidence": ["Disbursement Date"]}


@pytest.fixture
def server(monkeypatch):
    state = {"mode": "ok", "seen": []}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            state["seen"].append((self.path, self.headers.get("Authorization"), body))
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
    yield state
    httpd.shutdown()


def test_server_answers_first(server):
    llm.reset_used()
    answer = llm.ask("classify", "made-up text", ClassificationAnswer)
    assert answer.document_type == "Closing Disclosure (CD)" and answer.topic == "made-up loan closing"
    path, auth, body = server["seen"][0]
    assert path == "/v1/chat/completions" and auth == "Bearer made-up-key" and body["model"] == "qwen-test"
    assert llm.used() == ["qwen-test (company server)"]


def test_server_without_schema_support(server):
    server["mode"] = "no_schema"
    assert llm.ask("classify", "made-up text", ClassificationAnswer).topic == "made-up loan closing"
    assert "response_format" not in server["seen"][1][2]


def test_local_takes_over_when_server_is_down(server):
    server["mode"] = "down"
    llm.reset_used()
    for _ in range(4):
        assert llm.ask("classify", "made-up text", ClassificationAnswer).topic == "local"
    assert len(server["seen"]) == 3                     # after 3 failures the server is paused for 5 minutes
    assert llm.used() == ["qwen3.5:9b (local)"] * 4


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
