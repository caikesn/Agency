import logging
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Policy, RenewalFlag

logger = logging.getLogger(__name__)


@dataclass
class ScanResult:
    window_days: int
    flags_created: int = 0
    policy_ids: list[str] = field(default_factory=list)


def scan_renewals(
    db: Session,
    *,
    window_days: int,
    today: date | None = None,
    broker_id: str | None = None,
) -> ScanResult:
    """Flag policies renewing within `window_days` that aren't flagged yet.

    Deliberately stricter than the design doc's SQL: we exclude policies with
    *any* existing flag, not just notified ones, so re-running the daily job
    before the broker has acted doesn't pile up duplicate rows.
    """
    today = today or datetime.now(UTC).date()
    cutoff = today + timedelta(days=window_days)
    result = ScanResult(window_days=window_days)

    already_flagged = select(RenewalFlag.policy_id)
    stmt = select(Policy).where(
        Policy.renewal_date >= today,
        Policy.renewal_date <= cutoff,
        Policy.id.not_in(already_flagged),
    )
    if broker_id is not None:
        stmt = stmt.where(Policy.broker_id == broker_id)

    for policy in db.execute(stmt).scalars().all():
        db.add(RenewalFlag(policy_id=policy.id, window_days=window_days, notified=False))
        result.flags_created += 1
        result.policy_ids.append(policy.id)

    db.commit()
    logger.info(
        "renewal_scan today=%s window=%s broker=%s created=%s",
        today,
        window_days,
        broker_id,
        result.flags_created,
    )
    return result
