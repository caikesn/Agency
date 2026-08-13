import pytest

from app.phone import normalize_phone


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("5551234567", "+15551234567"),
        ("(555) 123-4567", "+15551234567"),
        ("+1 555 123 4567", "+15551234567"),
        ("15551234567", "+15551234567"),
        ("+445551234567", "+445551234567"),
    ],
)
def test_normalize_phone_to_e164(raw: str, expected: str) -> None:
    assert normalize_phone(raw) == expected


@pytest.mark.parametrize("raw", [None, "", "   ", "12345"])
def test_normalize_phone_rejects_unusable_input(raw: str | None) -> None:
    assert normalize_phone(raw) is None


@pytest.mark.parametrize(
    "raw",
    [
        "+1",  # country code only
        "+123456",  # 6 digits, below the shortest national number
        "+1 555 123 4567 ext 89",  # extension glued on -> 15 digits of nonsense
        "+1234567890123456",  # 16 digits, past E.164's ceiling
    ],
)
def test_normalize_phone_rejects_out_of_range_international_numbers(raw: str) -> None:
    """A leading '+' is not a free pass: E.164 length limits still apply."""
    assert normalize_phone(raw) is None


@pytest.mark.parametrize("raw", ["+1234567", "+123456789012345"])
def test_normalize_phone_accepts_the_e164_length_boundaries(raw: str) -> None:
    assert normalize_phone(raw) == raw
