import csv
import io
import logging
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Broker, Client, Policy
from app.phone import normalize_phone

logger = logging.getLogger(__name__)

HEADER_ALIASES: dict[str, str] = {
    "full name": "full_name",
    "name": "full_name",
    "client name": "full_name",
    "insured": "full_name",
    "phone number": "phone_number",
    "phone": "phone_number",
    "mobile": "phone_number",
    "cell": "phone_number",
    "email": "email",
    "email address": "email",
    "policy type": "policy_type",
    "policy": "policy_type",
    "line of business": "policy_type",
    "lob": "policy_type",
    "renewal date": "renewal_date",
    "renewal": "renewal_date",
    "expiration date": "renewal_date",
    "expiry": "renewal_date",
    "premium amount": "premium_amount",
    "premium": "premium_amount",
}

REQUIRED_FIELDS = ("full_name", "phone_number", "policy_type", "renewal_date")
DATE_FORMATS = ("%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y", "%m/%d/%y")


@dataclass
class ImportResult:
    clients_created: int = 0
    clients_matched: int = 0
    policies_created: int = 0
    policies_updated: int = 0
    errors: list[str] = field(default_factory=list)


def _canonical(header: str) -> str:
    key = header.strip().lower().replace("_", " ")
    return HEADER_ALIASES.get(key, key.replace(" ", "_"))


def _parse_date(raw: str) -> date | None:
    value = raw.strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    return None


def _parse_premium(raw: str) -> Decimal | None:
    value = raw.strip().replace("$", "").replace(",", "")
    if not value:
        return None
    try:
        return Decimal(value)
    except InvalidOperation:
        return None


def import_policies_csv(db: Session, broker: Broker, csv_text: str) -> ImportResult:
    """Upsert clients and policies from a broker's CSV export.

    Clients key on (broker, normalized phone); policies key on (client,
    policy_type), so re-importing a corrected export updates rows in place.
    Bad rows are collected in `errors` and skipped; good rows still import.
    """
    result = ImportResult()
    reader = csv.DictReader(io.StringIO(csv_text))

    if reader.fieldnames is None:
        result.errors.append("CSV is empty - no header row found.")
        return result

    columns = {_canonical(name): name for name in reader.fieldnames}
    missing = [f for f in REQUIRED_FIELDS if f not in columns]
    if missing:
        result.errors.append(f"Missing required column(s): {', '.join(missing)}")
        return result

    def cell(row: dict[str, str], field_name: str) -> str:
        source = columns.get(field_name)
        return (row.get(source) or "").strip() if source else ""

    # Row 1 is the header, so data rows start at 2.
    for row_number, row in enumerate(reader, start=2):
        full_name = cell(row, "full_name")
        phone_number = normalize_phone(cell(row, "phone_number"))
        policy_type = cell(row, "policy_type").lower()
        renewal_date = _parse_date(cell(row, "renewal_date"))

        if not full_name:
            result.errors.append(f"row {row_number}: missing full_name")
            continue
        if phone_number is None:
            result.errors.append(f"row {row_number}: unusable phone number")
            continue
        if not policy_type:
            result.errors.append(f"row {row_number}: missing policy_type")
            continue
        if renewal_date is None:
            result.errors.append(
                f"row {row_number}: unparseable renewal_date {cell(row, 'renewal_date')!r}"
            )
            continue

        client = db.execute(
            select(Client).where(
                Client.broker_id == broker.id, Client.phone_number == phone_number
            )
        ).scalar_one_or_none()

        if client is None:
            client = Client(
                broker_id=broker.id,
                full_name=full_name or None,
                phone_number=phone_number,
                email=cell(row, "email") or None,
                source="csv_import",
            )
            db.add(client)
            db.flush()
            result.clients_created += 1
        else:
            result.clients_matched += 1
            # The CSV is the system of record for names/emails; keep the
            # original `source` so inbound-call provenance isn't lost.
            client.full_name = full_name or client.full_name
            client.email = cell(row, "email") or client.email

        policy = db.execute(
            select(Policy).where(
                Policy.client_id == client.id, Policy.policy_type == policy_type
            )
        ).scalar_one_or_none()

        raw_premium = cell(row, "premium_amount")
        premium = _parse_premium(raw_premium)
        if raw_premium and premium is None:
            # Not fatal - the policy still imports, but say so rather than
            # letting the broker assume a blank premium came from the CSV.
            result.errors.append(
                f"row {row_number}: unreadable premium {raw_premium!r}, left blank"
            )

        if policy is None:
            db.add(
                Policy(
                    client_id=client.id,
                    broker_id=broker.id,
                    policy_type=policy_type,
                    renewal_date=renewal_date,
                    premium_amount=premium,
                )
            )
            result.policies_created += 1
        else:
            policy.renewal_date = renewal_date
            policy.premium_amount = premium
            policy.imported_at = datetime.now(UTC)
            result.policies_updated += 1

    db.commit()
    logger.info("csv_import broker=%s result=%s", broker.id, result)
    return result
