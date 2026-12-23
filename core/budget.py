"""Daily Groq usage log + hard caps. `python -m core.budget` prints today's usage."""
import json
import time
from collections import Counter
from datetime import date

from core import config


def record(model: str, requests: int, tokens: int, kind: str = "llm") -> None:
    config.USAGE_LOG.parent.mkdir(parents=True, exist_ok=True)
    with config.USAGE_LOG.open("a") as f:
        f.write(json.dumps({"day": date.today().isoformat(), "ts": int(time.time()), "kind": kind,
                            "model": model, "requests": requests, "tokens": tokens}) + "\n")


def today() -> Counter:
    total: Counter = Counter()
    if not config.USAGE_LOG.exists():
        return total
    d = date.today().isoformat()
    for line in config.USAGE_LOG.read_text().splitlines():
        e = json.loads(line)
        if e["day"] == d:
            total["requests"] += e["requests"]
            total["tokens"] += e["tokens"]
    return total


def check() -> None:
    """Called before a session starts. Refuse instead of failing mid-conversation."""
    t = today()
    # caps scale with the number of keys: each key has its own Groq quota
    n = max(len(config.GROQ_KEYS), 1)
    if t["requests"] >= config.GROQ_MAX_REQ_PER_DAY * n or t["tokens"] >= config.GROQ_MAX_TOKENS_PER_DAY * n:
        raise SystemExit(f"Daily Groq budget reached ({t['requests']} req, {t['tokens']} tokens). "
                         "Raise GROQ_MAX_* in .env.local or wait until tomorrow.")


def attach(session) -> None:
    """Log usage from the session's public usage event (one line per update delta)."""
    seen: Counter = Counter()

    @session.on("session_usage_updated")
    def _on_usage(ev) -> None:
        for u in ev.usage.model_usage:
            if u.type not in ("llm_usage", "stt_usage"):
                continue
            key = (u.type, u.model)
            reqs = getattr(u, "requests", None) or getattr(u, "request_count", 0) or 0
            toks = (getattr(u, "input_tokens", 0) or 0) + (getattr(u, "output_tokens", 0) or 0)
            d_req, d_tok = reqs - seen[key + ("r",)], toks - seen[key + ("t",)]
            if d_req > 0 or d_tok > 0:
                record(u.model, max(d_req, 0) or 1, max(d_tok, 0), u.type.split("_")[0])
                seen[key + ("r",)], seen[key + ("t",)] = reqs, toks


if __name__ == "__main__":
    t, n = today(), max(len(config.GROQ_KEYS), 1)
    print(f"today: {t['requests']}/{config.GROQ_MAX_REQ_PER_DAY * n} requests, "
          f"{t['tokens']}/{config.GROQ_MAX_TOKENS_PER_DAY * n} tokens  ({n} Groq keys)")
