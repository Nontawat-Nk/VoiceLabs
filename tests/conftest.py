import atexit
import os
import tempfile
from pathlib import Path

import pytest

root = Path(__file__).resolve().parents[1]
temp = tempfile.TemporaryDirectory(prefix="VoiceLab Test ")
os.environ["VOICELAB_DATA"] = str(Path(temp.name) / "เสียง ทดสอบ")
os.environ["VOICELAB_MODELS"] = os.getenv("TEST_MODEL_DIR", str(root / "data" / "models"))

from backend.db import engine, migrate  # noqa: E402 - storage must be isolated before import

atexit.register(temp.cleanup)
atexit.register(engine.dispose)
migrate()


@pytest.fixture(autouse=True)
def isolated_youtube(monkeypatch, tmp_path):
    from backend.youtube_guard import guard

    monkeypatch.setattr(guard, "file", tmp_path / "cooldown.json")
    monkeypatch.setattr(guard, "delay", 0)
    monkeypatch.setattr(guard, "subtitle_delay", 0)
    monkeypatch.setattr(guard, "retries", 0)
    monkeypatch.setattr(guard, "cache", {})
    monkeypatch.setattr(guard, "last", None)
    monkeypatch.setattr(guard, "last_request", None)
    monkeypatch.setattr(guard, "until", 0)
    monkeypatch.setattr(guard, "strikes", 0)
