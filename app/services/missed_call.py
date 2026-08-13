import logging
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.messaging import missed_call_body
from app.models import Broker, Call, Client, Message
from app.phone import normalize_phone
from app.twilio_client import SmsSender

logger = logging.getLogger(__name__)

MISSED_STATUSES = frozenset({"no-answer", "busy", "failed", "canceled"})


def _already_texted(db: Session, call_id: str) -> bool:
    return (
        db.execute(select(Message).where(Message.call_id == call_id)).scalar_one_or_none()
        is not None
    )


def _find_or_create_client(
    db: Session, broker: Broker, phone_number: str
) -> tuple[Client, bool]:
    """Return the broker's client for this number, and whether we just made it.

    The caller needs the flag for the audit log: `source` can't stand in for it,
    since a repeat caller keeps `source="inbound_call"` from their first call.
    """
    existing = db.execute(
        select(Client).where(Client.broker_id == broker.id, Client.phone_number == phone_number)
    ).scalar_one_or_none()
    if existing is not None:
        return existing, False

    client = Client(broker_id=broker.id, phone_number=phone_number, source="inbound_call")
    db.add(client)
    db.flush()
    logger.info("client_created broker=%s phone=%s source=inbound_call", broker.id, phone_number)
    return client, True


def handle_call_status(
    db: Session,
    sender: SmsSender,
    *,
    broker: Broker,
    call_sid: str,
    from_number: str,
    call_status: str,
) -> Call | None:
    """Record an inbound call and, when it was missed, send the follow-up SMS.

    Idempotent on "did we already text for this call_sid", not on "does a Call
    row exist for this call_sid": a Call row can exist without a text ever
    having been sent (the SMS send failed, or an earlier non-terminal status
    callback landed first), and such a call must still be eligible for the
    text on a later callback. Returns None when the caller's number cannot be
    normalized (e.g. blocked caller ID), since there is nowhere to text.
    """
    existing_call = db.execute(
        select(Call).where(Call.twilio_call_sid == call_sid)
    ).scalar_one_or_none()

    if existing_call is not None:
        if _already_texted(db, existing_call.id):
            logger.info("call_status_duplicate sid=%s status=%s", call_sid, call_status)
            return existing_call

        # A Call row exists but no text was ever sent for it (send failure,
        # or an earlier non-terminal callback). Update it and fall through so
        # a genuinely missed call still gets its follow-up text.
        logger.info(
            "call_status_retry sid=%s previous_status=%s new_status=%s",
            call_sid,
            existing_call.status,
            call_status,
        )
        client = db.get(Client, existing_call.client_id)
        if client is None:
            raise RuntimeError(
                f"Call {existing_call.id} references missing client {existing_call.client_id}"
            )
        phone_number = existing_call.from_number
        existing_call.status = call_status
        existing_call.ended_at = datetime.now(UTC)
        call = existing_call
        # This callback didn't create the client; an earlier one did.
        matched_known_client = True
        db.flush()
    else:
        phone_number = normalize_phone(from_number)
        if phone_number is None:
            logger.warning("call_status_unusable_number sid=%s from=%r", call_sid, from_number)
            return None

        client, created = _find_or_create_client(db, broker, phone_number)
        matched_known_client = not created

        call = Call(
            broker_id=broker.id,
            client_id=client.id,
            twilio_call_sid=call_sid,
            from_number=phone_number,
            status=call_status,
            ended_at=datetime.now(UTC),
        )
        db.add(call)
        try:
            db.flush()
        except IntegrityError:
            # Concurrent callback for the same call_sid won the race and
            # committed between our existence check and our insert.
            db.rollback()
            raced_call = db.execute(
                select(Call).where(Call.twilio_call_sid == call_sid)
            ).scalar_one_or_none()
            if raced_call is None:
                raise
            logger.info("call_status_race_detected sid=%s", call_sid)
            return raced_call

    is_missed = call_status in MISSED_STATUSES

    # Compliance audit trail: this text exists only because of this call.
    logger.info(
        "call_status_received sid=%s broker=%s client=%s status=%s missed=%s matched=%s",
        call_sid,
        broker.id,
        client.id,
        call_status,
        is_missed,
        matched_known_client,
    )

    # Persist the call regardless of what happens next: the audit trail must
    # not depend on the text being sendable, and the Message insert below
    # must be able to roll back on its own without losing this row.
    db.commit()

    if not is_missed:
        return call

    body = missed_call_body(broker.name, client.full_name)

    # Reserve the right to text this call before texting: the unique
    # constraint on Message.call_id makes the database the arbiter of which
    # concurrent delivery gets to send. Flushing before sender.send closes
    # the double-send window as tightly as possible.
    message = Message(
        broker_id=broker.id,
        client_id=client.id,
        call_id=call.id,
        direction="outbound",
        body=body,
    )
    db.add(message)
    try:
        db.flush()
    except IntegrityError:
        # Another delivery of this call_sid already reserved (or sent) the
        # text between our existing_message check and this flush.
        db.rollback()
        logger.info("call_status_message_race_detected sid=%s", call_sid)
        return call

    try:
        message_sid = sender.send(phone_number, body)
    except Exception:
        logger.exception("sms_send_failed sid=%s to=%s", call_sid, phone_number)
        db.rollback()
        return call

    message.twilio_message_sid = message_sid
    db.commit()
    logger.info("missed_call_text_sent sid=%s message_sid=%s", call_sid, message_sid)
    return call
