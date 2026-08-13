import re

_NON_DIGITS = re.compile(r"[^\d]")
# "ext", "x", "call after 6" - a number with letters in it carries an
# instruction we can't dial. Stripping the letters silently would text the
# wrong destination, so reject the whole value instead.
_HAS_LETTERS = re.compile(r"[A-Za-z]")
_MIN_NATIONAL_DIGITS = 10
# E.164 allows at most 15 digits, and no country's numbers are shorter than 7
# (ITU-T E.164 plus the shortest national number in use). A "+"-prefixed value
# outside that range is a typo or an extension glued on, not a dialable number.
_MIN_E164_DIGITS = 7
_MAX_E164_DIGITS = 15


def normalize_phone(raw: str | None, default_country_code: str = "1") -> str | None:
    """Normalize a phone number to E.164, or return None if it is unusable.

    Numbers already carrying a '+' are treated as international and only need
    to fall inside E.164's length limits. Bare numbers are assumed to be in
    `default_country_code` (North America by default) and must be exactly the
    national length.
    """
    if not raw or not raw.strip():
        return None
    if _HAS_LETTERS.search(raw):
        return None

    had_plus = raw.strip().startswith("+")
    digits = _NON_DIGITS.sub("", raw)
    if not digits:
        return None

    if had_plus:
        if not _MIN_E164_DIGITS <= len(digits) <= _MAX_E164_DIGITS:
            return None
        return f"+{digits}"
    if len(digits) == _MIN_NATIONAL_DIGITS:
        return f"+{default_country_code}{digits}"
    if len(digits) == _MIN_NATIONAL_DIGITS + len(default_country_code) and digits.startswith(
        default_country_code
    ):
        return f"+{digits}"
    return None
