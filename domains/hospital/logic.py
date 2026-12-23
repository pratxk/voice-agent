"""Kgen Hospital operations. Access levels enforced here: self/full = everything, billing = no bookings."""
from datetime import datetime

from core import actions, db, parse
from core.actions import ActionRefused
from core.state import CallState, PendingAction

STEP_LABELS = {
    "doctor_summary": "doctor's discharge summary",
    "pharmacy_clearance": "pharmacy clearance",
    "final_bill": "final bill",
    "insurance_final_approval": "insurance final approval",
    "nursing_handover": "nursing handover",
}


def _need_patient(state: CallState, need: str = "billing") -> int:
    if state.patient_id is None:
        raise ActionRefused("Caller is not verified yet. Ask for their mobile number and the patient's date of birth or UHID.")
    if need == "full" and state.access == "billing":
        raise ActionRefused("This caller has billing-only access for this patient. Only the patient or a "
                            "contact with full access can do this. Offer a callback ticket instead.")
    return state.patient_id


def verify_caller(state: CallState, mobile: str, patient_dob: str | None = None, uhid: str | None = None) -> dict:
    if state.verify_attempts >= parse.MAX_VERIFY_ATTEMPTS:
        raise ActionRefused("Too many failed attempts. Ask the caller to visit the front desk with ID proof.")
    if not patient_dob and not uhid:
        raise ActionRefused("Need the patient's date of birth or UHID.")
    try:
        m = parse.mobile(state.caller_id or mobile)
        d = parse.iso_date(patient_dob) if patient_dob else None
    except ValueError as e:
        raise ActionRefused(str(e)) from None
    u = (uhid or "").strip().upper() or None
    with db.tx() as c:
        cond, args = ("p.dob=?", [d]) if d else ("p.uhid=?", [u])
        match = db.row(c, f"SELECT p.id, p.name, 'self' AS access, p.name AS caller FROM patients p "
                          f"WHERE p.mobile=? AND {cond} "
                          f"UNION ALL SELECT p.id, p.name, k.access, k.name FROM patients p "
                          f"JOIN contacts k ON k.patient_id=p.id WHERE k.mobile=? AND {cond} LIMIT 1",
                       m, *args, m, *args)
    if not match:
        state.verify_attempts += 1
        left = parse.MAX_VERIFY_ATTEMPTS - state.verify_attempts
        raise ActionRefused(f"Details do not match our records. {left} attempts left. Do not reveal which part was wrong.")
    state.patient_id, state.access = match["id"], match["access"]
    return {"verified": True, "patient": match["name"], "caller": match["caller"].split()[0],
            "access": match["access"], "access_meaning": "billing = bill/insurance/discharge info only, no bookings"
            if match["access"] == "billing" else "full access"}


def _admission(c, pid: int) -> dict:
    adm = db.row(c, "SELECT a.*, d.name AS doctor, d.dept FROM admissions a LEFT JOIN doctors d ON d.id=a.doctor_id "
                    "WHERE a.patient_id=? ORDER BY a.admitted_at DESC LIMIT 1", pid)
    if not adm:
        raise ActionRefused("No admission found for this patient.")
    return adm


def admission_status(state: CallState) -> dict:
    pid = _need_patient(state)
    with db.tx() as c:
        a = _admission(c, pid)
    keys = ("status", "ward", "bed", "doctor", "dept", "admitted_at", "expected_discharge", "discharged_at")
    return {k: a[k] for k in keys if a[k] is not None}


def _bill(c, pid: int) -> tuple[dict, dict, dict | None]:
    a = _admission(c, pid)
    bill = db.row(c, "SELECT * FROM bills WHERE admission_id=?", a["id"])
    claim = db.row(c, "SELECT * FROM insurance_claims WHERE admission_id=?", a["id"])
    return a, bill, claim


def bill_summary(state: CallState) -> dict:
    pid = _need_patient(state)
    with db.tx() as c:
        a, bill, claim = _bill(c, pid)
        total = db.row(c, "SELECT COALESCE(SUM(amount_inr),0) AS t FROM bill_items WHERE bill_id=?", bill["id"])["t"]
    insured = claim["approved_inr"] if claim else 0
    return {"bill_status": bill["status"], "total_inr": total, "deposit_paid_inr": bill["deposit_paid_inr"],
            "insurance_approved_inr": insured,
            "balance_payable_by_patient_inr": max(total - bill["deposit_paid_inr"] - insured, 0),
            "note": "Insurance amount may change until final approval." if claim and claim["status"] != "final_approved" else None}


def bill_breakdown(state: CallState) -> dict:
    pid = _need_patient(state)
    with db.tx() as c:
        _, bill, _ = _bill(c, pid)
        items = db.rows(c, "SELECT category, description, amount_inr FROM bill_items WHERE bill_id=? "
                           "ORDER BY amount_inr DESC", bill["id"])
    return {"items": items}


def insurance_status(state: CallState) -> dict:
    pid = _need_patient(state)
    with db.tx() as c:
        _, _, claim = _bill(c, pid)
    if not claim:
        return {"insurance": "none on file (cash patient)"}
    keys = ("insurer", "tpa", "status", "approved_inr", "query_note", "updated_at")
    return {k: claim[k] for k in keys if claim[k] is not None}


def discharge_status(state: CallState) -> dict:
    pid = _need_patient(state)
    with db.tx() as c:
        a = _admission(c, pid)
        steps = db.rows(c, "SELECT step, done, note FROM discharge_steps WHERE admission_id=?", a["id"])
    pending = [{"step": STEP_LABELS[s["step"]], **({"note": s["note"]} if s["note"] else {})} for s in steps if not s["done"]]
    return {"admission_status": a["status"], "expected_discharge": a["expected_discharge"],
            "pending_steps": pending, "done_steps": [STEP_LABELS[s["step"]] for s in steps if s["done"]],
            "ready": a["status"] != "discharged" and bool(steps) and not pending}


def free_slots(state: CallState, department: str) -> dict:
    _need_patient(state)
    with db.tx() as c:
        slots = db.rows(c, "SELECT s.id AS slot_id, d.name AS doctor, d.dept, s.start FROM slots s "
                           "JOIN doctors d ON d.id=s.doctor_id WHERE s.booked_patient_id IS NULL "
                           "AND (lower(d.dept) LIKE ? OR lower(d.name) LIKE ?) ORDER BY s.start LIMIT 5",
                        f"%{department.lower()}%", f"%{department.lower()}%")
    return {"slots": slots} if slots else {"slots": [], "note": "No free slots for that department or doctor."}


# ---------- mutating: prepare -> confirm ----------

def prepare_book_appointment(state: CallState, slot_id: int) -> dict:
    pid = _need_patient(state, need="full")
    with db.tx() as c:
        s = db.row(c, "SELECT s.*, d.name AS doctor, d.dept FROM slots s JOIN doctors d ON d.id=s.doctor_id "
                      "WHERE s.id=?", slot_id)
        if not s or s["booked_patient_id"] is not None:
            raise ActionRefused("That slot is not available. Call free_slots again.")
        p = db.row(c, "SELECT name FROM patients WHERE id=?", pid)
    return actions.prepare(state, "book_appointment", {"slot_id": slot_id}, {
        "action": "book appointment", "patient": p["name"], "doctor": s["doctor"], "dept": s["dept"], "when": s["start"],
    })


def prepare_bill_copy(state: CallState, channel: str) -> dict:
    pid = _need_patient(state)
    if channel not in ("sms", "email"):
        raise ActionRefused("channel must be sms or email")
    return actions.prepare(state, "bill_copy", {"channel": channel, "patient_id": pid}, {
        "action": "send itemised bill copy", "channel": channel, "to": "registered contact",
    })


def prepare_ticket(state: CallState, summary: str) -> dict:
    _need_patient(state)
    return actions.prepare(state, "ticket", {"summary": summary[:300]},
                           {"action": "raise a callback ticket", "summary": summary[:300]})


def commit(p: PendingAction, state: CallState) -> dict:
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    with db.tx() as c:
        if p.kind == "book_appointment":
            cur = c.execute("UPDATE slots SET booked_patient_id=? WHERE id=? AND booked_patient_id IS NULL",
                            (state.patient_id, p.params["slot_id"]))
            if cur.rowcount != 1:
                raise ActionRefused("Slot was just taken. Offer other slots.")
            ref = actions.new_ref("APT")
            c.execute("INSERT INTO appointments (patient_id, slot_id, ref, action_id, created_at) VALUES (?,?,?,?,?)",
                      (state.patient_id, p.params["slot_id"], ref, p.id, now))
            return {"reference": ref}
        if p.kind == "bill_copy":
            ref = actions.new_ref("BIL")
            c.execute("INSERT INTO requests (patient_id, kind, channel, ref, action_id, created_at) VALUES (?,?,?,?,?,?)",
                      (p.params["patient_id"], "bill_copy", p.params["channel"], ref, p.id, now))
            return {"reference": ref, "eta": "within 30 minutes"}
        if p.kind == "ticket":
            ref = actions.new_ref("TKT")
            c.execute("INSERT INTO requests (patient_id, kind, channel, ref, action_id, created_at) VALUES (?,?,?,?,?,?)",
                      (state.patient_id, "callback:" + p.params["summary"], "phone", ref, p.id, now))
            return {"reference": ref, "callback_within_hours": 4}
    raise RuntimeError(f"unknown action kind {p.kind}")
