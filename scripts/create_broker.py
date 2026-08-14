"""Create a broker and print its id.

    python -m scripts.create_broker "Acme Insurance" +15550001111 [timezone]

Creates any missing tables first, so this also doubles as local setup against
SQLite. Against Supabase, prefer applying sql/schema.sql - it carries indexes
and constraints this shortcut does not.
"""

import sys

from sqlalchemy import select

from app.db import Base, SessionLocal, get_engine
from app.models import Broker
from app.phone import normalize_phone


def main(argv: list[str]) -> int:
    if not 3 <= len(argv) <= 4:
        print(__doc__)
        return 2

    name, raw_phone = argv[1], argv[2]
    timezone = argv[3] if len(argv) == 4 else "America/New_York"

    phone_number = normalize_phone(raw_phone)
    if phone_number is None:
        print(f"Unusable phone number: {raw_phone!r} (expected e.g. +15550001111)")
        return 1

    Base.metadata.create_all(get_engine())

    with SessionLocal() as db:
        existing = db.execute(
            select(Broker).where(Broker.phone_number == phone_number)
        ).scalar_one_or_none()
        if existing is not None:
            print(f"Broker already exists for {phone_number}:\n{existing.id}")
            return 0

        broker = Broker(name=name, phone_number=phone_number, timezone=timezone)
        db.add(broker)
        db.commit()
        print(f"Created broker {name} ({phone_number}):\n{broker.id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
