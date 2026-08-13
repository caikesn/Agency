from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_db
from app.main import app
from app.models import Broker, Client, Message, Policy, RenewalFlag

PASSWORD = "dashboard-secret"


def _configure(db: Session, dashboard_password: str) -> None:
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_settings] = lambda: Settings(
        dashboard_password=dashboard_password
    )


@pytest.fixture
def client(db: Session) -> TestClient:
    """A logged-in dashboard client."""
    _configure(db, PASSWORD)
    with TestClient(app) as test_client:
        test_client.auth = ("broker", PASSWORD)
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def anonymous(db: Session) -> TestClient:
    _configure(db, PASSWORD)
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def seeded(db: Session, broker: Broker) -> RenewalFlag:
    contact = Client(broker_id=broker.id, full_name="Dana Reyes", phone_number="+15551234567")
    db.add(contact)
    db.flush()
    db.add(
        Message(
            broker_id=broker.id,
            client_id=contact.id,
            direction="outbound",
            body="Hi Dana, sorry we missed your call - this is Acme Insurance.",
        )
    )
    policy = Policy(
        client_id=contact.id,
        broker_id=broker.id,
        policy_type="auto",
        renewal_date=date(2026, 9, 1),
    )
    db.add(policy)
    db.flush()
    flag = RenewalFlag(policy_id=policy.id, window_days=30)
    db.add(flag)
    db.commit()
    db.refresh(flag)
    return flag


def test_dashboard_shows_messages_and_flags(client: TestClient, seeded: RenewalFlag) -> None:
    response = client.get("/")

    assert response.status_code == 200
    body = response.text
    assert "Dana Reyes" in body
    assert "sorry we missed your call" in body
    assert "auto" in body
    assert "2026-09-01" in body


def test_dashboard_renders_when_there_is_nothing_to_show(client: TestClient) -> None:
    response = client.get("/")

    assert response.status_code == 200
    assert "No renewals flagged right now." in response.text
    assert "No texts sent yet." in response.text


def test_dashboard_hides_inbound_messages(
    client: TestClient, db: Session, broker: Broker, seeded: RenewalFlag
) -> None:
    contact = db.get(Client, seeded.policy.client_id)
    db.add(
        Message(
            broker_id=broker.id,
            client_id=contact.id,
            direction="inbound",
            body="STOP replying to me please",
        )
    )
    db.commit()

    assert "STOP replying to me please" not in client.get("/").text


def test_dashboard_escapes_client_supplied_text(
    client: TestClient, db: Session, seeded: RenewalFlag
) -> None:
    contact = db.get(Client, seeded.policy.client_id)
    contact.full_name = "<script>alert(1)</script>"
    db.commit()

    body = client.get("/").text
    assert "<script>alert(1)</script>" not in body
    assert "&lt;script&gt;" in body


def test_acknowledging_a_flag_hides_it(
    client: TestClient, db: Session, seeded: RenewalFlag
) -> None:
    response = client.post(f"/flags/{seeded.id}/acknowledge", follow_redirects=False)

    assert response.status_code == 303
    db.refresh(seeded)
    assert seeded.notified is True
    assert "2026-09-01" not in client.get("/").text


def test_acknowledging_an_unknown_flag_is_404(client: TestClient) -> None:
    assert client.post("/flags/does-not-exist/acknowledge").status_code == 404


# --- Access control -------------------------------------------------------


def test_dashboard_rejects_anonymous_visitors(anonymous: TestClient, seeded: RenewalFlag) -> None:
    response = anonymous.get("/")

    assert response.status_code == 401
    assert "Dana Reyes" not in response.text


def test_dashboard_rejects_a_wrong_password(anonymous: TestClient, seeded: RenewalFlag) -> None:
    anonymous.auth = ("broker", "wrong-password")

    assert anonymous.get("/").status_code == 401


def test_acknowledge_rejects_anonymous_visitors(
    anonymous: TestClient, db: Session, seeded: RenewalFlag
) -> None:
    response = anonymous.post(f"/flags/{seeded.id}/acknowledge", follow_redirects=False)

    assert response.status_code == 401
    db.refresh(seeded)
    assert seeded.notified is False


def test_dashboard_is_unavailable_when_no_password_is_configured(
    db: Session, seeded: RenewalFlag
) -> None:
    _configure(db, "")
    with TestClient(app) as test_client:
        test_client.auth = ("broker", "")
        response = test_client.get("/")
    app.dependency_overrides.clear()

    assert response.status_code == 503
    assert "Dana Reyes" not in response.text
