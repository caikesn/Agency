from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Broker, Call, Client, Message
from app.services.missed_call import handle_call_status


def test_missed_call_from_unknown_number_creates_client_and_sends_generic_sms(
    db: Session, broker: Broker, sms
) -> None:
    call = handle_call_status(
        db,
        sms,
        broker=broker,
        call_sid="CA1",
        from_number="(555) 123-4567",
        call_status="no-answer",
    )

    client = db.execute(select(Client)).scalar_one()
    assert client.phone_number == "+15551234567"
    assert client.source == "inbound_call"
    assert client.full_name is None

    to, body = sms.sent[0]
    assert to == "+15551234567"
    assert "Hi " not in body
    assert "Acme Insurance" in body
    assert body.endswith("Reply STOP to opt out.")

    message = db.execute(select(Message)).scalar_one()
    assert message.call_id == call.id
    assert message.client_id == client.id
    assert message.direction == "outbound"
    assert message.twilio_message_sid is not None


def test_missed_call_from_known_client_personalizes_and_reuses_client(
    db: Session, broker: Broker, sms
) -> None:
    db.add(
        Client(
            broker_id=broker.id,
            full_name="Dana Reyes",
            phone_number="+15551234567",
            source="csv_import",
        )
    )
    db.commit()

    handle_call_status(
        db, sms, broker=broker, call_sid="CA2", from_number="+15551234567", call_status="busy"
    )

    assert len(db.execute(select(Client)).scalars().all()) == 1
    assert sms.sent[0][1].startswith("Hi Dana,")


def test_completed_call_is_logged_but_no_sms_is_sent(db: Session, broker: Broker, sms) -> None:
    handle_call_status(
        db, sms, broker=broker, call_sid="CA3", from_number="+15551234567", call_status="completed"
    )

    assert sms.sent == []
    assert db.execute(select(Message)).scalars().all() == []
    assert db.execute(select(Call)).scalar_one().status == "completed"


def test_duplicate_webhook_for_same_call_sid_sends_only_one_sms(
    db: Session, broker: Broker, sms
) -> None:
    for _ in range(2):
        handle_call_status(
            db,
            sms,
            broker=broker,
            call_sid="CA4",
            from_number="+15551234567",
            call_status="no-answer",
        )

    assert len(sms.sent) == 1
    assert len(db.execute(select(Call)).scalars().all()) == 1
    assert len(db.execute(select(Message)).scalars().all()) == 1


def test_unusable_from_number_is_skipped(db: Session, broker: Broker, sms) -> None:
    assert (
        handle_call_status(
            db, sms, broker=broker, call_sid="CA5", from_number="anonymous", call_status="no-answer"
        )
        is None
    )
    assert sms.sent == []


def test_sms_failure_still_records_the_call(db: Session, broker: Broker, sms) -> None:
    sms.fail = True

    handle_call_status(
        db, sms, broker=broker, call_sid="CA6", from_number="+15551234567", call_status="no-answer"
    )

    assert db.execute(select(Call)).scalar_one().status == "no-answer"
    assert db.execute(select(Message)).scalars().all() == []


def test_retry_after_sms_failure_sends_text_on_next_callback(
    db: Session, broker: Broker, sms
) -> None:
    sms.fail = True
    handle_call_status(
        db, sms, broker=broker, call_sid="CA7", from_number="+15551234567", call_status="no-answer"
    )

    assert sms.sent == []
    assert db.execute(select(Message)).scalars().all() == []
    calls_after_failure = db.execute(select(Call)).scalars().all()
    assert len(calls_after_failure) == 1
    assert calls_after_failure[0].status == "no-answer"

    sms.fail = False
    handle_call_status(
        db, sms, broker=broker, call_sid="CA7", from_number="+15551234567", call_status="no-answer"
    )

    assert len(sms.sent) == 1
    calls = db.execute(select(Call)).scalars().all()
    assert len(calls) == 1
    messages = db.execute(select(Message)).scalars().all()
    assert len(messages) == 1
    assert messages[0].call_id == calls[0].id


def test_non_missed_callback_then_missed_callback_sends_exactly_one_text(
    db: Session, broker: Broker, sms
) -> None:
    handle_call_status(
        db, sms, broker=broker, call_sid="CA8", from_number="+15551234567", call_status="ringing"
    )

    assert sms.sent == []
    assert db.execute(select(Message)).scalars().all() == []

    handle_call_status(
        db, sms, broker=broker, call_sid="CA8", from_number="+15551234567", call_status="no-answer"
    )

    assert len(sms.sent) == 1
    calls = db.execute(select(Call)).scalars().all()
    assert len(calls) == 1
    assert calls[0].status == "no-answer"
    messages = db.execute(select(Message)).scalars().all()
    assert len(messages) == 1
    assert messages[0].call_id == calls[0].id


def test_duplicate_after_successful_send_still_suppresses_second_text(
    db: Session, broker: Broker, sms
) -> None:
    for _ in range(2):
        handle_call_status(
            db,
            sms,
            broker=broker,
            call_sid="CA9",
            from_number="+15551234567",
            call_status="no-answer",
        )

    assert len(sms.sent) == 1
    assert len(db.execute(select(Call)).scalars().all()) == 1
    assert len(db.execute(select(Message)).scalars().all()) == 1


def test_concurrent_message_insert_race_returns_call_without_second_send(
    db: Session, broker: Broker, sms, monkeypatch
) -> None:
    call = handle_call_status(
        db, sms, broker=broker, call_sid="CA10", from_number="+15551234567", call_status="no-answer"
    )
    assert call is not None
    assert len(sms.sent) == 1
    assert len(db.execute(select(Message)).scalars().all()) == 1

    # Simulate a second delivery that raced past the "already texted" check
    # (the narrow TOCTOU window a true concurrent process could hit) and only
    # collides with the real unique constraint on Message.call_id when it
    # tries to flush its own Message row.
    monkeypatch.setattr("app.services.missed_call._already_texted", lambda db, call_id: False)

    result = handle_call_status(
        db, sms, broker=broker, call_sid="CA10", from_number="+15551234567", call_status="no-answer"
    )

    assert result is not None
    assert result.id == call.id
    assert len(sms.sent) == 1
    assert len(db.execute(select(Call)).scalars().all()) == 1
    assert len(db.execute(select(Message)).scalars().all()) == 1


def test_audit_log_marks_a_repeat_caller_as_matched(
    db: Session, broker: Broker, sms, caplog
) -> None:
    """A second call from the same number is a known contact, even though the
    client's `source` still reads "inbound_call" from the first one."""
    handle_call_status(
        db, sms, broker=broker, call_sid="CA1", from_number="+15551234567",
        call_status="no-answer",
    )

    with caplog.at_level("INFO", logger="app.services.missed_call"):
        handle_call_status(
            db, sms, broker=broker, call_sid="CA2", from_number="+15551234567",
            call_status="no-answer",
        )

    audit = [r.getMessage() for r in caplog.records if "call_status_received" in r.getMessage()]
    assert len(audit) == 1
    assert "matched=True" in audit[0]


def test_audit_log_marks_a_first_time_caller_as_unmatched(
    db: Session, broker: Broker, sms, caplog
) -> None:
    with caplog.at_level("INFO", logger="app.services.missed_call"):
        handle_call_status(
            db, sms, broker=broker, call_sid="CA1", from_number="+15559998888",
            call_status="no-answer",
        )

    audit = [r.getMessage() for r in caplog.records if "call_status_received" in r.getMessage()]
    assert len(audit) == 1
    assert "matched=False" in audit[0]
