from dataclasses import asdict

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.auth import require_api_key
from app.config import Settings, get_settings
from app.db import get_db
from app.services.renewal_scan import scan_renewals

router = APIRouter(prefix="/jobs", tags=["jobs"], dependencies=[Depends(require_api_key)])


@router.post("/renewal-scan")
def renewal_scan(
    # Bounded so a typo in the cron command can't flag the entire book at once.
    window_days: int | None = Query(default=None, ge=1, le=365),
    broker_id: str | None = None,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    return asdict(
        scan_renewals(
            db,
            window_days=window_days or settings.renewal_window_days,
            broker_id=broker_id,
        )
    )
