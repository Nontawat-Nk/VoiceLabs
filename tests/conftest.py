import atexit
import os
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
temp = tempfile.TemporaryDirectory(prefix="VoiceLab Test ")
os.environ["VOICELAB_DATA"] = str(Path(temp.name) / "เสียง ทดสอบ")
os.environ["VOICELAB_MODELS"] = os.getenv("TEST_MODEL_DIR", str(root / "data" / "models"))

from backend.db import engine, migrate  # noqa: E402 - storage must be isolated before import

atexit.register(temp.cleanup)
atexit.register(engine.dispose)
migrate()
