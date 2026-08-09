from fastapi import Depends, Header, HTTPException

from app.config import Settings, get_settings


def require_api_key(
    x_api_key: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> None:
    """Guard internal endpoints. A blank IMPORT_API_KEY disables the check."""
    if not settings.import_api_key:
        return
    if x_api_key != settings.import_api_key:
        raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key")
