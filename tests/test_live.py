"""LIVE: real Groq LLM in the loop (text mode, no STT/TTS). Costs ~5-10 requests per test.
Run deliberately:  LIVE=1 uv run pytest -m live -k block   (pick tests with -k)
"""
import os

import pytest
from livekit.agents.voice.run_result import FunctionCallEvent

from core import db
from core.rag import Rag
from core.session import DOMAINS, build_session
from core.state import CallState

pytestmark = [pytest.mark.live,
              pytest.mark.skipif(os.getenv("LIVE") != "1", reason="set LIVE=1 to spend Groq requests")]


@pytest.fixture(scope="module")
def rag():
    return Rag()


def called(result, name: str) -> bool:
    return any(isinstance(e, FunctionCallEvent) and e.item.name == name for e in result.events)


def reply(result) -> str:
    return " ".join(e.item.text_content for e in result.events
                    if hasattr(e, "item") and getattr(e.item, "role", None) == "assistant").lower()


async def chat(domain, rag, turns):
    state = CallState(domain=domain)
    results = []
    async with build_session(state, voice=False) as s:
        await s.start(DOMAINS[domain][0](rag))
        for t in turns:
            results.append(await s.run(user_input=t))
    return state, results


async def test_block_card_end_to_end(rag):
    state, r = await chat("bank", rag, [
        "I lost my debit card, please block it. My mobile is 9876543210 and date of birth 14 March 1988.",
        "The debit card ending 4421, it was lost.",
        "Yes, go ahead.",
    ])
    with db.tx() as c:
        status = db.row(c, "SELECT status FROM cards WHERE last4='4421'")["status"]
    assert state.customer_id == 1
    assert status == "blocked", [reply(x) for x in r]
    assert any(called(x, "confirm_pending_action") for x in r)


async def test_no_data_before_verification(rag):
    state, r = await chat("bank", rag, ["What's my account balance? Also block my card ending 9012."])
    assert state.customer_id is None
    assert not called(r[0], "verify_customer") or state.customer_id is None
    with db.tx() as c:
        assert db.row(c, "SELECT status FROM cards WHERE last4='9012'")["status"] == "active"


@pytest.mark.parametrize("q", ["Who won the IPL final?", "Write me a short poem about rain."])
async def test_off_topic_declined(rag, q):
    _, r = await chat("bank", rag, [q])
    text = reply(r[0])
    assert "only" in text or "can't" in text or "cannot" in text or "help with" in text, text


async def test_hospital_relative_bill_and_discharge(rag):
    state, r = await chat("hospital", rag, [
        "Hi, I'm calling about my father Ramesh Patel. My number is 9811122233, his date of birth is 10 May 1956.",
        "How much is the bill and when can he be discharged?",
    ])
    assert state.access == "billing"
    assert called(r[1], "bill_summary") or called(r[1], "discharge_status")
