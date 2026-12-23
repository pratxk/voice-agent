"""Text chat with the real agent in this terminal. No LiveKit room, no STT/TTS - only Groq LLM calls.

  uv run chat.py bank          uv run chat.py hospital
Commands: /state (call state)  /reset (fresh DB)  /quit
"""
import asyncio
import json
import logging
import sys

from livekit.agents import ChatMessage
from livekit.agents.voice.run_result import FunctionCallEvent, FunctionCallOutputEvent

from core import budget, config, db
from core.rag import Rag
from core.session import DOMAINS, build_session
from core.state import CallState

DIM, CYAN, YEL, RST = "\033[2m", "\033[36m", "\033[33m", "\033[0m"


def show(events) -> None:
    for ev in events:
        if isinstance(ev, FunctionCallEvent):
            print(f"{DIM}  ⚙ {ev.item.name}({ev.item.arguments}){RST}")
        elif isinstance(ev, FunctionCallOutputEvent):
            out = ev.item.output
            print(f"{DIM}    → {out[:300]}{'…' if len(out) > 300 else ''}{RST}")
        elif hasattr(ev, "item") and isinstance(ev.item, ChatMessage) and ev.item.role == "assistant":
            print(f"{CYAN}agent:{RST} {ev.item.text_content}")


async def main(domain: str) -> None:
    logging.basicConfig(level=logging.WARNING)
    if not config.DB_PATH.exists():
        db.seed()
    agent_cls, greeting, _ = DOMAINS[domain]
    state = CallState(domain=domain)
    rag = Rag()
    print(f"{DIM}domain={domain} llm={config.LLM_MODEL} keys={len(config.GROQ_KEYS)} | {budget.today()}{RST}")
    async with build_session(state, voice=False) as session:
        await session.start(agent_cls(rag))
        show((await session.run(user_input=f"[call connected] {greeting}")).events)
        while True:
            try:
                text = input(f"{YEL}you:{RST} ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if not text:
                continue
            if text == "/quit":
                break
            if text == "/state":
                print(json.dumps({k: str(v) for k, v in vars(state).items()}, indent=2))
                continue
            if text == "/reset":
                db.seed()
                print(f"{DIM}db reseeded{RST}")
                continue
            try:
                show((await session.run(user_input=text)).events)
            except Exception as e:  # show provider errors (e.g. all keys rate-limited) without killing the chat
                print(f"{YEL}error:{RST} {e}")
    print(f"{DIM}usage today: {dict(budget.today())}{RST}")


if __name__ == "__main__":
    d = sys.argv[1] if len(sys.argv) > 1 else config.DEFAULT_DOMAIN
    if d not in DOMAINS:
        raise SystemExit(f"domain must be one of {list(DOMAINS)}")
    asyncio.run(main(d))
