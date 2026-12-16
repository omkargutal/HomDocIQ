"""Choose the AI for each call: the company server first, the local Qwen (Ollama) as backup.

AI_PROVIDER in .env:
  auto    company server; if it cannot be reached or answers badly, the local model for that call
  server  company server only
  local   local model only (nothing leaves this Mac)

Document text goes only to the one server named in AI_BASE_URL (approved 16 Dec 2026: the
company's own server). The key is sent only to that server and is never logged.
"""
import ipaddress
import json
import re
import time
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel, ValidationError

from backend import config
from backend.ai import ollama_client
from backend.ai.ollama_client import SYSTEM, AIError

_used: list[str] = []                 # which model answered each call since reset_used()
_server_down_until = 0.0
_failures = 0


def reset_used() -> None:
    _used.clear()


def used() -> list[str]:
    return list(_used)


def server_configured() -> bool:
    return bool(config.AI_BASE_URL and config.AI_MODEL)


def _check_server_url(url: str) -> None:
    """https always; plain http only inside the company network (private address)."""
    parsed = urlparse(url)
    if parsed.scheme == "https" and parsed.hostname:
        return
    if parsed.scheme == "http" and parsed.hostname:
        host = parsed.hostname
        if host in config.AI_ALLOW_HTTP:      # explicit, named exception in .env
            return
        try:
            if ipaddress.ip_address(host).is_private:
                return
        except ValueError:
            if host.endswith((".local", ".lan", ".internal")) or host == "localhost":
                return
    raise AIError("AI server address must be https, or http on the company network")


def _json_from(text: str) -> dict:
    text = re.sub(r"(?s)<think>.*?</think>", "", text).strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text).strip()
    start, end = text.find("{"), text.rfind("}")
    return json.loads(text[start:end + 1] if start >= 0 else text)


def _ask_server(instruction: str, document: str, schema: type[BaseModel], max_tokens: int) -> BaseModel:
    _check_server_url(config.AI_BASE_URL)
    headers = {"Authorization": f"Bearer {config.AI_API_KEY}"} if config.AI_API_KEY else {}
    messages = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": f"{instruction}\n\n<document>\n{document}\n</document>"}]
    body = {"model": config.AI_MODEL, "messages": messages, "temperature": 0, "max_tokens": max_tokens,
            "response_format": {"type": "json_schema",
                                "json_schema": {"name": schema.__name__, "schema": schema.model_json_schema()}},
            "chat_template_kwargs": {"enable_thinking": False}}
    url = f"{config.AI_BASE_URL}/chat/completions"
    try:
        r = httpx.post(url, json=body, headers=headers, timeout=300, trust_env=False)
        if r.status_code == 400:      # server without schema support: ask for the JSON in words instead
            body.pop("response_format")
            body.pop("chat_template_kwargs")
            messages[1]["content"] = (f"{instruction}\nAnswer with JSON only, matching this schema: "
                                      f"{json.dumps(schema.model_json_schema())}\n\n<document>\n{document}\n</document>")
            r = httpx.post(url, json=body, headers=headers, timeout=300, trust_env=False)
        r.raise_for_status()
        return schema.model_validate(_json_from(r.json()["choices"][0]["message"]["content"]))
    except httpx.HTTPStatusError as exc:
        raise AIError(f"AI server answered {exc.response.status_code}") from None   # no URL or key in messages
    except httpx.HTTPError as exc:
        raise AIError(f"AI server unreachable: {type(exc).__name__}") from None
    except (KeyError, IndexError, TypeError, json.JSONDecodeError, ValidationError) as exc:
        raise AIError(f"AI answer unusable: {type(exc).__name__}") from None


def ask(instruction: str, document: str, schema: type[BaseModel], max_tokens: int = 900) -> BaseModel:
    global _server_down_until, _failures
    provider = config.AI_PROVIDER
    if provider in ("auto", "server") and server_configured() and time.time() >= _server_down_until:
        try:
            answer = _ask_server(instruction, document, schema, max_tokens)
            _failures = 0
            _used.append(f"{config.AI_MODEL} (company server)")
            return answer
        except AIError:
            _failures += 1
            if _failures >= 3:               # stop waiting on a server that is down; try again in 5 minutes
                _server_down_until, _failures = time.time() + 300, 0
            if provider == "server":
                raise
    elif provider == "server":
        raise AIError("Company AI server is not set up or is paused after errors")
    answer = ollama_client.ask(instruction, document, schema, max_tokens)
    _used.append(f"{config.OLLAMA_MODEL} (local)")
    return answer
