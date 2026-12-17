import os

import pytest

from backend import config


@pytest.fixture(autouse=True)
def no_real_ai_server(monkeypatch):
    """Tests never send anything to the company AI server set in .env. Tests of the server use a
    stand-in (tests/test_ai_server.py); RUN_AI_TESTS=1 keeps the real settings for the slow AI tests."""
    if not os.getenv("RUN_AI_TESTS"):
        monkeypatch.setattr(config, "AI_BASE_URL", "")
        monkeypatch.setattr(config, "AI_MODEL", "")
