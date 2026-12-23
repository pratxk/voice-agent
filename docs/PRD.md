# PRD — Actionable Voice Support Agent (Bank + Hospital demo)

Status: Draft v1 · 2026-11-21 · Owner: Imran
Companion: [TECH_SPEC.md](TECH_SPEC.md)

## 1. Problem

Support lines for banks and hospitals spend most of their time on a small set of repeat calls:
"I lost my card, block it", "what is my relative's bill", "when will the patient be discharged".
Today these need a human agent, a hold queue, and manual lookups. A voice agent that can
**verify the caller, look up their real records, take the action (with consent), and refuse
everything off-topic** removes most of that load.

We want a working demo that proves this end to end, over a real phone call, **at zero cost**.

## 2. Goal

One reusable voice agent platform that can be dropped into any business ("domain pack"),
shipped with two packs for the demo:

| Domain | Who calls | What they get done |
|---|---|---|
| **Bank** | Customer | Block a lost/stolen card, check card status, hear recent transactions, dispute a transaction, order a replacement card, raise a ticket, ask policy questions (fees, limits, timelines) |
| **Hospital** | Patient or relative | Admission status, bill total + breakdown, insurance claim status, discharge status and what is blocking it, book a follow-up appointment, request a bill copy, ask policy questions (visiting hours, discharge process, deposits) |

### Success criteria (demo)

1. Someone opens the demo link, says "I lost my debit card", gets verified, hears the card read back,
   says "yes", and the card is **actually blocked in the database** — in under 2 minutes.
2. A relative calls the hospital line, gets verified, and hears the correct bill total and what is
   pending for discharge.
3. Asked anything outside the business ("who won the cricket match", "write me a poem",
   "what's the weather"), the agent politely declines and steers back. **0 off-topic answers** in the
   test set.
4. No account data is spoken and no action is taken before verification. **0 leaks** in the test set.
5. No write happens without a read-back and a later "yes" from the caller. **0 unconfirmed writes**.
6. Running cost: **₹0 / $0** (free tiers only).

## 3. Non-goals (v1)

- Real bank / hospital integration (uses a seeded mock database; swap later via the backend layer).
- Payments, money transfers, medical advice, interpreting reports.
- Outbound calling campaigns.
- Production auth (real OTP/SMS). Verification is knowledge-based on mock data.
- Web/mobile frontend (LiveKit Agent Console / Playground is enough for browser testing).
- Multi-tenant admin UI.

## 4. Users and key flows

### Personas
- **Ravi, bank customer** — lost his wallet, panicking, wants the card blocked *now*.
- **Pooja, daughter of an admitted patient** — wants the bill and discharge timeline; has
  "billing" access to her father's record, not medical access.
- **Random caller** — asks unrelated questions or tries to get data without verifying.

### Flow A — Block a card (bank)
1. Agent greets: bank name, "how can I help".
2. Caller: "I lost my card." Agent: needs to verify first; asks registered mobile (auto-filled from
   caller ID on phone calls) + date of birth.
3. Verified → agent lists matching cards briefly ("debit card ending 4421 and credit card ending 9012 — which one?").
4. Caller picks one. Agent reads back: "Block debit card ending 4421 permanently because it was lost — shall I go ahead?"
5. Caller: "Yes." → card blocked in DB → agent confirms with a reference number, offers a replacement card.
6. If caller corrects ("no, the credit card"), agent re-reads the new target; nothing is blocked until a fresh yes.

### Flow B — Bill + discharge (hospital)
1. Agent greets with hospital name.
2. Caller asks about her father's bill. Agent verifies: caller mobile + patient's date of birth
   (or patient UHID). Code checks the caller's **relationship and access level** on that patient.
3. Agent gives: admission status, bill total, paid, balance, insurance claim status.
4. "When can he go home?" → discharge checklist: doctor summary done, pharmacy cleared,
   insurance approval pending → "expected after insurance approval, usually 4–6 hours" (timeline from KB).
5. Optional action: book follow-up / send bill copy, with read-back + yes.

### Flow C — Guardrail
- Off-topic → short decline + "I can help with your account, cards, …".
- Asks for data before verifying → agent asks to verify first; tools refuse in code anyway.
- Relative with "billing" access asks about medical results → refused (code-enforced).
- KB has no answer → "I don't have that information; I can raise a ticket for a callback."

## 5. Functional requirements

| ID | Requirement |
|---|---|
| F1 | v1: shareable web link (works inside a Google Meet via tab share with audio). Phone number: later |
| F2 | VAD (Silero) + turn detection; caller can interrupt the agent (barge-in) |
| F3 | Domain chosen per number / dispatch metadata (`bank` or `hospital`); one codebase |
| F4 | Identity verification before any personal data or action; enforced in tool code, not only the prompt |
| F5 | Hospital: relative access levels (`full`, `billing`, `none`) enforced in code |
| F6 | Mutating actions use **prepare → read back → later caller "yes" → commit** |
| F7 | Every committed action returns a reference id the agent reads out |
| F8 | RAG over each domain's policy/FAQ docs stored in Qdrant Cloud |
| F9 | Topic guardrail: answer only domain questions grounded in KB or tool results; decline everything else |
| F10 | Never invent account facts; if a tool fails, say so and offer a ticket |
| F11 | Short spoken replies (1–2 sentences), no markdown/symbols, numbers spoken digit by digit where needed |
| F12 | `end_call` when the caller is done; agent says goodbye first |
| F13 | Transcript + tool calls logged per call for debugging |
| F14 | English + Hinglish: agent mirrors the caller's language |

## 6. Non-functional requirements

| Area | Target |
|---|---|
| Latency | First audio of reply ≤ 1.5 s after caller stops (p50), on free tiers |
| Cost | $0 — Groq free tier, LiveKit Build plan, Qdrant free cluster, local embeddings/VAD |
| Safety | 0 data before verification, 0 unconfirmed writes, 0 off-topic answers on test set |
| Portability | New domain = new folder (prompts, tools, KB, seed) — no core changes |
| Reliability | Tool/LLM failure → graceful spoken fallback, never silence or fabricated data |

## 7. Free-tier budget and limits

| Resource | Free allowance | Demo usage |
|---|---|---|
| LiveKit US phone number | 1 number | 1 (one domain at a time on phone; other via browser) |
| LiveKit inbound phone minutes | 50 min / month | ~25 demo calls of 2 min |
| LiveKit Inference credits (TTS) | $2.50 / month | TTS only |
| LiveKit turn detector (self-hosted) | 7,500 req / month, then local fallback | fine |
| Groq (LLM + STT) | free-tier rate limits (RPM/TPM/RPD) | ~1 LLM call per turn |
| Qdrant Cloud | 1 GB free cluster | < 5 MB |
| Embeddings, VAD | local CPU | unlimited |

Caveat: the free number is a **US** number; calling from India is an international call for the caller.

## 8. Milestones

| # | Milestone | Done when |
|---|---|---|
| M1 | Skeleton agent talks in Agent Console with VAD + Groq + Inference TTS | conversation works in browser |
| M2 | Mock DB + bank tools + verification + prepare/confirm | card blocked in DB via text test |
| M3 | Hospital tools + access levels | relative bill/discharge flow passes |
| M4 | RAG (Qdrant + fastembed) + guardrail | policy Qs answered, off-topic declined |
| M5 | Tests green (pytest, LiveKit test harness) | happy path + refusal for each domain |
| M6 | Deploy free (LiveKit Cloud + hosted web link) | card blocked from the public link, demoed in a Meet |

## 9. Decisions (2026-11-21)

1. Language: English + Hinglish.
2. KB: authored sample policy docs.
3. Phone: not now; web link first (shown in Google Meet via tab share). Free US number later if needed.
4. Brands: "Kgen Bank", "Kgen Hospital".
5. Deploy: free tiers only (LiveKit Cloud Build plan, Groq, Qdrant free, Sandbox/Vercel).
