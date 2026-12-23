"""Voice agent. Terminal:  uv run agent.py console   (mic + speaker in this terminal)
Web:  uv run agent.py dev  +  uv run web.py  (pick bank/hospital in the browser; sent as job metadata)
Domain: job metadata {"domain": "..."}, else DEFAULT_DOMAIN in .env.local."""
import asyncio
import json
import logging

from livekit import agents
from livekit.agents import AgentServer, JobContext, JobProcess
from livekit.plugins import silero

from core import config
from core.rag import Rag
from core.session import DOMAINS, build_session
from core.state import CallState

log = logging.getLogger("voice-agent")


def prewarm(proc: JobProcess) -> None:
    proc.userdata["vad"] = silero.VAD.load()
    proc.userdata["rag"] = Rag()  # loads both local embedders once per process


server = AgentServer(setup_fnc=prewarm)


def pick_domain(metadata: str | None) -> str:
    try:
        d = json.loads(metadata or "{}").get("domain")
    except ValueError:
        d = None
    return d if d in DOMAINS else config.DEFAULT_DOMAIN


@server.rtc_session(agent_name="support-agent")
async def entry(ctx: JobContext) -> None:
    domain = pick_domain(ctx.job.metadata)
    agent_cls, greeting, _ = DOMAINS[domain]
    state = CallState(domain=domain)
    session = build_session(state, voice=True, vad=ctx.proc.userdata["vad"])
    log.info("session start domain=%s llm=%s tts=%s", domain, config.LLM_MODEL, config.TTS_BACKEND)

    @session.on("function_tools_executed")
    def _show_tools(ev) -> None:  # web UI shows tool calls under the transcript (topic "tools")
        calls = [{"name": c.name, "args": c.arguments, "output": (o.output if o else "")[:300]} for c, o in ev.zipped()]
        asyncio.create_task(ctx.room.local_participant.send_text(json.dumps(calls), topic="tools"))

    await session.start(room=ctx.room, agent=agent_cls(ctx.proc.userdata["rag"]))
    await session.generate_reply(instructions=greeting)


if __name__ == "__main__":
    agents.cli.run_app(server)
