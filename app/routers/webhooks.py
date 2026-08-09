import logging

from fastapi import APIRouter, Depends, Request, Response
from fastapi.exceptions import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_db
from app.models import Broker
from app.phone import normalize_phone
from app.services.missed_call import handle_call_status
from app.twilio_client import SmsSender, get_sms_sender, is_valid_twilio_signature

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/webhooks", tags=["webhooks"])


def _validation_url(request: Request, settings: Settings) -> str:
    """The URL Twilio signed. Behind a proxy the public base URL must be used."""
    query = f"?{request.url.query}" if request.url.query else ""
    if settings.public_base_url:
        return f"{settings.public_base_url.rstrip('/')}{request.url.path}{query}"
    logger.warning(
        "public_base_url_unset falling back to request.url; set PUBLIC_BASE_URL or "
        "signature validation may fail behind a proxy"
    )
    return str(request.url)


@router.post("/call-status", status_code=204)
async def call_status(
    request: Request,
    db: Session = Depends(get_db),
    sender: SmsSender = Depends(get_sms_sender),
    settings: Settings = Depends(get_settings),
) -> Response:
    if not settings.twilio_auth_token or not settings.twilio_auth_token.strip():
        logger.error(
            "twilio_auth_token_unset TWILIO_AUTH_TOKEN environment variable is not set; "
            "refusing all Twilio webhook requests"
        )
        raise HTTPException(status_code=403, detail="Twilio auth token is not configured")

    form = {key: str(value) for key, value in (await request.form()).items()}
    signature = request.headers.get("X-Twilio-Signature")

    if not is_valid_twilio_signature(
        settings.twilio_auth_token, signature, _validation_url(request, settings), form
    ):
        logger.warning("twilio_signature_invalid sid=%s", form.get("CallSid"))
        raise HTTPException(status_code=403, detail="Invalid Twilio signature")

    call_sid = form.get("CallSid", "")
    from_number = form.get("From", "")
    call_status_value = form.get("CallStatus", "")
    to_number = normalize_phone(form.get("To"))

    broker = db.execute(
        select(Broker).where(Broker.phone_number == to_number)
    ).scalar_one_or_none()
    if broker is None:
        logger.warning("broker_not_found to=%r sid=%s", form.get("To"), call_sid)
        raise HTTPException(status_code=404, detail="No broker for that number")

    handle_call_status(
        db,
        sender,
        broker=broker,
        call_sid=call_sid,
        from_number=from_number,
        call_status=call_status_value,
    )
    return Response(status_code=204)
