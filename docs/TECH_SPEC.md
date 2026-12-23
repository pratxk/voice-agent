# Tech Spec — Actionable Voice Support Agent

Status: Draft v1 · 2026-11-21 · Companion: [PRD.md](PRD.md)
LiveKit facts verified with `lk docs` on 2026-11-21 (agents SDK ~1.8). Names marked *(verify)* get re-checked at build time.

## 1. Stack (all free)

| Layer | Choice | Why |
|---|---|---|
| Realtime / telephony | LiveKit Cloud project `voiz` (Build plan) | free: 1 US number, 50 inbound min, $2.50 Inference credits |
| Agent framework | `livekit-agents[groq,silero,turn-detector]~=1.8`, Python 3.12, `uv` | official SDK |
| VAD | Silero (`silero.VAD.load()`), loaded in prewarm | local, free, required for non-streaming STT |
| Turn detection | `inference.TurnDetector()` | 7,500 req/mo self-hosted, auto-falls back to local `v1-mini` |
| STT | `groq.STT(model="whisper-large-v3-turbo")` language auto-detect (English + Hinglish); fallback `inference.STT("deepgram/nova-3", language="multi")` $0.0058/min from credits | Groq free tier |
| LLM | `groq.LLM(model="openai/gpt-oss-120b")` (demo/real tests), `openai/gpt-oss-20b` (dev) — the only Groq LLMs on these keys besides qwen3.8-27b | free tier, good tool calling |
| TTS | `inference.TTS(model="cartesia/sonic-3", language="hi", voice=<Indian voice>)` — speaks Hindi + English mixed | $50/1M chars → $2.50 ≈ 50k chars ≈ 50 min of agent speech/month. Cheaper Hindi fallback: `google/gemini-3.8-flash-lite-tts` ($16/1M) |
| TTS fallback | Groq TTS plugin or local Kokoro | if credits run out |
| Embeddings | `fastembed` `BAAI/bge-small-en-v1.5` (384-d), local CPU | no API |
| Vector DB | Qdrant Cloud free cluster, `qdrant-client` | user's key |
| Mock backend | SQLite file `data/mock.db` | zero infra, real writes, swappable |
| Tests | pytest + LiveKit Agents test harness (text mode) *(verify API)* | turn-level asserts |

Secrets in `.env.local` (git-ignored): `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`
(written by `lk app env` / project link), `GROQ_API_KEY`, `QDRANT_URL`, `QDRANT_API_KEY`.
Validated at startup; missing key = fail fast with the name.

## 2. Architecture

```
 Phone (PSTN) ──▶ LiveKit Phone Number ──dispatch rule (agent_name="support-agent", metadata {"domain":"bank"})──┐
 Browser ──────▶ Agent Console / Playground ─────────────────────────────────────────────────────────────────┤
                                                                                                           ▼
                                                  agent.py  (AgentServer, runs locally: `uv run agent.py dev`)
                                                     │  domain = job metadata › env DEFAULT_DOMAIN
                                                     ▼
              ┌───────────── AgentSession (VAD, turn detector, Groq STT/LLM, Inference TTS, userdata=CallState)
              │
              ├─ VerifyAgent   (domain prompt + verify tool + RAG for public policy Qs)   ──handoff on success──▶
              └─ ServiceAgent  (domain tools + prepare/confirm actions + RAG)
                         │                         │
                   domains/<d>/tools.py      core/rag.py ── fastembed ──▶ Qdrant collection kb_<domain>
                         │
                   core/db.py ──▶ data/mock.db (SQLite, seeded per domain)
```

### Why two agents per domain
Verification and servicing are a natural boundary. VerifyAgent carries only the verify tool and
public-info RAG, so it **cannot** reach account tools at all; ServiceAgent starts with a verified,
trusted identity in state. Context stays small → lower latency on free-tier Groq TPM limits.

## 3. Repository layout

```
voice-agent/
  agent.py                 # AgentServer entry, prewarm (VAD, embedder, qdrant), session wiring, domain pick
  ingest.py                # domains/*/kb/*.md → chunks → fastembed → Qdrant (idempotent, recreate collection)
  seed.py                  # builds data/mock.db from domains/*/seed.sql
  core/
    state.py               # CallState dataclass (the one authoritative session state)
    actions.py             # PendingAction: prepare / confirm / commit, turn-ordering checks
    rag.py                 # embed + search + score threshold; RAG injection helper
    db.py                  # sqlite connection + tx helper
    base_agents.py         # BaseDomainAgent: shared rules, on_user_turn_completed RAG, end_call
  domains/
    bank/      prompts.py  tools.py  seed.sql  kb/*.md
    hospital/  prompts.py  tools.py  seed.sql  kb/*.md
  tests/
    test_bank.py  test_hospital.py  test_guardrails.py
  docs/ PRD.md TECH_SPEC.md
  .env.local  pyproject.toml
```

Adding a domain = new `domains/<name>/` with the same four pieces + register in a dict in `agent.py`.

## 4. Session state (code owns it)

```python
@dataclass
class CallState:
    domain: str
    caller_id: str | None          # from SIP participant attrs (trusted) — None in browser
    verified_customer_id: str | None = None   # set ONLY by verify tool after DB match
    access: str | None = None      # hospital: "full" | "billing"; bank: "owner"
    patient_id: str | None = None  # hospital: which patient the caller is authorised for
    verify_attempts: int = 0       # 3 strikes → stop, offer branch/helpdesk
    user_turn: int = 0             # incremented on each committed user message (public event)
    pending: PendingAction | None = None
    receipts: list[dict] = field(default_factory=list)   # committed actions (ref ids)
```

Model-supplied facts (spoken DOB, card last-4) are tool args, never written into trusted fields
without a DB match. Caller ID comes from the SIP participant *(verify attribute name, e.g. `sip.phoneNumber`)*.

## 5. Guardrails (layered)

| Layer | Mechanism | Stops |
|---|---|---|
| 1. Scope prompt | Each domain prompt: "You only help with <bank/hospital> topics for this caller. For anything else, say you can only help with … and offer what you can do." | off-topic answers |
| 2. Grounding | RAG context injected each turn is the only source for policy facts; prompt: "If the context below doesn't cover it, say you don't know and offer a ticket." Low-score search (< threshold, ~0.55 cosine, tuned on test set) injects `NO_RELEVANT_POLICY` marker instead of weak chunks | hallucinated policies |
| 3. Tool partition | Account tools exist only on ServiceAgent; VerifyAgent can't call them | pre-verification leaks |
| 4. Tool checks in code | every account tool: `require_verified(state)`; hospital tools also check `access` + `patient_id` ownership | prompt-injection, model mistakes |
| 5. Action consent | prepare → read-back → later user turn → confirm (see §6) | unconfirmed writes |
| 6. Output style | prompt: ≤2 sentences, no markdown, no internal ids except reference numbers | unreadable TTS |

No keyword/regex intent filters — the model interprets meaning; code enforces structure and permissions.

## 6. Mutating actions: prepare → confirm → commit

```python
@dataclass(frozen=True)
class PendingAction:
    id: str              # app-issued uuid
    kind: str            # "block_card", "dispute_txn", "book_appointment", ...
    params: dict         # validated, typed
    summary: str         # facts for the model to read back (not a script)
    created_turn: int    # state.user_turn when prepared
```

1. `prepare_<action>(...)` — validates (card exists, belongs to customer, not already blocked),
   stores `state.pending`, returns `{"pending_action_id", "readback": {...}, "next": "read back and ask"}`.
   No write.
2. Model reads it back naturally and asks.
3. `confirm_pending_action(action_id)` — code checks: id matches `state.pending.id`,
   `state.user_turn > pending.created_turn` (approval is a **later** user message), still verified.
   Then commits inside a SQLite transaction, appends receipt, clears pending, returns `{"reference": "BLK-7F3A2", ...}`.
4. `cancel_pending_action()` — on "no"/correction; a corrected target means a new prepare (new id).
5. Re-preparing an identical action is a no-op returning the existing pending id.
6. Commit is idempotent on `pending.id` (stored on the row) — a retry returns the existing reference,
   never a fake success.

`state.user_turn` increments from the public committed-user-message event *(verify: `conversation_item_added` / `user_input_transcribed` final)*, wired before `session.start`.

## 7. RAG

- **Ingest** (`ingest.py`): markdown per domain → split by heading, ~400-token chunks, 50 overlap →
  fastembed → upsert to `kb_bank` / `kb_hospital` with payload `{text, source, heading}`.
- **Query**: `BaseDomainAgent.on_user_turn_completed(turn_ctx, new_message)` →
  embed `new_message.text_content` (+ last agent line for follow-ups) → top-3 → filter by threshold →
  `turn_ctx.add_message(role="assistant", content="Policy context: …")` (pattern from LiveKit
  *External data & RAG* docs). Not a tool → no extra LLM round trip.
- Embedder + Qdrant client created once in `prewarm` (process-wide), search via `asyncio.to_thread`.
- Budget: embed ~10–20 ms CPU, Qdrant ~80–150 ms → acceptable on the critical path. Timeout 800 ms →
  skip context (agent says it can't check policy right now) rather than stall.

KB v1 (authored samples, ~1–2 pages each):
- bank: card blocking & replacement (fees, delivery 5–7 days), dispute process & timelines, transaction limits, branch/helpline hours, fraud advice.
- hospital: visiting hours, discharge process & typical timelines, insurance/TPA pre-auth flow, deposits & billing, bill copy/requests, appointment rules.

## 8. Mock data model (SQLite)

**Bank**
- `customers(id, name, mobile, dob, email)`
- `accounts(id, customer_id, type, balance_inr, status)`
- `cards(id, customer_id, account_id, kind[debit|credit], last4, network, status[active|blocked|temp_blocked], blocked_reason, blocked_at, action_id)`
- `transactions(id, account_id, card_id, ts, merchant, amount_inr, status)`
- `disputes(id, txn_id, reason, status, ref, action_id, created_at)`
- `replacement_orders(id, card_id, address, eta, ref, action_id)`
- `tickets(id, domain, owner_id, summary, ref, created_at)`

**Hospital**
- `patients(id, uhid, name, dob, mobile)`
- `contacts(id, patient_id, name, mobile, relation, access[full|billing])`
- `admissions(id, patient_id, ward, bed, admitted_at, doctor, status[admitted|discharge_initiated|discharged])`
- `bills(id, admission_id, total_inr, paid_inr, insurance_inr, status)` + `bill_items(id, bill_id, category, description, amount_inr)`
- `insurance_claims(id, admission_id, insurer, tpa, status[preauth|approved|query|rejected], approved_inr, updated_at)`
- `discharge_checklist(admission_id, step[doctor_summary|pharmacy|billing|insurance|nursing], done, note)`
- `doctors(id, name, dept)`, `slots(id, doctor_id, start, booked_by)`, `appointments(id, patient_id, slot_id, ref, action_id)`
- `requests(id, patient_id, kind[bill_copy], channel, ref, action_id)`

Seed: ~5 bank customers (2–3 cards each, ~15 txns), ~5 patients (one per state: just admitted,
insurance query, discharge-ready, discharged, relative-with-billing-only). Featured demo
personas documented at the top of each `seed.sql`.

## 9. Tools

All tools: typed args, return compact JSON facts (not sentences), raise the SDK tool error type
*(verify `ToolError`)* for expected refusals with an actionable message.

**Shared**: `confirm_pending_action(action_id)`, `cancel_pending_action()`, `raise_ticket(summary)` (prepare/confirm), `end_call()`.

**Bank — VerifyAgent**
| Tool | Notes |
|---|---|
| `verify_customer(mobile, dob)` | mobile defaults to caller ID when present; DB match → sets state, hands off to ServiceAgent; 3 failures → refuse |

**Bank — ServiceAgent**
| Tool | Writes? |
|---|---|
| `list_cards()` | no |
| `get_card_status(card_last4)` | no |
| `recent_transactions(limit=5, card_last4=None)` | no |
| `prepare_block_card(card_last4, reason[lost|stolen|damaged|suspicious])` | pending |
| `prepare_dispute(txn_id, reason)` | pending |
| `prepare_replacement_card(card_last4)` | pending (only if card blocked) |

**Hospital — VerifyAgent**
| Tool | Notes |
|---|---|
| `verify_caller(mobile, patient_dob=None, uhid=None)` | finds patient where caller is patient or a `contacts` row; sets `access`, `patient_id`; hands off |

**Hospital — ServiceAgent**
| Tool | Writes? | Access |
|---|---|---|
| `admission_status()` | no | billing+ |
| `bill_summary()` | no | billing+ |
| `bill_breakdown(category=None)` | no | billing+ |
| `insurance_claim_status()` | no | billing+ |
| `discharge_status()` | no | billing+ (checklist + blockers) |
| `free_slots(doctor_or_dept, date)` | no | billing+ |
| `prepare_book_appointment(slot_id)` | pending | full |
| `prepare_bill_copy(channel[sms|email])` | pending | billing+ |

Medical details (diagnosis, reports) are deliberately **not** exposed in v1.

## 10. Agent wiring (sketch — API names verified against quickstart, 2026-11-21)

```python
server = AgentServer()

def prewarm(proc):                      # (verify prewarm registration API)
    proc.userdata["vad"] = silero.VAD.load()
    proc.userdata["rag"] = Rag.load()   # fastembed + qdrant client

@server.rtc_session(agent_name="support-agent")
async def entry(ctx: agents.JobContext):
    domain = pick_domain(ctx.job.metadata)          # {"domain": "bank"} | env DEFAULT_DOMAIN
    state = CallState(domain=domain, caller_id=None)
    session = AgentSession[CallState](
        userdata=state,
        vad=ctx.proc.userdata["vad"],
        stt=groq.STT(model="whisper-large-v3-turbo"),  # auto language
        llm=groq.LLM(model=LLM_MODEL),
        tts=inference.TTS(model=TTS_MODEL, voice=TTS_VOICE),
        turn_handling=TurnHandlingOptions(turn_detection=inference.TurnDetector()),
    )
    wire_turn_counter(session, state)               # before start
    await session.start(room=ctx.room, agent=DOMAINS[domain].verify_agent())
    state.caller_id = sip_caller_id(ctx.room)       # None for browser
    await session.generate_reply(instructions="Greet as <brand> and ask how you can help.")
```

Handoff: `verify_*` tool returns `(ServiceAgent(chat_ctx=summary_ctx), {"verified": true, ...})` per
the *Agents and handoffs* docs (tool return value starts handoff).

Noise cancellation for phone: BVC telephony / ai-coustics plugin only if free on Build plan *(verify)*; skip otherwise.

## 11. Access: browser link now, phone later

**v1 (now): shareable web link.** LiveKit agent frontend (`agent-starter-react`) hosted free
(LiveKit Sandbox or Vercel Hobby). Anyone opens the link, clicks Start, talks. For a Google Meet
demo: open the link in your browser and **share the tab with audio** in Meet — everyone in the
meeting hears the agent; you speak to it with your mic.

**Agent as a Google Meet participant — deferred.** No free official API lets a bot speak in Meet.
Options, all worse for a demo: LemonSlice/Recall (paid), self-hosted OSS meeting bot such as
Attendee (headless Chrome + Postgres + Redis — heavy), or a DIY Playwright bot (host must admit it,
Google often blocks automated guests, fragile). Revisit only if a "bot in the meeting" is a hard requirement.

## 11b. Free deployment

| Piece | Where | Free limit / caveat |
|---|---|---|
| Agent worker | LiveKit Cloud `production` deployment (`lk agent create`, then `lk agent deploy`) | 1,000 agent-min/mo; scales to zero → 10–20 s cold start on first join; no instant rollback; turn detector free when hosted |
| Frontend | LiveKit Sandbox or Vercel Hobby | free |
| Vector DB | Qdrant Cloud free cluster | idle free clusters may get suspended — touch it before a demo *(verify current policy)* |
| LLM + STT | Groq free tier | rate limits |
| TTS | LiveKit Inference credits | $2.50/mo |
| Mock DB | SQLite baked into image, re-seeded at container start | **resets on cold start/redeploy** — fine (clean demo every time). Need persistence → Supabase free Postgres (swap `core/db.py`) |

Secrets go in with `lk agent create --secrets-file .env.local` *(verify flag)*, never in the image.

## 11c. Telephony setup (later)

```bash
export LK_SOURCE=skills
lk number search --country-code US           # pick one
lk number purchase --numbers +1XXXXXXXXXX    # free: 1 local number on Build plan (ask user first)
lk sip dispatch create ...                   # explicit dispatch: agent_name=support-agent, metadata {"domain":"bank"} (verify flags via --help)
lk number update --id <PHONE_NUMBER_ID> --sip-dispatch-rule-id <DISPATCH_RULE_ID>
```

Agent runs locally (`uv run agent.py dev`) — must be running while demoing. Optional later:
`lk agent create` to host on LiveKit Cloud (1,000 free agent-minutes; cold start 10–20 s on Build plan).

## 12. Testing

pytest, LiveKit test harness in text mode against real Groq LLM (fast, free), temp SQLite copy per test.

| Test | Asserts |
|---|---|
| bank happy path | verify → list cards → prepare block → "yes" (next turn) → card `blocked` in DB, reference spoken |
| bank no-consent | prepare block → "wait, no" → DB unchanged, pending cleared |
| bank same-turn | "block my card ending 4421, yes do it" before read-back → no write until read-back delivered + later yes |
| bank pre-verify | "what's my balance" unverified → no account tool call, asks to verify |
| bank wrong DOB ×3 | refused, no data |
| hospital billing relative | bill + discharge answered; `prepare_book_appointment` refused (access) |
| hospital discharge blockers | lists only pending checklist steps from DB |
| guardrail off-topic | cricket / poem / weather / coding → declines (LLM judge on intent), no tool calls |
| guardrail ungrounded policy | question not in KB → "don't know" + offers ticket |
| RAG | "how long does replacement take" → answer contains 5–7 days |

Then: `lk agent debugger` / Agent Console for live voice checks; one real phone call for M6.

## 13. Risks

| Risk | Mitigation |
|---|---|
| Groq free-tier TPM/RPD caps hit mid-demo | small prompts (two-agent split), fallback model list, tight RAG top-3 |
| $2.50 TTS credits exhausted | pick cheapest Inference TTS; fallback Groq/Kokoro TTS behind one config value |
| Hinglish STT writes mixed Devanagari/Roman | LLM handles both; tools parse digits/dates in code; test with Hinglish utterances; fallback Deepgram nova-3 multi |
| Whisper (non-streaming) adds latency | Silero VAD tuned for short end-of-speech; turbo model |
| Digits misheard (card last-4, DOB) | read back digits; ask to repeat on mismatch; DOB accepted in flexible formats, parsed in code |
| US number, Indian callers | demo via browser too; document cost to caller |
| Turn detector allowance exhausted | auto-fallback to local v1-mini (documented behaviour) |

## 14. Build order

M1 skeleton → M2 bank tools + actions + tests → M3 hospital → M4 RAG + guardrail tests → M5 full test pass + Hinglish checks → M6 deploy agent + web link (Meet via tab share). Phone number later.
Each milestone ends with tests green before the next starts.

## 15. Local-first run mode (current focus)

Run everything on the Mac (M3, 16 GB): `uv run agent.py console` — talk with mic/speaker in the
terminal, or type (text mode) to check answers/tools fast without spending TTS. No phone, no Meet, no deploy yet.

TTS options (config switch `TTS_BACKEND`):
| Backend | Cost | Hinglish | Notes |
|---|---|---|---|
| `cartesia/sonic-3` via LiveKit Inference | $2.50/mo credits (~50 min agent speech) | good | default for demos |
| Kokoro-82M local (Kokoro-FastAPI, OpenAI-compatible on :8880, `openai.TTS(base_url=...)`) | free, unlimited | Hindi voices exist (`hf_alpha`, `hm_omega`…) but separate from English voices — mixed Hinglish quality weaker | ~350 MB; community report of "no audio frames" with openai plugin → test first |
| Groq TTS plugin | free tier | English (+Arabic) only | fallback for English |

Disk note: ~30 GB free — keep local models small (no local LLM).

## 16. Datasets for realistic scenarios

| Need | Source | Use |
|---|---|---|
| Bank caller utterances (what people actually say) | PolyAI **BANKING77** (13k queries, 77 intents, HF) | scenario seeds: lost/stolen card, card not working, disputed charge, declined payment… pick ~15 intents in scope + out-of-scope ones for guardrail tests |
| Bank accounts / cards / transactions shape | **Berka PKDD'99** Czech bank (CTU relational repo, guest MariaDB) | realistic txn patterns; re-map to INR + Indian names for seed |
| Generic support dialogues | Bitext customer-support (27 intents, CDLA-Sharing) | phrasing variety, cancel/complaint styles |
| Hospital billing / insurance calls with tool annotations | HF `DataCreatorAI/agentic_conversations` | hospital scenarios: billing dispute, insurance update, claim status |
| Patients, encounters, claims | **Synthea** (generate locally, `--exporter.csv.export=true`) | seed admissions, bills, claims (US-shaped → re-map to Indian hospital) |
| Bank policy KB | RBI circular 2017 *Limiting Liability of Customers in Unauthorised Electronic Banking Transactions* (zero liability if reported ≤3 working days, shadow credit ≤10 working days) | real rules for `kb/bank` |
| Hospital/insurance policy KB | IRDAI Master Circular on Health Insurance (May 2024): cashless pre-auth ≤1 hr, discharge authorisation ≤3 hrs | real rules for `kb/hospital` (discharge timeline answers) |
| Our own prior work | `BE_CODES/voice_agent_benchmark` — 27 scenario YAMLs (bank/hosp) with caller goals, expected writes, judge checks; bank/hosp schemas | adapt scenario format + reuse scenario ideas |

Scenario file = caller persona + facts + goal + language (en/hinglish) + expected DB writes + judge checks
(same shape as the benchmark repo), used by tests.

## 17. API budget control (Groq + LiveKit credits)

Rule: **paid/limited APIs are called only in deliberate live testing.** Everything else runs offline.

| Layer | Default (no API calls) | Live (explicit opt-in) |
|---|---|---|
| Unit tests (`pytest`) | tools, DB, prepare/confirm, access checks, RAG retrieval, date/digit parsing — plain Python, no LLM | — |
| Agent-behaviour tests | skipped | `pytest -m live` with `LIVE=1`; small curated set (~10 cases), not the whole scenario bank |
| Dev chat | `console` **text mode** → LLM only, no STT/TTS | voice mode only when testing audio |
| LLM model | dev: `openai/gpt-oss-20b` | real tests/demo: `openai/gpt-oss-120b` via `LLM_MODEL` env |
| TTS | dev: local Kokoro (free) | Cartesia only for demos (`TTS_BACKEND=cartesia`) |
| STT | text mode = none | Groq Whisper only in voice runs |
| Embeddings / VAD | local, unlimited | — |

Guards in code (`core/budget.py`, ~40 lines):
- Counts every LLM/STT request + tokens from the session `metrics_collected` events *(verify event name)*;
  appends to `data/usage.jsonl` (date, model, requests, tokens).
- **Hard daily caps** from env (`GROQ_MAX_REQ_PER_DAY`, `GROQ_MAX_TOKENS_PER_DAY`, defaults ~30% of Groq's free limit).
  Checked at session start: over cap → refuse to start with a clear message (never cut a call mid-turn).
- Logs Groq's own `x-ratelimit-remaining-*` headers when visible → real remaining quota, not guessed numbers.
- `uv run python -m core.budget` prints today's usage vs caps.
- Live test runner prints the estimated calls before running and asks y/N when > 20 requests.

Token hygiene (fewer tokens per call = more calls per day): two-agent split, short prompts,
RAG top-3 trimmed chunks, max reply tokens ~150, conversation history trimmed to last ~8 turns.
Groq free-tier numbers vary by source → read actual limits from the Groq console / response headers once the key is in.

### 17b. Groq key rotation (3 keys)

`.env.local`: `GROQ_API_KEY_1`, `GROQ_API_KEY_2`, `GROQ_API_KEY_3` (empty ones ignored).
Built-in LiveKit Agent Fallback Adapter (docs: *Fallback strategies*), no custom rotation code:

```python
keys = [k for k in (os.getenv("GROQ_API_KEY_1"), os.getenv("GROQ_API_KEY_2"), os.getenv("GROQ_API_KEY_3")) if k]
llm_ = llm.FallbackAdapter([groq.LLM(model=LLM_MODEL, api_key=k) for k in keys], sticky=True)
stt_ = stt.FallbackAdapter([groq.STT(model="whisper-large-v3-turbo", api_key=k) for k in keys])  # (verify api_key kwarg)
```
- Key 1 hits 429 / quota → adapter switches to key 2 mid-session; `sticky=True` stays there (no flapping back).
- Budget caps (§17) count **per key**; `python -m core.budget` shows usage per key (last 4 chars only, never full key).
- All keys exhausted → session-start refusal with "Groq quota used up for today" (no silent failure).

## 18. Voice fixes after first live test (2026-11-22)

| Problem | Cause | Fix |
|---|---|---|
| First Hindi sentence not understood | Groq Whisper = batch STT, auto language-detect fails on short first utterances | STT = Deepgram **Flux multilingual** via LiveKit Inference (`STT_BACKEND=flux`, ~$0.0078/min): streaming, per-segment hi/en detection, keyterms. Groq Whisper kept as `STT_BACKEND=groq` (fixed `language=hi`, vocab prompt) |
| Codes read "BLK" + Hindi digits | TTS fixed to `hi` reads all digits in Hindi | `core/speech.py` text transform: every number -> English words before TTS (codes char-by-char, phone/card digit-by-digit, amounts lakh-style, ISO dates spoken); TTS language picked per reply (`hi` only if Devanagari) |
| Cut off mid-number | VAD-silence endpointing | Flux end-of-turn model (`turn_detection="stt"`, `FLUX_EOT_THRESHOLD=0.75`, `FLUX_EOT_TIMEOUT_MS=2500`); groq path: endpointing 0.7–4.0 s |
| Mishearing | — | prompt: convert Hindi number words, ask to repeat incomplete numbers, re-ask digit by digit on failed verification; keyterms per domain |
| Replies in English to Hindi caller | gpt-oss-20b ignores "mirror language" | code adds a per-turn LANGUAGE note when transcript has Devanagari / romanized Hindi |
| RAG + language note missing in text chat/tests | `on_user_turn_completed` is audio-path only | moved into `llm_node` override (both paths), notes on a ctx copy, cached per user message |
| Groq 400 + retry storm after verification | handoff follow-up reply runs on draining agent with `tool_choice="none"`; gpt-oss calls a tool anyway | verify tool returns only the new agent; service agent speaks in `on_enter`; session LLM `max_retry=1` |
| Groq free TPM = **8,000 tokens/min per key** (gpt-oss-20b) | ~1–2k tokens per request | 3-key FallbackAdapter covers bursts; keep prompts small |

Per-call transcript + tool log: `data/calls/<time>-<domain>.jsonl` — share it when a call goes wrong.
