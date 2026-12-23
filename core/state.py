"""The one authoritative per-call state. Trusted fields are written only by code after a DB match."""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class PendingAction:
    id: str
    kind: str
    params: dict
    readback: dict
    created_turn: int


@dataclass
class CallState:
    domain: str
    caller_id: str | None = None          # trusted (SIP caller id); None in console/chat
    customer_id: int | None = None        # bank: verified customer
    patient_id: int | None = None         # hospital: patient the caller may ask about
    access: str | None = None             # hospital: "self" | "full" | "billing"
    verify_attempts: int = 0
    user_turn: int = 0                    # bumped on each committed user message
    pending: PendingAction | None = None
    receipts: list[dict] = field(default_factory=list)

    @property
    def verified(self) -> bool:
        return self.customer_id is not None or self.patient_id is not None
