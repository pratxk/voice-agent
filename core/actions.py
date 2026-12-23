"""Prepare -> read back -> later user 'yes' -> commit. Pure logic, no LLM, unit-testable."""
import secrets
from typing import Callable

from core.state import CallState, PendingAction


class ActionRefused(Exception):
    """Expected refusal with a message the model can act on."""


def new_ref(prefix: str) -> str:
    return f"{prefix}-{secrets.token_hex(3).upper()}"


def prepare(state: CallState, kind: str, params: dict, readback: dict) -> dict:
    if not state.verified:
        raise ActionRefused("Caller is not verified yet. Verify first.")
    p = state.pending
    if p and p.kind == kind and p.params == params:
        # restating the same request is a no-op: keep the original id and turn
        return _prepared(p)
    state.pending = PendingAction(
        id=secrets.token_hex(4), kind=kind, params=params,
        readback=readback, created_turn=state.user_turn,
    )
    return _prepared(state.pending)


def _prepared(p: PendingAction) -> dict:
    return {
        "pending_action_id": p.id,
        "readback": p.readback,
        "next": "Read this back to the caller in your own words and ask if you should go ahead. "
                "Do NOT call confirm_pending_action until the caller answers.",
    }


def confirm(state: CallState, action_id: str, commit: Callable[[PendingAction], dict]) -> dict:
    p = state.pending
    if not state.verified:
        raise ActionRefused("Caller is not verified.")
    if p is None:
        raise ActionRefused("There is no pending action to confirm.")
    if action_id != p.id:
        raise ActionRefused(f"Action id does not match the pending action ({p.id}). Re-read it to the caller.")
    if state.user_turn <= p.created_turn:
        raise ActionRefused("The caller has not answered the read-back yet. Ask them and wait for their reply.")
    result = commit(p)  # raises on failure -> pending stays, nothing published
    state.pending = None
    state.receipts.append({"kind": p.kind, **result})
    return {"done": True, **result}


def cancel(state: CallState) -> dict:
    had = state.pending is not None
    state.pending = None
    return {"cancelled": had}
