import hmac
import logging

from fastapi import Depends, Header, HTTPException
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from app.config import Settings, get_settings

logger = logging.getLogger(__name__)

basic_auth = HTTPBasic(auto_error=False)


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


def require_dashboard_login(
    credentials: HTTPBasicCredentials | None = Depends(basic_auth),
    settings: Settings = Depends(get_settings),
) -> None:
    """Guard the broker dashboard, which lists client names and phone numbers.

    Same fail-closed contract as `require_api_key`: without a configured
    `DASHBOARD_PASSWORD` the page refuses to render rather than publishing
    the broker's book to anyone who finds the URL. Any username is accepted;
    the password is the shared secret.
    """
    if not settings.dashboard_password.strip():
        logger.error(
            "Dashboard blocked: DASHBOARD_PASSWORD is not set. "
            "Set the DASHBOARD_PASSWORD environment variable to enable the dashboard."
        )
        raise HTTPException(status_code=503, detail="Dashboard is not configured")
    supplied = credentials.password if credentials else ""
    if not hmac.compare_digest(supplied, settings.dashboard_password):
        raise HTTPException(
            status_code=401,
            detail="Invalid credentials",
            headers={"WWW-Authenticate": "Basic"},
        )
