"""Kgen Hospital: VerifyAgent (no patient tools) -> ServiceAgent (patient tools + actions)."""
from livekit.agents import RunContext, ToolError, function_tool

from core.base import COMMON_RULES, has_digits, ActionTools, DomainAgent, refusal
from core.state import CallState
from domains.hospital import logic

BRAND = "Kgen Hospital"
SCOPE = dict(scope="Kgen Hospital patients' admission, bills, insurance claims, discharge, appointments and "
                   "Kgen Hospital policies such as visiting hours",
             scope_short="Kgen Hospital patient, billing, insurance and discharge queries")
GREETING = ("Greet the caller as the Kgen Hospital helpline in one short English sentence starting with Namaste, "
            "ask how you can help, and mention they can speak in Hindi or English.")
KEYTERMS = ["Kgen", "Kgen Hospital", "UHID", "discharge", "insurance", "TPA", "cashless", "bill", "ICU",
            "appointment", "Star Health", "HDFC ERGO", "Niva Bupa"]

VERIFY_PROMPT = f"""You are the {BRAND} helpline agent.
The caller is NOT verified. You may answer general {BRAND} policy questions (visiting hours, discharge process,
insurance timelines) from the policy context. Before sharing anything about a patient, verify: ask the caller's
mobile number and the PATIENT's date of birth (or UHID), then call verify_caller. Convert spoken dates to YYYY-MM-DD.
The caller may be the patient or a relative. Never say which detail was wrong.
""" + COMMON_RULES.format(**SCOPE)

SERVICE_PROMPT = f"""You are the {BRAND} helpline agent. The caller is verified for one patient.
Help with admission status, bill total and breakdown, insurance claim status, discharge status, follow-up
appointments, bill copies and callback tickets. For discharge questions, call discharge_status and explain only
the pending steps, using IRDAI timelines from the policy context. Never give medical advice or diagnosis details.
If a tool says the caller has billing-only access, explain politely and offer a callback ticket.
""" + COMMON_RULES.format(**SCOPE)


class HospitalVerifyAgent(DomainAgent):
    domain = "hospital"

    def __init__(self, rag, chat_ctx=None):
        super().__init__(VERIFY_PROMPT, rag, chat_ctx)

    @function_tool()
    async def verify_caller(self, context: RunContext[CallState], mobile: str,
                            patient_dob: str | None = None, uhid: str | None = None):
        """Verify the caller for a patient. Call ONLY when the caller has actually said their mobile AND the patient's DOB or UHID; otherwise just ask. patient_dob: YYYY-MM-DD, uhid like KH100231."""
        if not (has_digits(mobile) and (has_digits(patient_dob) or has_digits(uhid))):  # "" / "?" placeholders
            raise ToolError("Not verified: the caller has not given these yet. Ask for their mobile number and the patient's date of birth or UHID.")
        refusal(logic.verify_caller, context.userdata, mobile, patient_dob, uhid)
        # return ONLY the handoff: a follow-up reply on this (draining) agent runs with tool_choice="none",
        # which gpt-oss on Groq violates. The service agent replies itself in on_enter.
        return HospitalServiceAgent(self.rag, chat_ctx=self.chat_ctx.copy(exclude_instructions=True))


class HospitalServiceAgent(ActionTools, DomainAgent):
    domain = "hospital"
    commit = staticmethod(logic.commit)

    def __init__(self, rag, chat_ctx=None):
        super().__init__(SERVICE_PROMPT, rag, chat_ctx)

    @function_tool()
    async def admission_status(self, context: RunContext[CallState]) -> dict:
        """Ward, bed, doctor, admission date and expected discharge date."""
        return refusal(logic.admission_status, context.userdata)

    @function_tool()
    async def bill_summary(self, context: RunContext[CallState]) -> dict:
        """Bill total, deposit paid, insurance approved amount and balance the family must pay."""
        return refusal(logic.bill_summary, context.userdata)

    @function_tool()
    async def bill_breakdown(self, context: RunContext[CallState]) -> dict:
        """Itemised bill lines by category."""
        return refusal(logic.bill_breakdown, context.userdata)

    @function_tool()
    async def insurance_status(self, context: RunContext[CallState]) -> dict:
        """Insurance claim status, approved amount and any query raised by the insurer."""
        return refusal(logic.insurance_status, context.userdata)

    @function_tool()
    async def discharge_status(self, context: RunContext[CallState]) -> dict:
        """Discharge checklist: which steps are done and which are pending."""
        return refusal(logic.discharge_status, context.userdata)

    @function_tool()
    async def free_slots(self, context: RunContext[CallState], department_or_doctor: str) -> dict:
        """Free appointment slots for a department (e.g. cardiology) or doctor name."""
        return refusal(logic.free_slots, context.userdata, department_or_doctor)

    @function_tool()
    async def prepare_book_appointment(self, context: RunContext[CallState], slot_id: int) -> dict:
        """Step 1 of booking a follow-up appointment in a free slot."""
        return refusal(logic.prepare_book_appointment, context.userdata, slot_id)

    @function_tool()
    async def prepare_bill_copy(self, context: RunContext[CallState], channel: str) -> dict:
        """Step 1 of sending the itemised bill. channel: sms | email."""
        return refusal(logic.prepare_bill_copy, context.userdata, channel)

    @function_tool()
    async def prepare_ticket(self, context: RunContext[CallState], summary: str) -> dict:
        """Step 1 of raising a callback ticket when you cannot solve the issue."""
        return refusal(logic.prepare_ticket, context.userdata, summary)
