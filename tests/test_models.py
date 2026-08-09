from datetime import UTC, date, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Broker, Call, Client, Message, Policy, RenewalFlag


def test_broker_gets_uuid_and_created_at(broker: Broker) -> None:
    assert len(broker.id) == 36
    assert broker.created_at is not None


def test_client_policy_flag_round_trip(db: Session, broker: Broker) -> None:
    client = Client(
        broker_id=broker.id,
        full_name="Dana Reyes",
        phone_number="+15551234567",
        source="csv_import",
    )
    db.add(client)
    db.flush()

    policy = Policy(
        client_id=client.id,
        broker_id=broker.id,
        policy_type="auto",
        renewal_date=date(2026, 9, 1),
    )
    db.add(policy)
    db.flush()

    db.add(RenewalFlag(policy_id=policy.id, window_days=30))
    db.commit()

    stored = db.execute(select(RenewalFlag)).scalar_one()
    assert stored.notified is False
    assert stored.policy.client.full_name == "Dana Reyes"


def test_message_call_id_is_unique(db: Session, broker: Broker) -> None:
    client = Client(broker_id=broker.id, phone_number="+15551234567", source="inbound_call")
    db.add(client)
    db.flush()

    call = Call(
        broker_id=broker.id,
        client_id=client.id,
        twilio_call_sid="CA_UNIQUE",
        from_number="+15551234567",
        status="no-answer",
        ended_at=datetime.now(UTC),
    )
    db.add(call)
    db.flush()

    db.add(
        Message(
            broker_id=broker.id,
            client_id=client.id,
            call_id=call.id,
            direction="outbound",
            body="first text",
        )
    )
    db.commit()

    db.add(
        Message(
            broker_id=broker.id,
            client_id=client.id,
            call_id=call.id,
            direction="outbound",
            body="second text",
        )
    )
    with pytest.raises(IntegrityError):
        db.flush()
