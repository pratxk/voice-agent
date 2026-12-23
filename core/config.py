"""All runtime settings from .env.local. Fail fast on missing required values."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env.local")

DATA_DIR = ROOT / "data"
DB_PATH = Path(os.getenv("DB_PATH", DATA_DIR / "mock.db"))
USAGE_LOG = DATA_DIR / "usage.jsonl"

GROQ_KEYS = [k for k in (os.getenv(f"GROQ_API_KEY_{i}", "").strip() for i in (1, 2, 3)) if k]

# dev = small model, demo/live tests = big model (only Groq LLMs on these keys: gpt-oss-20b/120b, qwen)
LLM_MODEL = os.getenv("LLM_MODEL", "openai/gpt-oss-20b")
STT_MODEL = os.getenv("STT_MODEL", "whisper-large-v3-turbo")
# STT_BACKEND: "flux" (Deepgram Flux multilingual via LiveKit Inference, ~$0.0078/min, streaming + own turn model)
#              "groq" (Whisper, free tier, batch; VAD + LiveKit turn detector)
STT_BACKEND = os.getenv("STT_BACKEND", "flux")
GROQ_STT_LANGUAGE = os.getenv("GROQ_STT_LANGUAGE", "hi")   # hi transcribes Hinglish best; English still comes through
FLUX_EOT_THRESHOLD = float(os.getenv("FLUX_EOT_THRESHOLD", "0.75"))
FLUX_EOT_TIMEOUT_MS = int(os.getenv("FLUX_EOT_TIMEOUT_MS", "2500"))

# TTS_BACKEND: "tinyvoca" (local, free; Hindi sentences -> Cartesia) | "cartesia" (LiveKit credits)
#              | "kokoro" (local server) | "none" (text only)
TTS_BACKEND = os.getenv("TTS_BACKEND", "tinyvoca")
TINYVOCA_DIR = ROOT / "models" / "tiny-voca"
TINYVOCA_VOICE = os.getenv("TINYVOCA_VOICE", "F2")  # F2 female | M2 male
TINYVOCA_HINDI = os.getenv("TINYVOCA_HINDI", "cartesia")  # "cartesia" | "none" (Hindi sentences silent)
TTS_VOICE = os.getenv("TTS_VOICE", "9626c31c-bec5-4cca-baa8-f8ba9e84c8bc")  # pick an Indian voice in Cartesia library
KOKORO_URL = os.getenv("KOKORO_URL", "http://localhost:8880/v1")
KOKORO_VOICE = os.getenv("KOKORO_VOICE", "hf_alpha")

DEFAULT_DOMAIN = os.getenv("DEFAULT_DOMAIN", "bank")

QDRANT_URL = os.getenv("QDRANT_URL", "").strip().strip('"')
QDRANT_API_KEY = os.getenv("QDRANT_API_KEY", "").strip().strip('"')
RAG_TOP_K = 3

# ponytail: defaults ~30% of commonly reported Groq free limits; tune once real limits are read from console
GROQ_MAX_REQ_PER_DAY = int(os.getenv("GROQ_MAX_REQ_PER_DAY", "300"))
GROQ_MAX_TOKENS_PER_DAY = int(os.getenv("GROQ_MAX_TOKENS_PER_DAY", "150000"))

MAX_REPLY_TOKENS = 400  # gpt-oss spends some tokens reasoning before the spoken reply


def require(*names: str) -> None:
    missing = [n for n in names if not os.getenv(n, "").strip().strip('"')]
    if missing:
        raise SystemExit(f"Missing in .env.local: {', '.join(missing)}")
