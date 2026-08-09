import re

_NON_DIGITS = re.compile(r"[^\d]")
_MIN_NATIONAL_DIGITS = 10


def normalize_phone(raw: str | None, default_country_code: str = "1") -> str | None:
    """Normalize a phone number to E.164, or return None if it is unusable.

    Numbers already carrying a '+' are trusted as international. Bare numbers
    are assumed to be in `default_country_code` (North America by default).
    """
    if not raw or not raw.strip():
        return None

    had_plus = raw.strip().startswith("+")
    digits = _NON_DIGITS.sub("", raw)
    if not digits:
        return None

    if had_plus:
        return f"+{digits}"
    if len(digits) == _MIN_NATIONAL_DIGITS:
        return f"+{default_country_code}{digits}"
    if len(digits) == _MIN_NATIONAL_DIGITS + len(default_country_code) and digits.startswith(
        default_country_code
    ):
        return f"+{digits}"
    return None
