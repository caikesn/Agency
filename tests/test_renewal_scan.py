from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_db
from app.main import app
from app.models import Broker, Client, Policy, RenewalFlag
from app.services.renewal_scan import scan_renewals

TODAY = date(2026, 8, 10)


def _policy(db: Session, broker: Broker, days_out: int, policy_type: str) -> Policy:
    client = Client(
        broker_id=broker.id,
        full_name=f"C {policy_type}",
        phone_number=f"+1555000{days_out:04d}",
    )
    db.add(client)
    db.flush()
    policy = Policy(
        client_id=client.id,
        broker_id=broker.id,
        policy_type=policy_type,
        renewal_date=TODAY + timedelta(days=days_out),
    )
    db.add(policy)
    db.commit()
    return policy


def test_flags_only_policies_inside_the_window(db: Session, broker: Broker) -> None:
    inside = _policy(db, broker, 10, "auto")
    boundary = _policy(db, broker, 30, "home")
    outside = _policy(db, broker, 31, "commercial")
    expired = _policy(db, broker, -1, "umbrella")

    result = scan_renewals(db, window_days=30, today=TODAY)

    assert result.flags_created == 2
    assert set(result.policy_ids) == {inside.id, boundary.id}
    assert outside.id not in result.policy_ids
    assert expired.id not in result.policy_ids


def test_policy_renewing_today_is_flagged(db: Session, broker: Broker) -> None:
    today_policy = _policy(db, broker, 0, "auto")

    result = scan_renewals(db, window_days=30, today=TODAY)

    assert result.policy_ids == [today_policy.id]


def test_flag_records_the_window_and_starts_unnotified(db: Session, broker: Broker) -> None:
    _policy(db, broker, 5, "auto")

    scan_renewals(db, window_days=30, today=TODAY)

    flag = db.execute(select(RenewalFlag)).scalar_one()
    assert flag.window_days == 30
    assert flag.notified is False
    assert flag.flagged_at is not None


def test_rerunning_the_scan_does_not_duplicate_flags(db: Session, broker: Broker) -> None:
    _policy(db, broker, 5, "auto")

    scan_renewals(db, window_days=30, today=TODAY)
    second = scan_renewals(db, window_days=30, today=TODAY)

    assert second.flags_created == 0
    assert len(db.execute(select(RenewalFlag)).scalars().all()) == 1


def test_acknowledged_flag_still_suppresses_a_duplicate(db: Session, broker: Broker) -> None:
    """Stricter than the design doc's SQL, which only excluded notified=true."""
    _policy(db, broker, 5, "auto")
    scan_renewals(db, window_days=30, today=TODAY)
    flag = db.execute(select(RenewalFlag)).scalar_one()
    flag.notified = True
    db.commit()

    assert scan_renewals(db, window_days=30, today=TODAY).flags_created == 0


def test_window_is_configurable(db: Session, broker: Broker) -> None:
    _policy(db, broker, 45, "auto")

    assert scan_renewals(db, window_days=30, today=TODAY).flags_created == 0
    assert scan_renewals(db, window_days=60, today=TODAY).flags_created == 1


def test_scan_can_be_limited_to_one_broker(db: Session, broker: Broker) -> None:
    other = Broker(name="Other Agency", phone_number="+15550002222")
    db.add(other)
    db.commit()
    _policy(db, broker, 5, "auto")
    _policy(db, other, 5, "home")

    result = scan_renewals(db, window_days=30, today=TODAY, broker_id=broker.id)

    assert result.flags_created == 1


# --- POST /jobs/renewal-scan ---------------------------------------------


@pytest.fixture
def api(db: Session) -> TestClient:
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_settings] = lambda: Settings(
        import_api_key="secret-key", renewal_window_days=30
    )
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_endpoint_requires_the_api_key(api: TestClient, db: Session, broker: Broker) -> None:
    _policy(db, broker, 5, "auto")

    assert api.post("/jobs/renewal-scan").status_code == 401
    assert db.execute(select(RenewalFlag)).scalars().all() == []


def test_endpoint_scans_with_the_configured_default_window(
    api: TestClient, db: Session, broker: Broker
) -> None:
    _policy(db, broker, 5, "auto")

    response = api.post("/jobs/renewal-scan", headers={"X-API-Key": "secret-key"})

    assert response.status_code == 200
    assert response.json() == {
        "window_days": 30,
        "flags_created": 1,
        "policy_ids": [db.execute(select(Policy.id)).scalar_one()],
    }


def test_endpoint_accepts_a_window_override(api: TestClient, db: Session, broker: Broker) -> None:
    _policy(db, broker, 45, "auto")

    response = api.post(
        "/jobs/renewal-scan", params={"window_days": 60}, headers={"X-API-Key": "secret-key"}
    )

    assert response.json()["window_days"] == 60
    assert response.json()["flags_created"] == 1


def test_endpoint_rejects_an_out_of_range_window(api: TestClient) -> None:
    response = api.post(
        "/jobs/renewal-scan", params={"window_days": 0}, headers={"X-API-Key": "secret-key"}
    )

    assert response.status_code == 422
