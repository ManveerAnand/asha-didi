import pytest

from app.voice import gemini


@pytest.fixture(autouse=True)
def no_real_gemini_live(monkeypatch):
    """No test may open a real Gemini Live socket, even with keys in the shell; tests that need one fake it."""
    async def refuse(key):
        raise ConnectionError("real Gemini Live is blocked in tests")

    monkeypatch.setattr(gemini, "_connect", refuse)
    gemini.reset()
