"""Kgen Bank operations. Every function: (state, ...) -> compact facts dict, or raises ActionRefused."""
from datetime import date, datetime, timedelta

from core import actions, db, parse
from core.actions import ActionRefused
from core.state import CallState, PendingAction

BLOCK_REASONS = ("lost", "stolen", "damaged", "suspicious_activity")
REPLACEMENT_FEE_INR = 200
REPLACEMENT_DAYS = 7


def _need_customer(state: CallState) -> int:
    if state.customer_id is None:
        raise ActionRefused("Caller is not verified yet. Ask for registered mobile number and date of birth.")
    return state.customer_id


def verify_customer(state: CallState, mobile: str, dob: str) -> dict:
    if state.verify_attempts >= parse.MAX_VERIFY_ATTEMPTS:
        raise ActionRefused("Too many failed attempts. Ask the caller to visit a branch with ID proof.")
    try:
        m, d = parse.mobile(state.caller_id or mobile), parse.iso_date(dob)
    except ValueError as e:
        raise ActionRefused(str(e)) from None
    with db.tx() as c:
        cust = db.row(c, "SELECT id, name FROM customers WHERE mobile=? AND dob=?", m, d)
    if not cust:
        state.verify_attempts += 1
        left = parse.MAX_VERIFY_ATTEMPTS - state.verify_attempts
        raise ActionRefused(f"Details do not match our records. {left} attempts left. Do not reveal which part was wrong.")
    state.customer_id = cust["id"]
    return {"verified": True, "first_name": cust["name"].split()[0]}


def list_cards(state: CallState) -> dict:
    cid = _need_customer(state)
    with db.tx() as c:
        cards = db.rows(c, "SELECT kind, last4, network, status FROM cards WHERE customer_id=?", cid)
    return {"cards": cards}


def _card(c, cid: int, last4: str) -> dict:
    try:
        digits = parse.last4(last4)
    except ValueError as e:
        raise ActionRefused(str(e)) from None
    card = db.row(c, "SELECT * FROM cards WHERE customer_id=? AND last4=?", cid, digits)
    if not card:
        raise ActionRefused(f"No card ending {last4} on this customer. Use list_cards.")
    return card


def card_status(state: CallState, card_last4: str) -> dict:
    cid = _need_customer(state)
    with db.tx() as c:
        card = _card(c, cid, card_last4)
    keys = ("kind", "last4", "status", "blocked_reason", "blocked_at", "credit_limit_inr", "outstanding_inr")
    return {k: card[k] for k in keys if card[k] is not None}


def recent_transactions(state: CallState, limit: int = 5, card_last4: str | None = None) -> dict:
    cid = _need_customer(state)
    limit = max(1, min(limit, 10))
    with db.tx() as c:
        if card_last4:
            card = _card(c, cid, card_last4)
            txns = db.rows(c, "SELECT id, ts, merchant, amount_inr, direction, channel, status FROM transactions "
                              "WHERE card_id=? ORDER BY ts DESC LIMIT ?", card["id"], limit)
        else:
            txns = db.rows(c, "SELECT t.id, t.ts, t.merchant, t.amount_inr, t.direction, t.channel, t.status "
                              "FROM transactions t LEFT JOIN accounts a ON a.id=t.account_id "
                              "LEFT JOIN cards k ON k.id=t.card_id "
                              "WHERE a.customer_id=? OR k.customer_id=? ORDER BY t.ts DESC LIMIT ?", cid, cid, limit)
    return {"transactions": txns}


def account_balance(state: CallState) -> dict:
    cid = _need_customer(state)
    with db.tx() as c:
        accts = db.rows(c, "SELECT type, number_last4, balance_inr FROM accounts WHERE customer_id=?", cid)
    return {"accounts": accts}


# ---------- mutating: prepare -> confirm ----------

def prepare_block_card(state: CallState, card_last4: str, reason: str) -> dict:
    cid = _need_customer(state)
    if reason not in BLOCK_REASONS:
        raise ActionRefused(f"reason must be one of {BLOCK_REASONS}")
    with db.tx() as c:
        card = _card(c, cid, card_last4)
    if card["status"] == "blocked":
        raise ActionRefused(f"Card ending {card['last4']} is already permanently blocked.")
    return actions.prepare(state, "block_card", {"card_id": card["id"], "reason": reason}, {
        "action": "permanently block card", "card": f"{card['kind']} card ending {card['last4']}",
        "reason": reason, "note": "Permanent block cannot be undone; a replacement card can be ordered.",
    })


def prepare_dispute(state: CallState, transaction_id: int, reason: str) -> dict:
    cid = _need_customer(state)
    with db.tx() as c:
        txn = db.row(c, "SELECT t.* FROM transactions t LEFT JOIN accounts a ON a.id=t.account_id "
                        "LEFT JOIN cards k ON k.id=t.card_id WHERE t.id=? AND (a.customer_id=? OR k.customer_id=?)",
                     transaction_id, cid, cid)
        if not txn:
            raise ActionRefused("Transaction not found for this customer. Use recent_transactions to get its id.")
        if db.row(c, "SELECT ref FROM disputes WHERE txn_id=?", transaction_id):
            raise ActionRefused("A dispute already exists for this transaction.")
    return actions.prepare(state, "dispute", {"txn_id": transaction_id, "reason": reason[:200]}, {
        "action": "raise dispute", "transaction": f"{txn['merchant']} ₹{txn['amount_inr']} on {txn['ts'][:10]}",
        "reason": reason[:200],
    })


def prepare_replacement_card(state: CallState, card_last4: str) -> dict:
    cid = _need_customer(state)
    with db.tx() as c:
        card = _card(c, cid, card_last4)
        if card["status"] != "blocked":
            raise ActionRefused("Replacement is only for permanently blocked cards. Block the card first.")
        if db.row(c, "SELECT ref FROM replacement_orders WHERE card_id=?", card["id"]):
            raise ActionRefused("A replacement is already ordered for this card.")
    eta = (date.today() + timedelta(days=REPLACEMENT_DAYS)).isoformat()
    return actions.prepare(state, "replacement_card", {"card_id": card["id"]}, {
        "action": "order replacement card", "card": f"{card['kind']} card ending {card['last4']}",
        "fee_inr": REPLACEMENT_FEE_INR, "delivery_by": eta, "address": "registered address",
    })


def prepare_ticket(state: CallState, summary: str) -> dict:
    _need_customer(state)
    return actions.prepare(state, "ticket", {"summary": summary[:300]},
                           {"action": "raise a callback ticket", "summary": summary[:300]})


def commit(p: PendingAction, state: CallState | None = None) -> dict:
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    with db.tx() as c:
        if p.kind == "block_card":
            ref = actions.new_ref("BLK")
            c.execute("UPDATE cards SET status='blocked', blocked_reason=?, blocked_at=?, action_id=? WHERE id=?",
                      (p.params["reason"], now, p.id, p.params["card_id"]))
            card = db.row(c, "SELECT kind, last4 FROM cards WHERE id=?", p.params["card_id"])
            return {"reference": ref, "card": f"{card['kind']} ending {card['last4']}", "status": "blocked"}
        if p.kind == "dispute":
            ref = actions.new_ref("DSP")
            c.execute("INSERT INTO disputes (txn_id, reason, status, ref, action_id, created_at) VALUES (?,?,?,?,?,?)",
                      (p.params["txn_id"], p.params["reason"], "open", ref, p.id, now))
            return {"reference": ref, "status": "open", "shadow_credit_within_working_days": 10}
        if p.kind == "replacement_card":
            ref = actions.new_ref("RPL")
            eta = (date.today() + timedelta(days=REPLACEMENT_DAYS)).isoformat()
            c.execute("INSERT INTO replacement_orders (card_id, fee_inr, eta, ref, action_id, created_at) "
                      "VALUES (?,?,?,?,?,?)", (p.params["card_id"], REPLACEMENT_FEE_INR, eta, ref, p.id, now))
            return {"reference": ref, "delivery_by": eta, "fee_inr": REPLACEMENT_FEE_INR}
        if p.kind == "ticket":
            ref = actions.new_ref("TKT")
            c.execute("INSERT INTO tickets (domain, owner_id, summary, ref, action_id, created_at) VALUES (?,?,?,?,?,?)",
                      ("bank", None, p.params["summary"], ref, p.id, now))
            return {"reference": ref, "callback_within_hours": 24}
    raise RuntimeError(f"unknown action kind {p.kind}")
