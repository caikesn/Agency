import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from twilio.request_validator import RequestValidator

from app.config import Settings, get_settings
from app.db import get_db
from app.main import app
from app.models import Broker, Call, Message
from app.twilio_client import get_sms_sender

AUTH_TOKEN = "test_auth_token"
URL = "http://testserver/webhooks/call-status"


@pytest.fixture
def client(db: Session, sms) -> TestClient:
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_sms_sender] = lambda: sms
    app.dependency_overrides[get_settings] = lambda: Settings(
        twilio_auth_token=AUTH_TOKEN, public_base_url="http://testserver"
    )
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def empty_token_client(db: Session, sms) -> TestClient:
    """App configured exactly as it would be if TWILIO_AUTH_TOKEN was never set."""
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_sms_sender] = lambda: sms
    app.dependency_overrides[get_settings] = lambda: Settings(
        twilio_auth_token="", public_base_url="http://testserver"
    )
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _signed(form: dict[str, str], url: str = URL, token: str = AUTH_TOKEN) -> dict[str, str]:
    return {"X-Twilio-Signature": RequestValidator(token).compute_signature(url, form)}


def test_health(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}


def test_signed_missed_call_sends_sms(client: TestClient, db: Session, broker: Broker, sms) -> None:
    form = {
        "CallSid": "CA100",
        "From": "+15551234567",
        "To": broker.phone_number,
        "CallStatus": "no-answer",
    }

    response = client.post("/webhooks/call-status", data=form, headers=_signed(form))

    assert response.status_code == 204
    assert len(sms.sent) == 1
    assert db.execute(select(Message)).scalar_one().body.endswith("Reply STOP to opt out.")


def test_unsigned_request_is_rejected_and_does_nothing(
    client: TestClient, db: Session, broker: Broker, sms
) -> None:
    form = {
        "CallSid": "CA101",
        "From": "+15551234567",
        "To": broker.phone_number,
        "CallStatus": "no-answer",
    }

    response = client.post("/webhooks/call-status", data=form)

    assert response.status_code == 403
    assert sms.sent == []
    assert db.execute(select(Call)).scalar_one_or_none() is None


def test_empty_auth_token_signature_is_rejected(
    empty_token_client: TestClient, db: Session, broker: Broker, sms
) -> None:
    """The attack: sign with RequestValidator("") the way an attacker would, against an
    app whose TWILIO_AUTH_TOKEN was never configured. Must fail against pre-fix code."""
    form = {
        "CallSid": "CA103",
        "From": "+15551234567",
        "To": broker.phone_number,
        "CallStatus": "no-answer",
    }

    response = empty_token_client.post(
        "/webhooks/call-status", data=form, headers=_signed(form, token="")
    )

    assert response.status_code == 403
    assert sms.sent == []
    assert db.execute(select(Call)).scalar_one_or_none() is None


def test_signed_request_with_query_string_still_validates(
    client: TestClient, broker: Broker, sms
) -> None:
    form = {
        "CallSid": "CA104",
        "From": "+15551234567",
        "To": broker.phone_number,
        "CallStatus": "no-answer",
    }
    url_with_query = f"{URL}?source=pilot"

    response = client.post(
        "/webhooks/call-status?source=pilot", data=form, headers=_signed(form, url=url_with_query)
    )

    assert response.status_code == 204
    assert len(sms.sent) == 1


def test_unknown_destination_number_returns_404(client: TestClient, broker: Broker, sms) -> None:
    form = {
        "CallSid": "CA102",
        "From": "+15551234567",
        "To": "+15558887777",
        "CallStatus": "no-answer",
    }

    response = client.post("/webhooks/call-status", data=form, headers=_signed(form))

    assert response.status_code == 404
    assert sms.sent == []
