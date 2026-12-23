"""Offline: tools, permissions, prepare/confirm. No LLM, no network."""
import pytest

from core import actions, db
from core.actions import ActionRefused
from core.state import CallState
from domains.bank import logic as bank
from domains.hospital import logic as hosp


def card_status(last4):
    with db.tx() as c:
        return db.row(c, "SELECT status FROM cards WHERE last4=?", last4)["status"]


def ravi():
    s = CallState(domain="bank")
    bank.verify_customer(s, "+91 98765 43210", "1988-03-14")
    return s


# ---- bank ----

def test_unverified_caller_gets_no_data():
    s = CallState(domain="bank")
    for fn in (bank.list_cards, bank.account_balance, bank.recent_transactions):
        with pytest.raises(ActionRefused):
            fn(s)


def test_wrong_dob_three_strikes():
    s = CallState(domain="bank")
    for _ in range(3):
        with pytest.raises(ActionRefused, match="do not match"):
            bank.verify_customer(s, "9876543210", "1990-01-01")
    with pytest.raises(ActionRefused, match="Too many"):
        bank.verify_customer(s, "9876543210", "1988-03-14")  # even the right answer is refused now
    assert s.customer_id is None


def test_block_card_needs_later_yes():
    s = ravi()
    s.user_turn = 1
    prep = bank.prepare_block_card(s, "4421", "lost")
    commit = lambda p: bank.commit(p, s)
    with pytest.raises(ActionRefused, match="not answered"):  # same turn: no approval yet
        actions.confirm(s, prep["pending_action_id"], commit)
    assert card_status("4421") == "active"
    s.user_turn = 2  # caller said "yes"
    res = actions.confirm(s, prep["pending_action_id"], commit)
    assert res["reference"].startswith("BLK-")
    assert card_status("4421") == "blocked"
    assert s.pending is None and s.receipts


def test_correction_replaces_pending_and_old_id_fails():
    s = ravi()
    old = bank.prepare_block_card(s, "4421", "lost")["pending_action_id"]
    new = bank.prepare_block_card(s, "9012", "lost")["pending_action_id"]  # "no, the credit card"
    s.user_turn = 1
    with pytest.raises(ActionRefused, match="does not match"):
        actions.confirm(s, old, lambda p: bank.commit(p, s))
    actions.confirm(s, new, lambda p: bank.commit(p, s))
    assert card_status("4421") == "active" and card_status("9012") == "blocked"


def test_restating_same_request_is_noop():
    s = ravi()
    a = bank.prepare_block_card(s, "4421", "lost")["pending_action_id"]
    s.user_turn = 3
    b = bank.prepare_block_card(s, "4421", "lost")["pending_action_id"]
    assert a == b and s.pending.created_turn == 0


def test_cancel_leaves_db_unchanged():
    s = ravi()
    bank.prepare_block_card(s, "4421", "stolen")
    actions.cancel(s)
    assert s.pending is None and card_status("4421") == "active"


def test_cannot_touch_other_customers_card():
    s = ravi()
    with pytest.raises(ActionRefused, match="No card ending"):
        bank.prepare_block_card(s, "7781", "lost")  # Priya's card


def test_replacement_only_after_block():
    s = ravi()
    with pytest.raises(ActionRefused, match="only for permanently blocked"):
        bank.prepare_replacement_card(s, "4421")


def test_dispute_flow():
    s = ravi()
    txns = bank.recent_transactions(s, limit=10)["transactions"]
    sus = next(t for t in txns if t["merchant"].startswith("UNKNOWN"))
    p = bank.prepare_dispute(s, sus["id"], "I did not make this payment")
    s.user_turn = 1
    assert actions.confirm(s, p["pending_action_id"], lambda x: bank.commit(x, s))["reference"].startswith("DSP-")
    with pytest.raises(ActionRefused, match="already exists"):
        bank.prepare_dispute(s, sus["id"], "again")


# ---- hospital ----

def pooja():
    s = CallState(domain="hospital")
    hosp.verify_caller(s, "9811122233", patient_dob="1956-05-10")
    return s


def test_relative_billing_access_sees_bill_and_discharge():
    s = pooja()
    assert s.access == "billing"
    bill = hosp.bill_summary(s)
    assert bill["total_inr"] == 328520 and bill["insurance_approved_inr"] == 250000
    assert bill["balance_payable_by_patient_inr"] == 328520 - 50000 - 250000
    d = hosp.discharge_status(s)
    assert {p["step"] for p in d["pending_steps"]} == {"pharmacy clearance", "insurance final approval"}
    assert d["ready"] is False


def test_billing_relative_cannot_book():
    s = pooja()
    slot = hosp.free_slots(s, "cardio")["slots"][0]["slot_id"]
    with pytest.raises(ActionRefused, match="billing-only"):
        hosp.prepare_book_appointment(s, slot)


def test_full_access_relative_books_followup():
    s = CallState(domain="hospital")
    hosp.verify_caller(s, "9833344455", uhid="kh100260")
    assert hosp.discharge_status(s)["ready"] is True
    slot = hosp.free_slots(s, "general")["slots"][0]["slot_id"]
    p = hosp.prepare_book_appointment(s, slot)
    s.user_turn = 1
    assert actions.confirm(s, p["pending_action_id"], lambda x: hosp.commit(x, s))["reference"].startswith("APT-")
    with pytest.raises(ActionRefused, match="not available"):
        hosp.prepare_book_appointment(s, slot)


def test_hospital_unknown_caller_refused():
    s = CallState(domain="hospital")
    with pytest.raises(ActionRefused):
        hosp.verify_caller(s, "9999999999", patient_dob="1956-05-10")
    with pytest.raises(ActionRefused):
        hosp.bill_summary(s)


def test_insurance_query_note():
    s = CallState(domain="hospital")
    hosp.verify_caller(s, "9822233344", patient_dob="1970-09-18")
    assert hosp.insurance_status(s)["status"] == "query"


# ---- speech: numbers always spoken in English ----

from core.speech import reply_language, speakable


@pytest.mark.parametrize("raw,spoken", [
    ("Reference BLK-7F3A2.", "Reference B L K seven F three A two."),
    ("Card ending 4421", "Card ending four four two one"),
    ("Bill ₹3,28,520", "Bill three lakh twenty-eight thousand five hundred and twenty rupees"),
    ("UHID KH100231", "UHID K H one zero zero two three one"),
    ("on 2026-11-28 10:30", "on twenty-eight November twenty twenty-six at ten thirty"),
    ("कार्ड 4421 ब्लॉक", "कार्ड four four two one ब्लॉक"),
])
def test_numbers_spoken_in_english(raw, spoken):
    assert speakable(raw) == spoken


def test_reply_language():
    assert reply_language("Your card is blocked") == "en"
    assert reply_language("आपका card block हो गया") == "hi"
