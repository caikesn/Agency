import hmac
import logging

from fastapi import Depends, Header, HTTPException

from app.config import Settings, get_settings

logger = logging.getLogger(__name__)


def require_api_key(
    x_api_key: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> None:
    """Guard internal, database-mutating endpoints.

    Fails closed: if `IMPORT_API_KEY` is not configured (empty or
    whitespace-only), the endpoint refuses to serve at all rather than
    running unauthenticated. When a key is configured, the `X-API-Key`
    header must match it via a timing-safe comparison.
    """
    if not settings.import_api_key.strip():
        logger.error(
            "Import endpoint blocked: IMPORT_API_KEY is not set. "
            "Set the IMPORT_API_KEY environment variable to enable this endpoint."
        )
        raise HTTPException(status_code=503, detail="Import endpoints are not configured")
    if not hmac.compare_digest(x_api_key or "", settings.import_api_key):
        raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key")
