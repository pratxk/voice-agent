"""Builds the AgentSession: STT backend + turn detection, Groq LLM (3-key failover), TTS, speech transforms,
turn counter, budget log and a per-call transcript log (data/calls/*.jsonl) for debugging mishearings."""
import json
import time

from livekit.agents import APIConnectOptions, AgentSession, inference, llm, stt
from livekit.agents.voice.agent_session import SessionConnectOptions
from livekit.plugins import groq

from core import budget, config
from core.speech import english_numbers
from core.state import CallState
from domains.bank import agents as bank
from domains.hospital import agents as hospital

DOMAINS = {
    "bank": (bank.BankVerifyAgent, bank.GREETING, bank.KEYTERMS),
    "hospital": (hospital.HospitalVerifyAgent, hospital.GREETING, hospital.KEYTERMS),
}


def make_llm(model: str | None = None) -> llm.LLM:
    if not config.GROQ_KEYS:
        raise SystemExit("No GROQ_API_KEY_1..3 in .env.local")
    llms = [groq.LLM(model=model or config.LLM_MODEL, api_key=k, temperature=0.2,
                     max_completion_tokens=config.MAX_REPLY_TOKENS, max_retries=0) for k in config.GROQ_KEYS]
    # key 1 rate-limited/exhausted -> key 2 -> key 3; sticky = stay on the working key
    return llms[0] if len(llms) == 1 else llm.FallbackAdapter(llms, sticky=True)


def make_stt_and_turns(vad, keyterms: list[str]) -> tuple[stt.STT, dict]:
    if config.STT_BACKEND == "flux":
        # streaming, per-segment Hindi/English detection, own acoustic+semantic end-of-turn model
        s = inference.STT("deepgram/flux-general-multi", language="multi", extra_kwargs={
            "language_hint": ["hi", "en"],
            "keyterm": keyterms,
            "eot_threshold": config.FLUX_EOT_THRESHOLD,     # higher = waits for more certainty the caller is done
            "eot_timeout_ms": config.FLUX_EOT_TIMEOUT_MS,   # silence cap; long enough for slow digit reading
        })
        return s, {"turn_detection": "stt"}
    # groq whisper: batch STT, VAD cuts utterances; fixed language beats auto-detect on short Hindi phrases
    stts = [groq.STT(model=config.STT_MODEL, api_key=k, language=config.GROQ_STT_LANGUAGE,
                     prompt="Kgen customer call. " + ", ".join(keyterms)) for k in config.GROQ_KEYS]
    return stt.FallbackAdapter(stts, vad=vad), {
        "turn_detection": inference.TurnDetector(),
        "endpointing": {"min_delay": 0.7, "max_delay": 4.0},
    }


def _cartesia(language: str) -> inference.TTS:
    return inference.TTS(model="cartesia/sonic-3", voice=config.TTS_VOICE, language=language, sample_rate=24000)


def make_tts():
    if config.TTS_BACKEND == "tinyvoca":
        from core.tinyvoca import HybridTTS, TinyVocaTTS
        hindi = _cartesia("hi") if config.TINYVOCA_HINDI == "cartesia" else None
        return HybridTTS(TinyVocaTTS(voice=config.TINYVOCA_VOICE), hindi)
    if config.TTS_BACKEND == "cartesia":
        return _cartesia("en")
    if config.TTS_BACKEND == "kokoro":
        from livekit.plugins import openai
        return openai.TTS(base_url=config.KOKORO_URL, api_key="not-needed", model="kokoro", voice=config.KOKORO_VOICE)
    return None


def _transcript_log(session: AgentSession, state: CallState) -> None:
    path = config.DATA_DIR / "calls" / f"{time.strftime('%Y%m%d-%H%M%S')}-{state.domain}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)

    def write(rec: dict) -> None:
        with path.open("a") as f:
            f.write(json.dumps({"t": round(time.time(), 2), **rec}, ensure_ascii=False) + "\n")

    @session.on("conversation_item_added")
    def _item(ev) -> None:
        if getattr(ev.item, "role", None) in ("user", "assistant"):
            write({"role": ev.item.role, "text": ev.item.text_content})

    @session.on("function_tools_executed")
    def _tools(ev) -> None:
        for call, out in ev.zipped():
            write({"tool": call.name, "args": call.arguments, "output": (out.output if out else "")[:500]})


def build_session(state: CallState, *, voice: bool, vad=None) -> AgentSession[CallState]:
    budget.check()
    kw: dict = {}
    if voice:
        s, turns = make_stt_and_turns(vad, DOMAINS[state.domain][2])
        kw = dict(stt=s, tts=make_tts(), vad=vad, turn_handling=turns,
                  tts_text_transforms=["filter_markdown", "filter_emoji", english_numbers])
    session = AgentSession[CallState](
        userdata=state, llm=make_llm(), max_tool_steps=5,
        # one retry per turn: the fallback adapter already tries all 3 keys; more retries just burn TPM
        conn_options=SessionConnectOptions(llm_conn_options=APIConnectOptions(max_retry=1, timeout=15)),
        **kw)

    @session.on("conversation_item_added")
    def _count_user_turns(ev) -> None:
        # public committed-message event: approval must come in a LATER user message than the read-back
        if getattr(ev.item, "role", None) == "user":
            state.user_turn += 1

    budget.attach(session)
    _transcript_log(session, state)
    return session
