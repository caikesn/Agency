from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Broker, Client, Policy
from app.services.csv_import import import_policies_csv

CSV = """full_name,phone,email,policy_type,renewal_date,premium
Dana Reyes,(555) 123-4567,dana@example.com,auto,2026-09-01,1200.50
Sam Okafor,555-222-3333,,home,10/15/2026,
"""


def test_import_creates_clients_and_policies(db: Session, broker: Broker) -> None:
    result = import_policies_csv(db, broker, CSV)

    assert result.clients_created == 2
    assert result.policies_created == 2
    assert result.errors == []

    dana = db.execute(select(Client).where(Client.full_name == "Dana Reyes")).scalar_one()
    assert dana.phone_number == "+15551234567"
    assert dana.source == "csv_import"

    policy = db.execute(select(Policy).where(Policy.client_id == dana.id)).scalar_one()
    assert policy.policy_type == "auto"
    assert policy.renewal_date == date(2026, 9, 1)
    assert float(policy.premium_amount) == 1200.50


def test_us_slash_dates_are_parsed(db: Session, broker: Broker) -> None:
    import_policies_csv(db, broker, CSV)

    sam = db.execute(select(Client).where(Client.full_name == "Sam Okafor")).scalar_one()
    policy = db.execute(select(Policy).where(Policy.client_id == sam.id)).scalar_one()
    assert policy.renewal_date == date(2026, 10, 15)
    assert policy.premium_amount is None


def test_reimport_updates_instead_of_duplicating(db: Session, broker: Broker) -> None:
    import_policies_csv(db, broker, CSV)
    updated = CSV.replace("2026-09-01", "2027-01-15")

    result = import_policies_csv(db, broker, updated)

    assert result.clients_created == 0
    assert result.clients_matched == 2
    assert result.policies_created == 0
    assert result.policies_updated == 2
    assert len(db.execute(select(Policy)).scalars().all()) == 2

    dana = db.execute(select(Client).where(Client.full_name == "Dana Reyes")).scalar_one()
    policy = db.execute(select(Policy).where(Policy.client_id == dana.id)).scalar_one()
    assert policy.renewal_date == date(2027, 1, 15)


def test_existing_inbound_call_client_is_matched_and_named(db: Session, broker: Broker) -> None:
    db.add(Client(broker_id=broker.id, phone_number="+15551234567", source="inbound_call"))
    db.commit()

    result = import_policies_csv(db, broker, CSV)

    assert result.clients_created == 1
    assert result.clients_matched == 1
    matched = db.execute(
        select(Client).where(Client.phone_number == "+15551234567")
    ).scalar_one()
    assert matched.full_name == "Dana Reyes"
    assert matched.source == "inbound_call"


def test_bad_rows_are_reported_and_good_rows_still_import(db: Session, broker: Broker) -> None:
    csv_text = (
        "full_name,phone,policy_type,renewal_date\n"
        "Good Row,5551110000,auto,2026-09-01\n"
        "No Phone,,auto,2026-09-01\n"
        "Bad Date,5552220000,home,not-a-date\n"
    )

    result = import_policies_csv(db, broker, csv_text)

    assert result.policies_created == 1
    assert len(result.errors) == 2
    assert "row 3" in result.errors[0]
    assert "row 4" in result.errors[1]


def test_missing_required_column_is_a_single_error(db: Session, broker: Broker) -> None:
    result = import_policies_csv(db, broker, "name,phone\nDana,5551234567\n")

    assert result.policies_created == 0
    assert any("policy_type" in error for error in result.errors)


def test_blank_full_name_is_reported_and_row_is_skipped(db: Session, broker: Broker) -> None:
    csv_text = "full_name,phone,policy_type,renewal_date\n,5551234567,auto,2026-09-01\n"

    result = import_policies_csv(db, broker, csv_text)

    assert result.clients_created == 0
    assert result.policies_created == 0
    assert len(result.errors) == 1
    assert "row 2" in result.errors[0]
    assert "full_name" in result.errors[0]
    assert db.execute(select(Client)).scalar_one_or_none() is None


def test_same_phone_different_policy_type_creates_two_policies_one_client(
    db: Session, broker: Broker
) -> None:
    csv_text = (
        "full_name,phone,policy_type,renewal_date\n"
        "Dana Reyes,5551234567,auto,2026-09-01\n"
        "Dana Reyes,5551234567,home,2026-10-01\n"
    )

    result = import_policies_csv(db, broker, csv_text)

    assert result.clients_created == 1
    assert result.clients_matched == 1
    assert result.policies_created == 2
    assert result.policies_updated == 0
    assert len(db.execute(select(Client)).scalars().all()) == 1
    assert len(db.execute(select(Policy)).scalars().all()) == 2


def test_identical_rows_in_one_file_second_row_is_an_update(
    db: Session, broker: Broker
) -> None:
    csv_text = (
        "full_name,phone,policy_type,renewal_date\n"
        "Dana Reyes,5551234567,auto,2026-09-01\n"
        "Dana Reyes,5551234567,auto,2026-09-01\n"
    )

    result = import_policies_csv(db, broker, csv_text)

    assert result.clients_created == 1
    assert result.clients_matched == 1
    assert result.policies_created == 1
    assert result.policies_updated == 1
    assert len(db.execute(select(Client)).scalars().all()) == 1
    assert len(db.execute(select(Policy)).scalars().all()) == 1


def test_policy_type_matches_case_and_whitespace_insensitively(
    db: Session, broker: Broker
) -> None:
    csv_text = (
        "full_name,phone,policy_type,renewal_date\n"
        "Dana Reyes,5551234567,auto,2026-09-01\n"
        "Dana Reyes,5551234567,  Auto ,2026-10-15\n"
    )

    result = import_policies_csv(db, broker, csv_text)

    assert result.policies_created == 1
    assert result.policies_updated == 1
    policies = db.execute(select(Policy)).scalars().all()
    assert len(policies) == 1
    assert policies[0].renewal_date == date(2026, 10, 15)


def test_unreadable_premium_is_reported_and_the_policy_still_imports(
    db: Session, broker: Broker
) -> None:
    csv_text = (
        "full_name,phone,policy_type,renewal_date,premium\n"
        "Dana Reyes,5551234567,auto,2026-09-01,call for quote\n"
    )

    result = import_policies_csv(db, broker, csv_text)

    assert result.policies_created == 1
    assert result.errors == ["row 2: unreadable premium 'call for quote', left blank"]
    assert db.execute(select(Policy)).scalar_one().premium_amount is None


def test_blank_premium_is_not_reported_as_an_error(db: Session, broker: Broker) -> None:
    csv_text = (
        "full_name,phone,policy_type,renewal_date,premium\n"
        "Dana Reyes,5551234567,auto,2026-09-01,\n"
    )

    assert import_policies_csv(db, broker, csv_text).errors == []


def test_phone_with_an_extension_is_rejected_not_silently_mangled(
    db: Session, broker: Broker
) -> None:
    csv_text = (
        "full_name,phone,policy_type,renewal_date\n"
        "Dana Reyes,555-123-4567 ext 89,auto,2026-09-01\n"
    )

    result = import_policies_csv(db, broker, csv_text)

    assert result.clients_created == 0
    assert result.errors == ["row 2: unusable phone number"]
