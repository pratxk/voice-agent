# Kgen voice support agent (bank + hospital)

Voice/chat agent that verifies callers, reads their real (mock) records, takes actions with consent, answers
policy questions from a knowledge base, and refuses anything off-topic. Free stack: Groq (3 keys, auto failover),
LiveKit Agents, Silero VAD, local embeddings, Qdrant Cloud free, SQLite mock backend.

Docs: [PRD](docs/PRD.md) · [Tech spec](docs/TECH_SPEC.md)

## Run

```bash
uv sync
uv run python -m core.db          # seed data/mock.db (also auto on first chat)
uv run python ingest.py           # KB markdown -> Qdrant (re-run after editing domains/*/kb)
uv run hf download n4ze3m/tiny-voca --include "config.json" "onnx/*" "phonemizer/*" --local-dir models/tiny-voca  # local TTS, ~27 MB

uv run chat.py bank               # text chat in terminal: LLM only, no STT/TTS
uv run chat.py hospital
uv run agent.py console           # voice in terminal (mic + speaker)

uv run agent.py dev               # web: terminal 1, agent worker connected to LiveKit Cloud
uv run web.py                     # web: terminal 2, open http://localhost:8765, pick bank or hospital
```

Web page shows live transcript (both sides), agent state, and every tool call with its result.

Chat commands: `/state` (verification, pending action, receipts), `/reset` (fresh DB), `/quit`.
Tool calls and their results are printed dim under each reply.

## Demo callers

| Domain | Say | Story |
|---|---|---|
| bank | mobile 9876543210, DOB 14 March 1988 (Ravi) | lost debit 4421, unknown ₹18,999 charge to dispute |
| bank | 9988776655, 25 Dec 1979 (Arjun) | duplicate Croma charge on credit 3307 |
| bank | 9123456780, 2 July 1992 (Priya) | debit 7781 temp-blocked after suspicious txn |
| hospital | 9811122233 + father's DOB 10 May 1956 (Pooja, billing-only) | bill + discharge waiting on insurance & pharmacy; booking refused |
| hospital | 9833344455 + UHID KH100260 (Meera, full access) | mother discharge-ready, can book follow-up |
| hospital | 9822233344 + own DOB 18 Sept 1970 (Anil) | insurance query pending |

Try off-topic ("who won the IPL?"), Hinglish ("mera card kho gaya hai, block kar do"), corrections ("no, the credit card").

## Tests and API budget

```bash
uv run pytest                                  # offline: logic, permissions, consent, RAG (0 Groq calls)
LIVE=1 uv run pytest -m live -k block          # real LLM, ~7 requests per test - pick with -k
uv run python -m core.budget                   # today's Groq usage vs caps
```

Settings in `.env.local`: `LLM_MODEL` (dev `openai/gpt-oss-20b`, demo `openai/gpt-oss-120b`),
`TTS_BACKEND` (`tinyvoca` default: local tiny-voca for English, only Hindi sentences go to Cartesia; `cartesia`, `kokoro`, `none`), `TINYVOCA_VOICE` (`F2`/`M2`), `TINYVOCA_HINDI` (`cartesia`/`none`), `STT_BACKEND` (`flux` default, `groq` free), `FLUX_EOT_THRESHOLD` / `FLUX_EOT_TIMEOUT_MS` (turn-taking), `DEFAULT_DOMAIN`,
`GROQ_MAX_REQ_PER_DAY` / `GROQ_MAX_TOKENS_PER_DAY` (per key).

## Add a domain

`domains/<name>/` with `seed.sql`, `logic.py` (pure functions + `commit`), `agents.py` (Verify + Service agents),
`kb/*.md`; register it in `core/session.py` `DOMAINS`.
