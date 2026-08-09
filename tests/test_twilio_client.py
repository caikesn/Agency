from twilio.request_validator import RequestValidator

from app.twilio_client import is_valid_twilio_signature

AUTH_TOKEN = "test_auth_token"
URL = "https://example.com/webhooks/call-status"
FORM = {"CallSid": "CA123", "From": "+15551234567", "CallStatus": "no-answer"}


def test_accepts_a_correctly_signed_request() -> None:
    signature = RequestValidator(AUTH_TOKEN).compute_signature(URL, FORM)
    assert is_valid_twilio_signature(AUTH_TOKEN, signature, URL, FORM) is True


def test_rejects_a_tampered_body() -> None:
    signature = RequestValidator(AUTH_TOKEN).compute_signature(URL, FORM)
    tampered = {**FORM, "From": "+15559999999"}
    assert is_valid_twilio_signature(AUTH_TOKEN, signature, URL, tampered) is False


def test_rejects_a_missing_signature() -> None:
    assert is_valid_twilio_signature(AUTH_TOKEN, None, URL, FORM) is False


def test_rejects_an_empty_auth_token_even_with_a_signature_valid_for_that_key() -> None:
    """An empty token's HMAC key is public knowledge; it must never authenticate anything."""
    signature = RequestValidator("").compute_signature(URL, FORM)
    assert is_valid_twilio_signature("", signature, URL, FORM) is False


def test_rejects_a_whitespace_only_auth_token() -> None:
    signature = RequestValidator("   ").compute_signature(URL, FORM)
    assert is_valid_twilio_signature("   ", signature, URL, FORM) is False
