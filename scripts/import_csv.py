"""CLI CSV import: python -m scripts.import_csv <broker_id> <path/to/file.csv>"""

import sys
from pathlib import Path

from app.db import SessionLocal
from app.models import Broker
from app.services.csv_import import import_policies_csv


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__)
        return 2

    broker_id, csv_path = argv[1], Path(argv[2])
    with SessionLocal() as db:
        broker = db.get(Broker, broker_id)
        if broker is None:
            print(f"No broker with id {broker_id}")
            return 1

        result = import_policies_csv(db, broker, csv_path.read_text(encoding="utf-8-sig"))

    print(
        f"clients: +{result.clients_created} created, {result.clients_matched} matched\n"
        f"policies: +{result.policies_created} created, {result.policies_updated} updated"
    )
    for error in result.errors:
        print(f"  ERROR {error}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
