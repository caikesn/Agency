import logging
from typing import Protocol
from uuid import uuid4

from twilio.request_validator import RequestValidator
from twilio.rest import Client as TwilioRestClient

from app.config import get_settings

logger = logging.getLogger(__name__)


def is_valid_twilio_signature(
    auth_token: str, signature: str | None, url: str, form: dict[str, str]
) -> bool:
    """Validate the X-Twilio-Signature header against the request URL and body."""
    if not signature:
        return False
    if not auth_token.strip():
        # A validator with no key can never authenticate anything: HMAC-SHA1 keyed on ""
        # is public knowledge, so an empty token must never be treated as valid.
        return False
    return RequestValidator(auth_token).validate(url, form, signature)


class SmsSender(Protocol):
    def send(self, to: str, body: str) -> str | None:
        """Send an SMS and return the provider message SID, or None on failure."""
        ...


class TwilioSmsSender:
    def __init__(self, account_sid: str, auth_token: str, from_number: str) -> None:
        self._client = TwilioRestClient(account_sid, auth_token)
        self._from_number = from_number

    def send(self, to: str, body: str) -> str | None:
        message = self._client.messages.create(to=to, from_=self._from_number, body=body)
        logger.info("sms_sent to=%s sid=%s", to, message.sid)
        return message.sid


class DryRunSmsSender:
    """Logs what would have been sent. Never contacts Twilio.

    Every send logs at WARNING, not INFO, so a deploy left in dry-run mode is
    loud in the logs rather than silently swallowing every follow-up text.
    """

    def send(self, to: str, body: str) -> str | None:
        logger.warning("sms_dry_run NOT SENT to=%s body=%r", to, body)
        return f"DRYRUN-{uuid4()}"


def get_sms_sender() -> SmsSender:
    settings = get_settings()
    if settings.sms_dry_run:
        logger.warning("sms_dry_run_enabled outbound texts are logged, not sent")
        return DryRunSmsSender()
    return TwilioSmsSender(
        settings.twilio_account_sid,
        settings.twilio_auth_token,
        settings.twilio_phone_number,
    )
