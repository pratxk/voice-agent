"""Local TTS: tiny-voca (4.5M params, ONNX, CPU, ~50-200 ms per sentence). English only.
HybridTTS speaks English sentences with tiny-voca (free) and sends only Devanagari sentences to a fallback
(Cartesia via LiveKit credits), because tiny-voca skips non-Latin text and garbles romanized Hindi.
Model: uv run hf download n4ze3m/tiny-voca --include "config.json" "onnx/*" "phonemizer/*" --local-dir models/tiny-voca
"""
import asyncio
import os
import re
import uuid
from functools import lru_cache

import numpy as np
from livekit.agents import DEFAULT_API_CONNECT_OPTIONS, APIConnectOptions, tts

from core import config

SAMPLE_RATE = 24000
VOICES = {"F2": 0, "M2": 1}
_DEVANAGARI = re.compile(r"[ऀ-ॿ]")
_SENTENCE = re.compile(r"(?<=[.!?])\s+")
RESPELL = {r"\bKgen\b": "Kay-jen"}  # words the English phonemizer gets wrong ("Kgen" -> "Kagan")


@lru_cache(maxsize=1)
def _model():
    os.environ.setdefault("DIZIONE_DATA", str(config.TINYVOCA_DIR / "phonemizer"))
    import dizione
    import onnxruntime as ort
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 4
    return dizione, ort.InferenceSession(str(config.TINYVOCA_DIR / "onnx" / "model.onnx"), opts,
                                         providers=["CPUExecutionProvider"])


def synth(text: str, voice: str = "F2", speed: float = 1.0) -> np.ndarray:
    """Text -> int16 PCM at 24 kHz. Sentences one by one (model cap: 512 tokens / 32 s)."""
    dizione, sess = _model()
    for pat, rep in RESPELL.items():
        text = re.sub(pat, rep, text)
    one = lambda v: np.array([v], dtype=np.float32)
    parts = []
    for s in _SENTENCE.split(text.strip()):
        s = s if s[-1:] in ".!?" else s + "."  # without a final mark the last word breaks off
        try:
            p = dizione.phonemize(s)
        except ValueError:  # nothing pronounceable (symbols, other scripts)
            continue
        audio = sess.run(None, {"tokens": np.array([p.ids], dtype=np.int64),
                                "stress": np.array([p.stress], dtype=np.int64),
                                "voice": np.array([VOICES[voice]], dtype=np.int64),
                                "speed": one(speed), "pitch_shift": one(0.0), "pitch_range": one(1.0)})[0][0]
        parts.append(audio * min(1.0, 0.99 / max(float(np.abs(audio).max()), 1e-6)))  # can peak above 1.0
    if not parts:
        return np.zeros(0, dtype=np.int16)
    return (np.concatenate(parts) * 32767).astype(np.int16)


class TinyVocaTTS(tts.TTS):
    def __init__(self, voice: str = "F2", speed: float = 1.0):
        super().__init__(capabilities=tts.TTSCapabilities(streaming=False), sample_rate=SAMPLE_RATE, num_channels=1)
        self.voice, self.speed = voice, speed

    @property
    def model(self) -> str:
        return "tiny-voca"

    @property
    def provider(self) -> str:
        return "local"

    def synthesize(self, text: str, *, conn_options: APIConnectOptions = DEFAULT_API_CONNECT_OPTIONS):
        return _Chunk(tts=self, input_text=text, conn_options=conn_options)

    def prewarm(self) -> None:
        _model()


class _Chunk(tts.ChunkedStream):
    async def _run(self, output_emitter: tts.AudioEmitter) -> None:
        t: TinyVocaTTS = self._tts  # type: ignore[assignment]
        pcm = await asyncio.to_thread(synth, self.input_text, t.voice, t.speed)
        output_emitter.initialize(request_id=uuid.uuid4().hex, sample_rate=SAMPLE_RATE, num_channels=1,
                                  mime_type="audio/pcm")
        output_emitter.push(pcm.tobytes())
        output_emitter.flush()


class HybridTTS(tts.TTS):
    """Per sentence (the session's StreamAdapter splits them): Devanagari -> hindi_tts, else tiny-voca."""

    def __init__(self, local: TinyVocaTTS, hindi_tts: tts.TTS | None):
        super().__init__(capabilities=tts.TTSCapabilities(streaming=False), sample_rate=SAMPLE_RATE, num_channels=1)
        self.local, self.hindi = local, hindi_tts

    @property
    def model(self) -> str:
        return "tiny-voca+hindi-fallback"

    @property
    def provider(self) -> str:
        return "hybrid"

    def synthesize(self, text: str, *, conn_options: APIConnectOptions = DEFAULT_API_CONNECT_OPTIONS):
        if self.hindi is not None and _DEVANAGARI.search(text):
            return self.hindi.synthesize(text, conn_options=conn_options)
        return self.local.synthesize(text, conn_options=conn_options)

    def prewarm(self) -> None:
        self.local.prewarm()
