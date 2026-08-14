from twilio.request_validator import RequestValidator

from app.config import Settings
from app.twilio_client import (
    DryRunSmsSender,
    TwilioSmsSender,
    is_valid_twilio_signature,
)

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


def test_dry_run_sender_returns_a_marked_sid_and_sends_nothing(caplog) -> None:
    sender = DryRunSmsSender()

    with caplog.at_level("WARNING", logger="app.twilio_client"):
        sid = sender.send("+15551234567", "Hi Dana, sorry we missed your call.")

    assert sid.startswith("DRYRUN-")
    # WARNING, not INFO: a deploy stuck in dry-run must be loud.
    assert any(r.levelname == "WARNING" and "NOT SENT" in r.getMessage() for r in caplog.records)


def test_get_sms_sender_honours_the_dry_run_flag(monkeypatch) -> None:
    from app import twilio_client

    monkeypatch.setattr(
        twilio_client, "get_settings", lambda: Settings(sms_dry_run=True)
    )
    assert isinstance(twilio_client.get_sms_sender(), DryRunSmsSender)


def test_get_sms_sender_defaults_to_the_real_twilio_client(monkeypatch) -> None:
    from app import twilio_client

    monkeypatch.setattr(
        twilio_client,
        "get_settings",
        lambda: Settings(twilio_account_sid="AC" + "0" * 32, twilio_auth_token="tok"),
    )
    assert isinstance(twilio_client.get_sms_sender(), TwilioSmsSender)
