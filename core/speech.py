"""Text -> speech-ready text. Every number is rewritten as ENGLISH words before TTS, so a Hindi TTS voice
never reads digits in Hindi: codes char by char, phone/card digits one by one, amounts Indian-style."""
import re
from collections.abc import AsyncIterable

from num2words import num2words

DIGIT = {str(i): w for i, w in enumerate("zero one two three four five six seven eight nine".split())}
MONTHS = "January February March April May June July August September October November December".split()
DEVANAGARI = re.compile(r"[ऀ-ॿ]")

_ISO_DT = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{1,2}):(\d{2}))?\b")
_TIME = re.compile(r"\b(\d{1,2}):(\d{2})\b")
_AMOUNT = re.compile(r"(?:₹|\bRs\.?|\bINR)\s?(\d[\d,]*(?:\.\d{1,2})?)", re.I)
_CODE = re.compile(r"\b(?=[A-Z0-9-]*\d)(?=[A-Z0-9-]*[A-Z])[A-Z0-9]+(?:-[A-Z0-9]+)*\b")  # BLK-7F3A2, KH100231
_GROUPED = re.compile(r"\b\d{1,3}(?:,\d{2,3})+(?:\.\d+)?\b")   # 3,28,520 or 23,410.50
_YEAR = re.compile(rf"\b((?:{'|'.join(MONTHS)})\s)((?:19|20)\d\d)\b")
_LONG_DIGITS = re.compile(r"\b\d(?:[\s-]?\d){3,}\b")             # 4421, 98765 43210, 9 8 7 6
_NUMBER = re.compile(r"\b\d+(?:\.\d+)?\b")


def _words(n: str) -> str:
    return num2words(float(n) if "." in n else int(n), lang="en_IN").replace(",", "")


def _spell(s: str) -> str:
    return " ".join(DIGIT.get(ch, ch) for ch in s if ch.isalnum())


def _date(m: re.Match) -> str:
    y, mo, d, hh, mm = m.groups()
    out = f"{int(d)} {MONTHS[int(mo) - 1]} {y}"
    return out + (f" at {hh}:{mm}" if hh else "")


def _time(m: re.Match) -> str:
    h, mi = int(m.group(1)), int(m.group(2))
    return f"{_words(str(h))} {'o clock' if mi == 0 else ('oh ' if mi < 10 else '') + _words(str(mi))}"


def speakable(text: str) -> str:
    text = _ISO_DT.sub(_date, text)
    text = _TIME.sub(_time, text)
    text = _AMOUNT.sub(lambda m: f"{_words(m.group(1).replace(',', ''))} rupees", text)
    text = _CODE.sub(lambda m: _spell(m.group(0)), text)
    text = _GROUPED.sub(lambda m: _words(m.group(0).replace(",", "")), text)
    text = _YEAR.sub(lambda m: m.group(1) + num2words(int(m.group(2)), to="year"), text)
    text = _LONG_DIGITS.sub(lambda m: _spell(m.group(0)), text)
    return _NUMBER.sub(lambda m: _words(m.group(0)), text)


async def english_numbers(chunks: AsyncIterable[str]) -> AsyncIterable[str]:
    """Streaming wrapper: only rewrite up to the last whitespace so a number is never split across chunks."""
    buf = ""
    async for chunk in chunks:
        buf += chunk
        cut = max(buf.rfind(" "), buf.rfind("\n"))
        if cut > 0:
            yield speakable(buf[: cut + 1])
            buf = buf[cut + 1:]
    if buf:
        yield speakable(buf)


def reply_language(text: str) -> str:
    return "hi" if DEVANAGARI.search(text) else "en"


if __name__ == "__main__":
    for s in ["Your reference is BLK-7F3A2.", "Card ending 4421 is blocked.", "Bill is ₹3,28,520 and deposit Rs 50000.",
              "Slot on 2026-11-28 10:30 with Dr Rao.", "मोबाइल 9876543210 पर SMS भेजा गया, UHID KH100231.",
              "Delivery in 7 days, fee ₹200.", "Born 14 March 1988."]:
        print(f"{s}\n  -> {speakable(s)}")
