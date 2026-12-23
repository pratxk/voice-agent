"""Kgen Bank: VerifyAgent (no account tools) -> ServiceAgent (account tools + actions)."""
from livekit.agents import RunContext, ToolError, function_tool

from core.base import COMMON_RULES, has_digits, ActionTools, DomainAgent, refusal
from core.state import CallState
from domains.bank import logic

BRAND = "Kgen Bank"
SCOPE = dict(scope="Kgen Bank accounts, cards, transactions, disputes and Kgen Bank policies",
             scope_short="your Kgen Bank account and cards")
GREETING = ("Greet the caller as Kgen Bank customer support in one short English sentence starting with Namaste, "
            "ask how you can help, and mention they can speak in Hindi or English.")
KEYTERMS = ["Kgen", "Kgen Bank", "debit card", "credit card", "block", "unblock", "RuPay", "Visa", "Mastercard", "dispute", "replacement card", "UPI", "transaction"]

VERIFY_PROMPT = f"""You are the {BRAND} phone support agent.
Right now the caller is NOT verified. You may answer general {BRAND} policy questions from the policy context.
For anything about their own account or cards (balance, transactions, blocking, disputes), first verify them:
ask for their registered mobile number and date of birth, then call verify_customer. Convert the spoken date
to YYYY-MM-DD yourself. Never say which detail was wrong.
If they report a lost or stolen card, reassure them and verify quickly.
""" + COMMON_RULES.format(**SCOPE)

SERVICE_PROMPT = f"""You are the {BRAND} phone support agent. The caller is verified.
Help them with cards, balance, transactions, blocking cards, disputes, replacement cards and callback tickets.
If they lost a card, list their cards and confirm which one; suggest a replacement after a permanent block.
If they mention a payment they did not make, find it with recent_transactions, offer to block the card and
raise a dispute, and explain RBI liability rules from the policy context.
""" + COMMON_RULES.format(**SCOPE)


class BankVerifyAgent(DomainAgent):
    domain = "bank"

    def __init__(self, rag, chat_ctx=None):
        super().__init__(VERIFY_PROMPT, rag, chat_ctx)

    @function_tool()
    async def verify_customer(self, context: RunContext[CallState], mobile: str, dob: str):
        """Verify the caller. Call ONLY when the caller has actually said both their mobile number and date of birth; otherwise just ask. mobile: 10 digits. dob: YYYY-MM-DD."""
        if not has_digits(mobile, dob):  # gpt-oss sometimes calls with "" or "?" before asking
            raise ToolError("Not verified: the caller has not given these yet. Ask for their registered mobile number and date of birth.")
        refusal(logic.verify_customer, context.userdata, mobile, dob)
        # return ONLY the handoff: a follow-up reply on this (draining) agent runs with tool_choice="none",
        # which gpt-oss on Groq violates. The service agent replies itself in on_enter.
        return BankServiceAgent(self.rag, chat_ctx=self.chat_ctx.copy(exclude_instructions=True))


class BankServiceAgent(ActionTools, DomainAgent):
    domain = "bank"
    commit = staticmethod(logic.commit)

    def __init__(self, rag, chat_ctx=None):
        super().__init__(SERVICE_PROMPT, rag, chat_ctx)

    @function_tool()
    async def list_cards(self, context: RunContext[CallState]) -> dict:
        """All cards of the verified customer with status."""
        return refusal(logic.list_cards, context.userdata)

    @function_tool()
    async def card_status(self, context: RunContext[CallState], card_last4: str) -> dict:
        """Status, limit and outstanding for one card, by its last 4 digits."""
        return refusal(logic.card_status, context.userdata, card_last4)

    @function_tool()
    async def account_balance(self, context: RunContext[CallState]) -> dict:
        """Balances of the customer's accounts."""
        return refusal(logic.account_balance, context.userdata)

    @function_tool()
    async def recent_transactions(self, context: RunContext[CallState], limit: int = 5, card_last4: str | None = None) -> dict:
        """Latest transactions (max 10), optionally for one card. Each has an id used for disputes."""
        return refusal(logic.recent_transactions, context.userdata, limit, card_last4)

    @function_tool()
    async def prepare_block_card(self, context: RunContext[CallState], card_last4: str, reason: str) -> dict:
        """Step 1 of permanently blocking a card. reason: lost | stolen | damaged | suspicious_activity."""
        return refusal(logic.prepare_block_card, context.userdata, card_last4, reason)

    @function_tool()
    async def prepare_dispute(self, context: RunContext[CallState], transaction_id: int, reason: str) -> dict:
        """Step 1 of disputing a transaction the caller did not make or was charged wrongly for."""
        return refusal(logic.prepare_dispute, context.userdata, transaction_id, reason)

    @function_tool()
    async def prepare_replacement_card(self, context: RunContext[CallState], card_last4: str) -> dict:
        """Step 1 of ordering a replacement for a permanently blocked card."""
        return refusal(logic.prepare_replacement_card, context.userdata, card_last4)

    @function_tool()
    async def prepare_ticket(self, context: RunContext[CallState], summary: str) -> dict:
        """Step 1 of raising a callback ticket when you cannot solve the issue."""
        return refusal(logic.prepare_ticket, context.userdata, summary)
