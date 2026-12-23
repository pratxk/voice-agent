"""Structure validation for spoken values. Meaning stays with the model; code checks shape."""
import re
from datetime import date

MAX_VERIFY_ATTEMPTS = 3


def mobile(raw: str) -> str:
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) < 10:
        raise ValueError("Mobile number must have 10 digits.")
    return digits[-10:]  # drops +91 / 0 prefixes


def iso_date(raw: str) -> str:
    """Model is asked for YYYY-MM-DD; reject anything else instead of guessing."""
    try:
        return date.fromisoformat((raw or "").strip()).isoformat()
    except ValueError:
        raise ValueError("Date must be YYYY-MM-DD.") from None


def last4(raw: str) -> str:
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) != 4:
        raise ValueError("Give exactly the last 4 digits.")
    return digits
