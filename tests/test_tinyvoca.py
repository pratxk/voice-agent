"""Offline: local tiny-voca TTS through the LiveKit TTS interface, and Hindi routing. No network."""
import pytest
from livekit.agents import tts

from core import config
from core.tinyvoca import HybridTTS, TinyVocaTTS

pytestmark = pytest.mark.skipif(not (config.TINYVOCA_DIR / "onnx" / "model.onnx").exists(),
                                reason="tiny-voca model not downloaded")


async def frames_seconds(stream) -> float:
    n = 0
    async with stream:
        async for ev in stream:
            n += ev.frame.samples_per_channel
    return n / 24000


async def test_tinyvoca_speaks_english():
    secs = await frames_seconds(TinyVocaTTS().synthesize("Your card ending four four two one is blocked."))
    assert 1.5 < secs < 8


async def test_hybrid_routes_devanagari_to_hindi_tts():
    seen = []

    class FakeHindi(TinyVocaTTS):  # records what it was asked to say
        def synthesize(self, text, **kw):
            seen.append(text)
            return super().synthesize("Hindi.", **kw)

    h = HybridTTS(TinyVocaTTS(), FakeHindi())
    await frames_seconds(h.synthesize("Your card is blocked."))
    await frames_seconds(h.synthesize("आपका card block हो गया है।"))
    assert seen == ["आपका card block हो गया है।"]
