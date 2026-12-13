import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
os.environ.update(
    HF_HUB_OFFLINE="1",
    HF_HUB_DISABLE_TELEMETRY="1",
    DO_NOT_TRACK="1",
    OTEL_SDK_DISABLED="true",
    TOKENIZERS_PARALLELISM="false",
    YTDLP_NO_PLUGINS="1",
)
DATA = (ROOT / os.getenv("VOICELAB_DATA", "data")).resolve()
MODELS = (ROOT / os.getenv("VOICELAB_MODELS", str(DATA / "models"))).resolve()
AUDIO = DATA / "audio"
for directory in (DATA, MODELS, AUDIO):
    directory.mkdir(parents=True, exist_ok=True)
