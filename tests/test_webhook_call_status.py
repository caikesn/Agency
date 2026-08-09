import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from twilio.request_validator import RequestValidator

from app.config import Settings, get_settings
from app.db import get_db
from app.main import app
from app.models import Broker, Message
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


def _signed(form: dict[str, str]) -> dict[str, str]:
    return {"X-Twilio-Signature": RequestValidator(AUTH_TOKEN).compute_signature(URL, form)}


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
    client: TestClient, broker: Broker, sms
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
