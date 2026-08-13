import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_db
from app.main import app
from app.models import Broker, Client
from app.routers.imports import MAX_UPLOAD_BYTES

CSV = b"full_name,phone,policy_type,renewal_date\nDana Reyes,5551234567,auto,2026-09-01\n"


def _client_with_key(db: Session, import_api_key: str) -> TestClient:
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_settings] = lambda: Settings(import_api_key=import_api_key)
    return TestClient(app)


@pytest.fixture(autouse=True)
def _clear_overrides() -> None:
    yield
    app.dependency_overrides.clear()


def _post(test_client: TestClient, broker: Broker, headers: dict[str, str] | None = None):
    return test_client.post(
        f"/import/policies?broker_id={broker.id}",
        files={"file": ("policies.csv", CSV, "text/csv")},
        headers=headers or {},
    )


def test_blank_api_key_returns_503_and_writes_nothing(db: Session, broker: Broker) -> None:
    test_client = _client_with_key(db, "")

    response = _post(test_client, broker, headers={"X-API-Key": "anything"})

    assert response.status_code == 503
    assert db.execute(select(Client)).scalar_one_or_none() is None


def test_correct_key_succeeds(db: Session, broker: Broker) -> None:
    test_client = _client_with_key(db, "secret-key")

    response = _post(test_client, broker, headers={"X-API-Key": "secret-key"})

    assert response.status_code == 200
    assert response.json()["clients_created"] == 1
    assert db.execute(select(Client)).scalar_one_or_none() is not None


def test_wrong_key_returns_401_and_writes_nothing(db: Session, broker: Broker) -> None:
    test_client = _client_with_key(db, "secret-key")

    response = _post(test_client, broker, headers={"X-API-Key": "wrong-key"})

    assert response.status_code == 401
    assert db.execute(select(Client)).scalar_one_or_none() is None


def test_missing_key_returns_401_and_writes_nothing(db: Session, broker: Broker) -> None:
    test_client = _client_with_key(db, "secret-key")

    response = _post(test_client, broker)

    assert response.status_code == 401
    assert db.execute(select(Client)).scalar_one_or_none() is None


# --- Upload handling ------------------------------------------------------


def test_windows_encoded_export_imports_instead_of_500ing(db: Session, broker: Broker) -> None:
    """cp1252 is what an Excel "Save as CSV" on Windows actually produces."""
    test_client = _client_with_key(db, "secret-key")
    latin1 = "full_name,phone,policy_type,renewal_date\nRené Muñoz,5551234567,auto,2026-09-01\n"

    response = test_client.post(
        f"/import/policies?broker_id={broker.id}",
        files={"file": ("p.csv", latin1.encode("cp1252"), "text/csv")},
        headers={"X-API-Key": "secret-key"},
    )

    assert response.status_code == 200
    assert response.json()["clients_created"] == 1
    assert db.execute(select(Client)).scalar_one().full_name == "René Muñoz"


def test_oversized_upload_is_rejected_with_413(db: Session, broker: Broker) -> None:
    test_client = _client_with_key(db, "secret-key")
    header = b"full_name,phone,policy_type,renewal_date\n"
    row = b"Dana Reyes,5551234567,auto,2026-09-01\n"
    huge = header + row * ((MAX_UPLOAD_BYTES // len(row)) + 1)

    response = test_client.post(
        f"/import/policies?broker_id={broker.id}",
        files={"file": ("p.csv", huge, "text/csv")},
        headers={"X-API-Key": "secret-key"},
    )

    assert response.status_code == 413
    assert db.execute(select(Client)).scalar_one_or_none() is None
