# Broker Follow-Up & Renewal Tracker (MVP) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a FastAPI service that (a) sends an automatic follow-up SMS when an inbound call to a broker goes unanswered, and (b) flags policy renewals falling inside a configurable window so the broker can act on them.

**Architecture:** A single FastAPI app with three entry points — a Twilio status-callback webhook, a CSV import endpoint, and a renewal-scan job endpoint (manually triggerable, later cron-driven) — plus a read-only HTML dashboard. Business logic lives in `app/services/` as plain functions taking a SQLAlchemy `Session`, so every flow is testable without HTTP or network. Persistence is SQLAlchemy 2.0 against Supabase Postgres in production and in-memory SQLite in tests.

**Tech Stack:** Python 3.11+, FastAPI, Uvicorn, SQLAlchemy 2.0, psycopg (binary), pydantic-settings, Twilio Python SDK, Jinja2, pytest, httpx.

## Global Constraints

- Python 3.11 or newer. All code type-annotated; SQLAlchemy 2.0 declarative style (`Mapped` / `mapped_column`).
- Primary keys are `str` UUID4 (`str(uuid.uuid4())`), stored as `String(36)`. Do **not** use Postgres-only `UUID` or `SERIAL` types — tests run on SQLite.
- No raw Postgres-only SQL in application code (no `CURRENT_DATE`, no `date - date` arithmetic). Express date windows in Python with `datetime.date` + `timedelta` so the same code runs on SQLite and Postgres.
- Every outbound SMS body MUST contain the broker's business name and the literal string `Reply STOP to opt out.` No promotional content in missed-call texts.
- The Twilio webhook MUST verify `X-Twilio-Signature` before doing any work, and MUST be idempotent on `CallSid`.
- This system never contacts a phone number that did not just call the broker, and never sends client-facing SMS for renewals. Renewal output is broker-facing only.
- Secrets come only from environment variables. Never commit `.env`. `.env.example` holds keys with empty values.
- Timestamps stored as `DateTime(timezone=True)`, always UTC. Renewal dates are plain `Date`.
- Commit after every task. Conventional-commit prefixes (`feat:`, `test:`, `chore:`).

## Deviations from `system-design.md` (deliberate — confirm if unwanted)

1. **`DATABASE_URL` is added** to the env vars. The design lists `SUPABASE_URL` / `SUPABASE_SERVICE_KEY`, which are for Supabase's REST client. We connect over plain Postgres via SQLAlchemy, which needs the connection string (Supabase Dashboard → Project Settings → Database → Connection string → URI). `SUPABASE_URL`/`SUPABASE_SERVICE_KEY` are kept in `.env.example` but unused by the app for now.
2. **Renewal dedup is stricter than the spec's SQL.** The design's `id NOT IN (SELECT policy_id FROM renewal_flags WHERE notified = true)` would re-create a duplicate flag row every single day until the broker was notified. We dedupe against *any* existing flag for that policy instead — one flag per policy per approaching renewal.
3. **Renewal notification lands on the dashboard only** for v1 (no email digest). The design's open question #2 leaves this to the pilot broker; the dashboard is the smaller, reversible choice and is already required by build-order item 6.
4. **CSV columns** are fixed to the design's stated minimum (`full_name,phone_number,policy_type,renewal_date`, optional `email`,`premium_amount`) with a header-alias map that's trivial to extend once a real AMS export is in hand.

## File Structure

| File | Responsibility |
|---|---|
| `requirements.txt` | Pinned dependencies |
| `.env.example` | Env var keys, no values |
| `.gitignore` | Ignore `.env`, `__pycache__`, `.venv` |
| `README.md` | Setup, run, test, deploy, cron |
| `sql/schema.sql` | Postgres DDL for Supabase (mirrors `app/models.py`) |
| `app/config.py` | `Settings` loaded from env |
| `app/db.py` | Engine, `SessionLocal`, `get_db` FastAPI dependency |
| `app/models.py` | All six ORM tables |
| `app/phone.py` | E.164 normalization (pure, no deps) |
| `app/messaging.py` | Missed-call SMS body templates (pure) |
| `app/twilio_client.py` | Signature validation + SMS send; the only network I/O |
| `app/services/missed_call.py` | Missed-call → match/create client → send → log |
| `app/services/csv_import.py` | Parse CSV rows → upsert clients + policies |
| `app/services/renewal_scan.py` | Window query → create `renewal_flags` |
| `app/routers/webhooks.py` | `POST /webhooks/call-status` |
| `app/routers/imports.py` | `POST /import/policies` |
| `app/routers/renewals.py` | `POST /jobs/renewal-scan` |
| `app/routers/dashboard.py` | `GET /` HTML table |
| `app/templates/dashboard.html` | Jinja2 dashboard |
| `app/main.py` | App factory, router wiring, `/health` |
| `scripts/import_csv.py` | CLI CSV import (same service as the endpoint) |
| `tests/conftest.py` | SQLite session fixture, TestClient fixture, fake Twilio |
| `tests/test_*.py` | One test module per unit above |

---

### Task 1: Project scaffold, config, database session, and ORM models

**Files:**
- Create: `requirements.txt`, `.env.example`, `.gitignore`, `app/__init__.py`, `app/config.py`, `app/db.py`, `app/models.py`, `sql/schema.sql`, `tests/__init__.py`, `tests/conftest.py`
- Test: `tests/test_models.py`

**Interfaces:**
- Consumes: nothing (first task).
- Produces:
  - `app.config.Settings` with fields `twilio_account_sid: str`, `twilio_auth_token: str`, `twilio_phone_number: str`, `database_url: str`, `supabase_url: str = ""`, `supabase_service_key: str = ""`, `renewal_window_days: int = 30`, `public_base_url: str = ""`, `import_api_key: str = ""`; and `get_settings() -> Settings` (cached).
  - `app.db.Base`, `app.db.get_engine()`, `app.db.SessionLocal`, `app.db.get_db()` (FastAPI dependency yielding `Session`).
  - `app.models.Broker`, `Client`, `Call`, `Message`, `Policy`, `RenewalFlag` — column names exactly as in `system-design.md`.
  - `tests/conftest.py` fixture `db` → a `Session` on a fresh in-memory SQLite DB with all tables created; fixture `broker` → a persisted `Broker`.

- [ ] **Step 1: Initialize the repo and virtualenv**

```bash
cd "c:/Users/con_a/OneDrive/Agency"
git init
python -m venv .venv
.venv/Scripts/python -m pip install --upgrade pip
```

- [ ] **Step 2: Write `requirements.txt`**

```
fastapi==0.115.6
uvicorn[standard]==0.34.0
sqlalchemy==2.0.36
psycopg[binary]==3.2.3
pydantic-settings==2.7.0
python-multipart==0.0.20
jinja2==3.1.5
twilio==9.4.1
pytest==8.3.4
httpx==0.28.1
```

Then install:

```bash
.venv/Scripts/python -m pip install -r requirements.txt
```

- [ ] **Step 3: Write `.gitignore` and `.env.example`**

`.gitignore`:

```
.venv/
__pycache__/
*.pyc
.env
.pytest_cache/
*.db
```

`.env.example`:

```
# Twilio
TWILIO_ACCOUNT_SID=
TWILIO_AUTH_TOKEN=
TWILIO_PHONE_NUMBER=

# Postgres connection string from Supabase:
# Project Settings -> Database -> Connection string -> URI
DATABASE_URL=

# Supabase REST creds (not used by the app yet, kept for future use)
SUPABASE_URL=
SUPABASE_SERVICE_KEY=

# Renewal scan
RENEWAL_WINDOW_DAYS=30

# Public https URL of this service, used for Twilio signature validation
PUBLIC_BASE_URL=

# Shared secret required by POST /import/policies and POST /jobs/renewal-scan
IMPORT_API_KEY=
```

- [ ] **Step 4: Write `app/config.py`**

```python
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application configuration, loaded from environment variables."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_phone_number: str = ""

    database_url: str = "sqlite+pysqlite:///./local.db"
    supabase_url: str = ""
    supabase_service_key: str = ""

    renewal_window_days: int = 30
    public_base_url: str = ""
    import_api_key: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
```

- [ ] **Step 5: Write `app/db.py`**

```python
from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


@lru_cache
def get_engine() -> Engine:
    return create_engine(get_settings().database_url, pool_pre_ping=True)


def SessionLocal() -> Session:
    return Session(bind=get_engine())


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one session per request."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
```

- [ ] **Step 6: Write `app/models.py`**

```python
import uuid
from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def _uuid() -> str:
    return str(uuid.uuid4())


class Broker(Base):
    __tablename__ = "brokers"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    phone_number: Mapped[str] = mapped_column(String(20), nullable=False, unique=True)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="America/New_York")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Client(Base):
    __tablename__ = "clients"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    broker_id: Mapped[str] = mapped_column(String(36), ForeignKey("brokers.id"), nullable=False, index=True)
    full_name: Mapped[str | None] = mapped_column(String(200))
    phone_number: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    email: Mapped[str | None] = mapped_column(String(200))
    source: Mapped[str] = mapped_column(String(40), nullable=False, default="csv_import")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    broker: Mapped[Broker] = relationship()


class Call(Base):
    __tablename__ = "calls"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    broker_id: Mapped[str] = mapped_column(String(36), ForeignKey("brokers.id"), nullable=False, index=True)
    client_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("clients.id"))
    twilio_call_sid: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    from_number: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    broker_id: Mapped[str] = mapped_column(String(36), ForeignKey("brokers.id"), nullable=False, index=True)
    client_id: Mapped[str] = mapped_column(String(36), ForeignKey("clients.id"), nullable=False)
    call_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("calls.id"))
    direction: Mapped[str] = mapped_column(String(10), nullable=False, default="outbound")
    body: Mapped[str] = mapped_column(String(1600), nullable=False)
    twilio_message_sid: Mapped[str | None] = mapped_column(String(64))
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Policy(Base):
    __tablename__ = "policies"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    client_id: Mapped[str] = mapped_column(String(36), ForeignKey("clients.id"), nullable=False, index=True)
    broker_id: Mapped[str] = mapped_column(String(36), ForeignKey("brokers.id"), nullable=False, index=True)
    policy_type: Mapped[str] = mapped_column(String(60), nullable=False)
    renewal_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    premium_amount: Mapped[float | None] = mapped_column(Numeric(12, 2))
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    client: Mapped[Client] = relationship()


class RenewalFlag(Base):
    __tablename__ = "renewal_flags"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    policy_id: Mapped[str] = mapped_column(String(36), ForeignKey("policies.id"), nullable=False, index=True)
    flagged_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    window_days: Mapped[int] = mapped_column(Integer, nullable=False)
    notified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    policy: Mapped[Policy] = relationship()
```

- [ ] **Step 7: Write `tests/conftest.py`**

```python
from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db import Base
from app.models import Broker


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(bind=engine) as session:
        yield session


@pytest.fixture
def broker(db: Session) -> Broker:
    broker = Broker(name="Acme Insurance", phone_number="+15550001111", timezone="America/New_York")
    db.add(broker)
    db.commit()
    db.refresh(broker)
    return broker
```

- [ ] **Step 8: Write the failing test `tests/test_models.py`**

```python
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Broker, Client, Policy, RenewalFlag


def test_broker_gets_uuid_and_created_at(broker: Broker) -> None:
    assert len(broker.id) == 36
    assert broker.created_at is not None


def test_client_policy_flag_round_trip(db: Session, broker: Broker) -> None:
    client = Client(
        broker_id=broker.id,
        full_name="Dana Reyes",
        phone_number="+15551234567",
        source="csv_import",
    )
    db.add(client)
    db.flush()

    policy = Policy(
        client_id=client.id,
        broker_id=broker.id,
        policy_type="auto",
        renewal_date=date(2026, 9, 1),
    )
    db.add(policy)
    db.flush()

    db.add(RenewalFlag(policy_id=policy.id, window_days=30))
    db.commit()

    stored = db.execute(select(RenewalFlag)).scalar_one()
    assert stored.notified is False
    assert stored.policy.client.full_name == "Dana Reyes"
```

- [ ] **Step 9: Run the tests to verify they fail**

Run: `.venv/Scripts/python -m pytest tests/test_models.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app'` if `app/__init__.py` is missing, or collection errors. Create empty `app/__init__.py`, `app/services/__init__.py`, `app/routers/__init__.py`, `tests/__init__.py` and re-run.

- [ ] **Step 10: Run the tests to verify they pass**

Run: `.venv/Scripts/python -m pytest tests/test_models.py -v`
Expected: PASS (2 passed)

- [ ] **Step 11: Write `sql/schema.sql`**

This is the DDL to paste into the Supabase SQL editor. It must mirror `app/models.py`.

```sql
create table if not exists brokers (
  id            text primary key,
  name          text not null,
  phone_number  text not null unique,
  timezone      text not null default 'America/New_York',
  created_at    timestamptz not null default now()
);

create table if not exists clients (
  id            text primary key,
  broker_id     text not null references brokers(id),
  full_name     text,
  phone_number  text not null,
  email         text,
  source        text not null default 'csv_import',
  created_at    timestamptz not null default now()
);
create index if not exists clients_broker_phone_idx on clients (broker_id, phone_number);

create table if not exists calls (
  id              text primary key,
  broker_id       text not null references brokers(id),
  client_id       text references clients(id),
  twilio_call_sid text not null unique,
  from_number     text not null,
  status          text not null,
  started_at      timestamptz,
  ended_at        timestamptz
);

create table if not exists messages (
  id                 text primary key,
  broker_id          text not null references brokers(id),
  client_id          text not null references clients(id),
  call_id            text references calls(id),
  direction          text not null default 'outbound',
  body               text not null,
  twilio_message_sid text,
  sent_at            timestamptz not null default now()
);

create table if not exists policies (
  id             text primary key,
  client_id      text not null references clients(id),
  broker_id      text not null references brokers(id),
  policy_type    text not null,
  renewal_date   date not null,
  premium_amount numeric(12,2),
  imported_at    timestamptz not null default now()
);
create index if not exists policies_renewal_idx on policies (renewal_date);

create table if not exists renewal_flags (
  id          text primary key,
  policy_id   text not null references policies(id),
  flagged_at  timestamptz not null default now(),
  window_days integer not null,
  notified    boolean not null default false
);
create index if not exists renewal_flags_policy_idx on renewal_flags (policy_id);
```

- [ ] **Step 12: Apply the schema to Supabase and confirm**

Open the Supabase project → SQL Editor → paste `sql/schema.sql` → Run. Then Table Editor should list all six tables. Copy the connection URI into your local `.env` as `DATABASE_URL` (replace `[YOUR-PASSWORD]` with the database password, and change the scheme to `postgresql+psycopg://`).

- [ ] **Step 13: Commit**

```bash
git add .gitignore .env.example requirements.txt app tests sql
git commit -m "feat: project scaffold, config, db session, and ORM models"
```

---

### Task 2: Phone normalization and SMS message templates

**Files:**
- Create: `app/phone.py`, `app/messaging.py`
- Test: `tests/test_phone.py`, `tests/test_messaging.py`

**Interfaces:**
- Consumes: nothing from earlier tasks.
- Produces:
  - `app.phone.normalize_phone(raw: str | None, default_country_code: str = "1") -> str | None` — returns E.164 (`+15551234567`) or `None` when there aren't enough digits.
  - `app.messaging.missed_call_body(broker_name: str, client_full_name: str | None) -> str` — personalized when a name is known, generic otherwise; always ends with the opt-out sentence.
  - `app.messaging.first_name(full_name: str | None) -> str | None`.

- [ ] **Step 1: Write the failing test `tests/test_phone.py`**

```python
import pytest

from app.phone import normalize_phone


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("5551234567", "+15551234567"),
        ("(555) 123-4567", "+15551234567"),
        ("+1 555 123 4567", "+15551234567"),
        ("15551234567", "+15551234567"),
        ("+445551234567", "+445551234567"),
    ],
)
def test_normalize_phone_to_e164(raw: str, expected: str) -> None:
    assert normalize_phone(raw) == expected


@pytest.mark.parametrize("raw", [None, "", "   ", "12345"])
def test_normalize_phone_rejects_unusable_input(raw: str | None) -> None:
    assert normalize_phone(raw) is None
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `.venv/Scripts/python -m pytest tests/test_phone.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.phone'`

- [ ] **Step 3: Write `app/phone.py`**

```python
import re

_NON_DIGITS = re.compile(r"[^\d]")
_MIN_NATIONAL_DIGITS = 10


def normalize_phone(raw: str | None, default_country_code: str = "1") -> str | None:
    """Normalize a phone number to E.164, or return None if it is unusable.

    Numbers already carrying a '+' are trusted as international. Bare numbers
    are assumed to be in `default_country_code` (North America by default).
    """
    if not raw or not raw.strip():
        return None

    had_plus = raw.strip().startswith("+")
    digits = _NON_DIGITS.sub("", raw)
    if not digits:
        return None

    if had_plus:
        return f"+{digits}"
    if len(digits) == _MIN_NATIONAL_DIGITS:
        return f"+{default_country_code}{digits}"
    if len(digits) == _MIN_NATIONAL_DIGITS + len(default_country_code) and digits.startswith(
        default_country_code
    ):
        return f"+{digits}"
    return None
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `.venv/Scripts/python -m pytest tests/test_phone.py -v`
Expected: PASS (9 passed)

- [ ] **Step 5: Write the failing test `tests/test_messaging.py`**

```python
from app.messaging import OPT_OUT_SENTENCE, first_name, missed_call_body


def test_first_name_takes_leading_token() -> None:
    assert first_name("Dana Reyes") == "Dana"
    assert first_name("  Dana  ") == "Dana"
    assert first_name(None) is None
    assert first_name("") is None


def test_body_is_personalized_when_name_known() -> None:
    body = missed_call_body("Acme Insurance", "Dana Reyes")
    assert body.startswith("Hi Dana,")
    assert "Acme Insurance" in body
    assert body.endswith(OPT_OUT_SENTENCE)


def test_body_is_generic_when_name_unknown() -> None:
    body = missed_call_body("Acme Insurance", None)
    assert "Hi " not in body
    assert "Acme Insurance" in body
    assert body.endswith(OPT_OUT_SENTENCE)


def test_body_fits_in_a_reasonable_sms_length() -> None:
    assert len(missed_call_body("Acme Insurance", "Dana Reyes")) <= 320
```

- [ ] **Step 6: Run the test to verify it fails**

Run: `.venv/Scripts/python -m pytest tests/test_messaging.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.messaging'`

- [ ] **Step 7: Write `app/messaging.py`**

```python
OPT_OUT_SENTENCE = "Reply STOP to opt out."


def first_name(full_name: str | None) -> str | None:
    """Return the leading token of a name, or None when there isn't one."""
    if not full_name or not full_name.strip():
        return None
    return full_name.strip().split()[0]


def missed_call_body(broker_name: str, client_full_name: str | None) -> str:
    """Build the missed-call follow-up SMS.

    Compliance: names the business, references the call the recipient just
    made, and carries an opt-out instruction. No promotional content.
    """
    name = first_name(client_full_name)
    greeting = f"Hi {name}, sorry" if name else "Sorry"
    return (
        f"{greeting} we missed your call - this is {broker_name}. "
        f"Reply to this text and we'll get right back to you. {OPT_OUT_SENTENCE}"
    )
```

- [ ] **Step 8: Run the test to verify it passes**

Run: `.venv/Scripts/python -m pytest tests/test_messaging.py -v`
Expected: PASS (4 passed)

- [ ] **Step 9: Commit**

```bash
git add app/phone.py app/messaging.py tests/test_phone.py tests/test_messaging.py
git commit -m "feat: phone normalization and compliant missed-call SMS template"
```

---

### Task 3: Twilio client wrapper (signature validation + SMS send)

**Files:**
- Create: `app/twilio_client.py`
- Test: `tests/test_twilio_client.py`

**Interfaces:**
- Consumes: `app.config.get_settings`.
- Produces:
  - `app.twilio_client.SmsSender` — a `Protocol` with `send(to: str, body: str) -> str | None` returning the Twilio message SID.
  - `app.twilio_client.TwilioSmsSender` — real implementation, constructed with `(account_sid, auth_token, from_number)`.
  - `app.twilio_client.get_sms_sender() -> SmsSender` — FastAPI dependency returning a `TwilioSmsSender` built from settings.
  - `app.twilio_client.is_valid_twilio_signature(auth_token: str, signature: str | None, url: str, form: dict[str, str]) -> bool`.

- [ ] **Step 1: Write the failing test `tests/test_twilio_client.py`**

```python
from twilio.request_validator import RequestValidator

from app.twilio_client import is_valid_twilio_signature

AUTH_TOKEN = "test_auth_token"
URL = "https://example.com/webhooks/call-status"
FORM = {"CallSid": "CA123", "From": "+15551234567", "CallStatus": "no-answer"}


def test_accepts_a_correctly_signed_request() -> None:
    signature = RequestValidator(AUTH_TOKEN).compute_signature(URL, FORM)
    assert is_valid_twilio_signature(AUTH_TOKEN, signature, URL, FORM) is True


def test_rejects_a_tampered_body() -> None:
    signature = RequestValidator(AUTH_TOKEN).compute_signature(URL, FORM)
    tampered = {**FORM, "From": "+15559999999"}
    assert is_valid_twilio_signature(AUTH_TOKEN, signature, URL, tampered) is False


def test_rejects_a_missing_signature() -> None:
    assert is_valid_twilio_signature(AUTH_TOKEN, None, URL, FORM) is False
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `.venv/Scripts/python -m pytest tests/test_twilio_client.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.twilio_client'`

- [ ] **Step 3: Write `app/twilio_client.py`**

```python
import logging
from typing import Protocol

from twilio.request_validator import RequestValidator
from twilio.rest import Client as TwilioRestClient

from app.config import get_settings

logger = logging.getLogger(__name__)


def is_valid_twilio_signature(
    auth_token: str, signature: str | None, url: str, form: dict[str, str]
) -> bool:
    """Validate the X-Twilio-Signature header against the request URL and body."""
    if not signature:
        return False
    return RequestValidator(auth_token).validate(url, form, signature)


class SmsSender(Protocol):
    def send(self, to: str, body: str) -> str | None:
        """Send an SMS and return the provider message SID, or None on failure."""
        ...


class TwilioSmsSender:
    def __init__(self, account_sid: str, auth_token: str, from_number: str) -> None:
        self._client = TwilioRestClient(account_sid, auth_token)
        self._from_number = from_number

    def send(self, to: str, body: str) -> str | None:
        message = self._client.messages.create(to=to, from_=self._from_number, body=body)
        logger.info("sms_sent to=%s sid=%s", to, message.sid)
        return message.sid


def get_sms_sender() -> SmsSender:
    settings = get_settings()
    return TwilioSmsSender(
        settings.twilio_account_sid,
        settings.twilio_auth_token,
        settings.twilio_phone_number,
    )
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `.venv/Scripts/python -m pytest tests/test_twilio_client.py -v`
Expected: PASS (3 passed)

- [ ] **Step 5: Add a fake sender fixture to `tests/conftest.py`**

Append to `tests/conftest.py`:

```python
class FakeSmsSender:
    """Records outbound SMS instead of calling Twilio."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []
        self.fail = False

    def send(self, to: str, body: str) -> str | None:
        if self.fail:
            raise RuntimeError("twilio unavailable")
        self.sent.append((to, body))
        return f"SM{len(self.sent):032d}"


@pytest.fixture
def sms() -> FakeSmsSender:
    return FakeSmsSender()
```

- [ ] **Step 6: Commit**

```bash
git add app/twilio_client.py tests/test_twilio_client.py tests/conftest.py
git commit -m "feat: twilio signature validation and SMS sender abstraction"
```

---

### Task 4: Missed-call service

**Files:**
- Create: `app/services/__init__.py`, `app/services/missed_call.py`
- Test: `tests/test_missed_call.py`

**Interfaces:**
- Consumes: `app.models.*`, `app.phone.normalize_phone`, `app.messaging.missed_call_body`, `app.twilio_client.SmsSender`.
- Produces:
  - `app.services.missed_call.MISSED_STATUSES: frozenset[str]` = `{"no-answer", "busy", "failed", "canceled"}`.
  - `app.services.missed_call.handle_call_status(db, sender, *, broker, call_sid, from_number, call_status) -> Call | None` — returns the persisted `Call`, or `None` when the number was unusable. Idempotent on `call_sid`.

- [ ] **Step 1: Write the failing test `tests/test_missed_call.py`**

```python
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Broker, Call, Client, Message
from app.services.missed_call import handle_call_status


def test_missed_call_from_unknown_number_creates_client_and_sends_generic_sms(
    db: Session, broker: Broker, sms
) -> None:
    call = handle_call_status(
        db,
        sms,
        broker=broker,
        call_sid="CA1",
        from_number="(555) 123-4567",
        call_status="no-answer",
    )

    client = db.execute(select(Client)).scalar_one()
    assert client.phone_number == "+15551234567"
    assert client.source == "inbound_call"
    assert client.full_name is None

    to, body = sms.sent[0]
    assert to == "+15551234567"
    assert "Hi " not in body
    assert "Acme Insurance" in body
    assert body.endswith("Reply STOP to opt out.")

    message = db.execute(select(Message)).scalar_one()
    assert message.call_id == call.id
    assert message.client_id == client.id
    assert message.direction == "outbound"
    assert message.twilio_message_sid is not None


def test_missed_call_from_known_client_personalizes_and_reuses_client(
    db: Session, broker: Broker, sms
) -> None:
    db.add(
        Client(
            broker_id=broker.id,
            full_name="Dana Reyes",
            phone_number="+15551234567",
            source="csv_import",
        )
    )
    db.commit()

    handle_call_status(
        db, sms, broker=broker, call_sid="CA2", from_number="+15551234567", call_status="busy"
    )

    assert len(db.execute(select(Client)).scalars().all()) == 1
    assert sms.sent[0][1].startswith("Hi Dana,")


def test_completed_call_is_logged_but_no_sms_is_sent(db: Session, broker: Broker, sms) -> None:
    handle_call_status(
        db, sms, broker=broker, call_sid="CA3", from_number="+15551234567", call_status="completed"
    )

    assert sms.sent == []
    assert db.execute(select(Message)).scalars().all() == []
    assert db.execute(select(Call)).scalar_one().status == "completed"


def test_duplicate_webhook_for_same_call_sid_sends_only_one_sms(
    db: Session, broker: Broker, sms
) -> None:
    for _ in range(2):
        handle_call_status(
            db,
            sms,
            broker=broker,
            call_sid="CA4",
            from_number="+15551234567",
            call_status="no-answer",
        )

    assert len(sms.sent) == 1
    assert len(db.execute(select(Call)).scalars().all()) == 1
    assert len(db.execute(select(Message)).scalars().all()) == 1


def test_unusable_from_number_is_skipped(db: Session, broker: Broker, sms) -> None:
    assert (
        handle_call_status(
            db, sms, broker=broker, call_sid="CA5", from_number="anonymous", call_status="no-answer"
        )
        is None
    )
    assert sms.sent == []


def test_sms_failure_still_records_the_call(db: Session, broker: Broker, sms) -> None:
    sms.fail = True

    handle_call_status(
        db, sms, broker=broker, call_sid="CA6", from_number="+15551234567", call_status="no-answer"
    )

    assert db.execute(select(Call)).scalar_one().status == "no-answer"
    assert db.execute(select(Message)).scalars().all() == []
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `.venv/Scripts/python -m pytest tests/test_missed_call.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.services.missed_call'`

- [ ] **Step 3: Write `app/services/missed_call.py`**

```python
import logging
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.messaging import missed_call_body
from app.models import Broker, Call, Client, Message
from app.phone import normalize_phone
from app.twilio_client import SmsSender

logger = logging.getLogger(__name__)

MISSED_STATUSES = frozenset({"no-answer", "busy", "failed", "canceled"})


def _find_or_create_client(db: Session, broker: Broker, phone_number: str) -> Client:
    existing = db.execute(
        select(Client).where(Client.broker_id == broker.id, Client.phone_number == phone_number)
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    client = Client(broker_id=broker.id, phone_number=phone_number, source="inbound_call")
    db.add(client)
    db.flush()
    logger.info("client_created broker=%s phone=%s source=inbound_call", broker.id, phone_number)
    return client


def handle_call_status(
    db: Session,
    sender: SmsSender,
    *,
    broker: Broker,
    call_sid: str,
    from_number: str,
    call_status: str,
) -> Call | None:
    """Record an inbound call and, when it was missed, send the follow-up SMS.

    Idempotent on `call_sid`: Twilio retries will not produce a second text.
    Returns None when the caller's number cannot be normalized (e.g. blocked
    caller ID), since there is nowhere to text.
    """
    already_handled = db.execute(
        select(Call).where(Call.twilio_call_sid == call_sid)
    ).scalar_one_or_none()
    if already_handled is not None:
        logger.info("call_status_duplicate sid=%s status=%s", call_sid, call_status)
        return already_handled

    phone_number = normalize_phone(from_number)
    if phone_number is None:
        logger.warning("call_status_unusable_number sid=%s from=%r", call_sid, from_number)
        return None

    client = _find_or_create_client(db, broker, phone_number)
    is_missed = call_status in MISSED_STATUSES

    call = Call(
        broker_id=broker.id,
        client_id=client.id,
        twilio_call_sid=call_sid,
        from_number=phone_number,
        status=call_status,
        ended_at=datetime.now(UTC),
    )
    db.add(call)
    db.flush()

    # Compliance audit trail: this text exists only because of this call.
    logger.info(
        "call_status_received sid=%s broker=%s client=%s status=%s missed=%s matched=%s",
        call_sid,
        broker.id,
        client.id,
        call_status,
        is_missed,
        client.source != "inbound_call",
    )

    if not is_missed:
        db.commit()
        return call

    body = missed_call_body(broker.name, client.full_name)
    try:
        message_sid = sender.send(phone_number, body)
    except Exception:
        logger.exception("sms_send_failed sid=%s to=%s", call_sid, phone_number)
        db.commit()
        return call

    db.add(
        Message(
            broker_id=broker.id,
            client_id=client.id,
            call_id=call.id,
            direction="outbound",
            body=body,
            twilio_message_sid=message_sid,
        )
    )
    db.commit()
    logger.info("missed_call_text_sent sid=%s message_sid=%s", call_sid, message_sid)
    return call
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `.venv/Scripts/python -m pytest tests/test_missed_call.py -v`
Expected: PASS (6 passed)

- [ ] **Step 5: Commit**

```bash
git add app/services tests/test_missed_call.py
git commit -m "feat: missed-call text-back service with idempotency and audit logging"
```

---

### Task 5: Twilio webhook endpoint and app wiring

**Files:**
- Create: `app/routers/__init__.py`, `app/routers/webhooks.py`, `app/main.py`
- Test: `tests/test_webhook_call_status.py`

**Interfaces:**
- Consumes: `app.services.missed_call.handle_call_status`, `app.twilio_client.get_sms_sender`, `app.twilio_client.is_valid_twilio_signature`, `app.db.get_db`, `app.config.get_settings`.
- Produces:
  - `app.main.app` — the FastAPI instance, with `GET /health` returning `{"status": "ok"}`.
  - `POST /webhooks/call-status` — form-encoded; `204` on success, `403` on bad signature, `404` when the dialed number has no broker.

- [ ] **Step 1: Write the failing test `tests/test_webhook_call_status.py`**

```python
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from twilio.request_validator import RequestValidator

from app.config import Settings, get_settings
from app.db import get_db
from app.main import app
from app.models import Broker, Message
from app.twilio_client import get_sms_sender

AUTH_TOKEN = "test_auth_token"
URL = "http://testserver/webhooks/call-status"


@pytest.fixture
def client(db: Session, sms) -> TestClient:
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_sms_sender] = lambda: sms
    app.dependency_overrides[get_settings] = lambda: Settings(
        twilio_auth_token=AUTH_TOKEN, public_base_url="http://testserver"
    )
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _signed(form: dict[str, str]) -> dict[str, str]:
    return {"X-Twilio-Signature": RequestValidator(AUTH_TOKEN).compute_signature(URL, form)}


def test_health(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}


def test_signed_missed_call_sends_sms(client: TestClient, db: Session, broker: Broker, sms) -> None:
    form = {
        "CallSid": "CA100",
        "From": "+15551234567",
        "To": broker.phone_number,
        "CallStatus": "no-answer",
    }

    response = client.post("/webhooks/call-status", data=form, headers=_signed(form))

    assert response.status_code == 204
    assert len(sms.sent) == 1
    assert db.execute(select(Message)).scalar_one().body.endswith("Reply STOP to opt out.")


def test_unsigned_request_is_rejected_and_does_nothing(
    client: TestClient, broker: Broker, sms
) -> None:
    form = {
        "CallSid": "CA101",
        "From": "+15551234567",
        "To": broker.phone_number,
        "CallStatus": "no-answer",
    }

    response = client.post("/webhooks/call-status", data=form)

    assert response.status_code == 403
    assert sms.sent == []


def test_unknown_destination_number_returns_404(client: TestClient, broker: Broker, sms) -> None:
    form = {
        "CallSid": "CA102",
        "From": "+15551234567",
        "To": "+15558887777",
        "CallStatus": "no-answer",
    }

    response = client.post("/webhooks/call-status", data=form, headers=_signed(form))

    assert response.status_code == 404
    assert sms.sent == []
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `.venv/Scripts/python -m pytest tests/test_webhook_call_status.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.main'`

- [ ] **Step 3: Write `app/routers/webhooks.py`**

```python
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
    if settings.public_base_url:
        return f"{settings.public_base_url.rstrip('/')}{request.url.path}"
    return str(request.url)


@router.post("/call-status", status_code=204)
async def call_status(
    request: Request,
    db: Session = Depends(get_db),
    sender: SmsSender = Depends(get_sms_sender),
    settings: Settings = Depends(get_settings),
) -> Response:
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
```

- [ ] **Step 4: Write `app/main.py`**

```python
import logging

from fastapi import FastAPI

from app.routers import webhooks

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

app = FastAPI(title="Broker Follow-Up & Renewal Tracker")
app.include_router(webhooks.router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
```

- [ ] **Step 5: Run the test to verify it passes**

Run: `.venv/Scripts/python -m pytest tests/test_webhook_call_status.py -v`
Expected: PASS (4 passed)

- [ ] **Step 6: Run the whole suite**

Run: `.venv/Scripts/python -m pytest -v`
Expected: PASS (all tests)

- [ ] **Step 7: Commit**

```bash
git add app/main.py app/routers tests/test_webhook_call_status.py
git commit -m "feat: signed Twilio call-status webhook endpoint"
```

- [ ] **Step 8: Live manual test (build-order item 3)**

1. `.venv/Scripts/python -m uvicorn app.main:app --reload --port 8000`
2. In a second terminal expose it: `ngrok http 8000`, copy the `https://` URL.
3. Put that URL in `.env` as `PUBLIC_BASE_URL`, restart uvicorn.
4. Insert the pilot broker row (Supabase SQL editor), using the Twilio number in E.164:
   ```sql
   insert into brokers (id, name, phone_number, timezone)
   values (gen_random_uuid()::text, 'Acme Insurance', '+15550001111', 'America/New_York');
   ```
5. Twilio Console → Phone Numbers → your number → Voice Configuration → "Call status changes" webhook → `https://<ngrok>/webhooks/call-status`, method POST.
6. Call the Twilio number from your mobile and let it ring out.
7. Confirm: the SMS arrives, and `select * from calls; select * from messages;` show one row each with the matching `twilio_call_sid`.

---

### Task 6: CSV import (service, endpoint, and CLI script)

**Files:**
- Create: `app/services/csv_import.py`, `app/routers/imports.py`, `app/auth.py`, `scripts/import_csv.py`, `sample_data/policies_sample.csv`
- Modify: `app/main.py` (register the imports router)
- Test: `tests/test_csv_import.py`

**Interfaces:**
- Consumes: `app.models.*`, `app.phone.normalize_phone`, `app.db.get_db`, `app.config.get_settings`.
- Produces:
  - `app.services.csv_import.ImportResult` — dataclass with `clients_created: int`, `clients_matched: int`, `policies_created: int`, `policies_updated: int`, `errors: list[str]`.
  - `app.services.csv_import.import_policies_csv(db: Session, broker: Broker, csv_text: str) -> ImportResult`.
  - `app.auth.require_api_key(x_api_key: str | None = Header(None), settings: Settings = Depends(get_settings)) -> None` — raises 401 when `IMPORT_API_KEY` is set and the header doesn't match.
  - `POST /import/policies?broker_id=...` — multipart `file` upload, returns the `ImportResult` as JSON.

**CSV contract:** header row required. Recognized column names (case-insensitive, spaces/underscores equivalent):

| Field | Accepted headers | Required |
|---|---|---|
| `full_name` | `full_name`, `name`, `client name`, `insured` | yes |
| `phone_number` | `phone_number`, `phone`, `mobile`, `cell` | yes |
| `email` | `email`, `email address` | no |
| `policy_type` | `policy_type`, `policy`, `line of business`, `lob` | yes |
| `renewal_date` | `renewal_date`, `renewal`, `expiration_date`, `expiry` | yes |
| `premium_amount` | `premium_amount`, `premium` | no |

Accepted date formats, tried in order: `%Y-%m-%d`, `%m/%d/%Y`, `%d/%m/%Y`, `%m/%d/%y`.

Upsert rule: a client is keyed on `(broker_id, normalized phone)`; a policy is keyed on `(client_id, policy_type)` — re-importing updates `renewal_date`, `premium_amount`, and `imported_at` rather than duplicating.

- [ ] **Step 1: Write the failing test `tests/test_csv_import.py`**

```python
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
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `.venv/Scripts/python -m pytest tests/test_csv_import.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.services.csv_import'`

- [ ] **Step 3: Write `app/services/csv_import.py`**

```python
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

        premium = _parse_premium(cell(row, "premium_amount"))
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
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `.venv/Scripts/python -m pytest tests/test_csv_import.py -v`
Expected: PASS (6 passed)

- [ ] **Step 5: Write `app/auth.py`**

```python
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
```

- [ ] **Step 6: Write `app/routers/imports.py`**

```python
from dataclasses import asdict

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.auth import require_api_key
from app.db import get_db
from app.models import Broker
from app.services.csv_import import import_policies_csv

router = APIRouter(prefix="/import", tags=["import"], dependencies=[Depends(require_api_key)])


@router.post("/policies")
async def import_policies(
    broker_id: str,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    broker = db.get(Broker, broker_id)
    if broker is None:
        raise HTTPException(status_code=404, detail="Unknown broker_id")

    csv_text = (await file.read()).decode("utf-8-sig")
    return asdict(import_policies_csv(db, broker, csv_text))
```

- [ ] **Step 7: Register the router in `app/main.py`**

Change the imports line and the wiring:

```python
from app.routers import imports, webhooks

app = FastAPI(title="Broker Follow-Up & Renewal Tracker")
app.include_router(webhooks.router)
app.include_router(imports.router)
```

- [ ] **Step 8: Write `scripts/import_csv.py`**

```python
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
```

- [ ] **Step 9: Write `sample_data/policies_sample.csv`**

```
full_name,phone,email,policy_type,renewal_date,premium
Dana Reyes,(555) 123-4567,dana@example.com,auto,2026-09-01,1200.50
Sam Okafor,555-222-3333,sam@example.com,home,2026-09-15,880.00
Rivera Landscaping LLC,555-444-5555,ops@riveralandscaping.com,commercial,2027-02-01,4300.00
```

- [ ] **Step 10: Run the whole suite**

Run: `.venv/Scripts/python -m pytest -v`
Expected: PASS (all tests)

- [ ] **Step 11: Commit**

```bash
git add app/services/csv_import.py app/routers/imports.py app/auth.py app/main.py scripts sample_data tests/test_csv_import.py
git commit -m "feat: CSV policy import via service, endpoint, and CLI script"
```

---

### Task 7: Daily renewal scan

**Files:**
- Create: `app/services/renewal_scan.py`, `app/routers/renewals.py`
- Modify: `app/main.py` (register the renewals router)
- Test: `tests/test_renewal_scan.py`

**Interfaces:**
- Consumes: `app.models.Policy`, `app.models.RenewalFlag`, `app.auth.require_api_key`, `app.db.get_db`, `app.config.get_settings`.
- Produces:
  - `app.services.renewal_scan.ScanResult` — dataclass with `window_days: int`, `flags_created: int`, `policy_ids: list[str]`.
  - `app.services.renewal_scan.scan_renewals(db: Session, *, window_days: int, today: date | None = None, broker_id: str | None = None) -> ScanResult`.
  - `POST /jobs/renewal-scan` — optional `window_days` and `broker_id` query params; returns `ScanResult` as JSON.

- [ ] **Step 1: Write the failing test `tests/test_renewal_scan.py`**

```python
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Broker, Client, Policy, RenewalFlag
from app.services.renewal_scan import scan_renewals

TODAY = date(2026, 8, 10)


def _policy(db: Session, broker: Broker, days_out: int, policy_type: str) -> Policy:
    client = Client(broker_id=broker.id, full_name=f"C {policy_type}", phone_number=f"+1555000{days_out:04d}")
    db.add(client)
    db.flush()
    policy = Policy(
        client_id=client.id,
        broker_id=broker.id,
        policy_type=policy_type,
        renewal_date=TODAY + timedelta(days=days_out),
    )
    db.add(policy)
    db.commit()
    return policy


def test_flags_only_policies_inside_the_window(db: Session, broker: Broker) -> None:
    inside = _policy(db, broker, 10, "auto")
    boundary = _policy(db, broker, 30, "home")
    outside = _policy(db, broker, 31, "commercial")
    expired = _policy(db, broker, -1, "umbrella")

    result = scan_renewals(db, window_days=30, today=TODAY)

    assert result.flags_created == 2
    assert set(result.policy_ids) == {inside.id, boundary.id}
    assert outside.id not in result.policy_ids
    assert expired.id not in result.policy_ids


def test_flag_records_the_window_and_starts_unnotified(db: Session, broker: Broker) -> None:
    _policy(db, broker, 5, "auto")

    scan_renewals(db, window_days=30, today=TODAY)

    flag = db.execute(select(RenewalFlag)).scalar_one()
    assert flag.window_days == 30
    assert flag.notified is False
    assert flag.flagged_at is not None


def test_rerunning_the_scan_does_not_duplicate_flags(db: Session, broker: Broker) -> None:
    _policy(db, broker, 5, "auto")

    scan_renewals(db, window_days=30, today=TODAY)
    second = scan_renewals(db, window_days=30, today=TODAY)

    assert second.flags_created == 0
    assert len(db.execute(select(RenewalFlag)).scalars().all()) == 1


def test_window_is_configurable(db: Session, broker: Broker) -> None:
    _policy(db, broker, 45, "auto")

    assert scan_renewals(db, window_days=30, today=TODAY).flags_created == 0
    assert scan_renewals(db, window_days=60, today=TODAY).flags_created == 1


def test_scan_can_be_limited_to_one_broker(db: Session, broker: Broker) -> None:
    other = Broker(name="Other Agency", phone_number="+15550002222")
    db.add(other)
    db.commit()
    _policy(db, broker, 5, "auto")
    _policy(db, other, 5, "home")

    result = scan_renewals(db, window_days=30, today=TODAY, broker_id=broker.id)

    assert result.flags_created == 1
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `.venv/Scripts/python -m pytest tests/test_renewal_scan.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.services.renewal_scan'`

- [ ] **Step 3: Write `app/services/renewal_scan.py`**

```python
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
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `.venv/Scripts/python -m pytest tests/test_renewal_scan.py -v`
Expected: PASS (5 passed)

- [ ] **Step 5: Write `app/routers/renewals.py`**

```python
from dataclasses import asdict

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.auth import require_api_key
from app.config import Settings, get_settings
from app.db import get_db
from app.services.renewal_scan import scan_renewals

router = APIRouter(prefix="/jobs", tags=["jobs"], dependencies=[Depends(require_api_key)])


@router.post("/renewal-scan")
def renewal_scan(
    window_days: int | None = None,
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
```

- [ ] **Step 6: Register the router in `app/main.py`**

```python
from app.routers import imports, renewals, webhooks

app.include_router(webhooks.router)
app.include_router(imports.router)
app.include_router(renewals.router)
```

- [ ] **Step 7: Run the whole suite**

Run: `.venv/Scripts/python -m pytest -v`
Expected: PASS (all tests)

- [ ] **Step 8: Commit**

```bash
git add app/services/renewal_scan.py app/routers/renewals.py app/main.py tests/test_renewal_scan.py
git commit -m "feat: daily renewal scan with idempotent flagging"
```

---

### Task 8: Broker dashboard

**Files:**
- Create: `app/routers/dashboard.py`, `app/templates/dashboard.html`
- Modify: `app/main.py` (register the dashboard router)
- Test: `tests/test_dashboard.py`

**Interfaces:**
- Consumes: `app.models.Message`, `app.models.RenewalFlag`, `app.models.Broker`, `app.db.get_db`.
- Produces:
  - `GET /` — HTML page with two tables: the 50 most recent outbound messages, and all unnotified renewal flags ordered by renewal date.
  - `POST /flags/{flag_id}/acknowledge` — sets `notified = True`, redirects back to `/`.

- [ ] **Step 1: Write the failing test `tests/test_dashboard.py`**

```python
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db import get_db
from app.main import app
from app.models import Broker, Client, Message, Policy, RenewalFlag


@pytest.fixture
def client(db: Session) -> TestClient:
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def seeded(db: Session, broker: Broker) -> RenewalFlag:
    contact = Client(broker_id=broker.id, full_name="Dana Reyes", phone_number="+15551234567")
    db.add(contact)
    db.flush()
    db.add(
        Message(
            broker_id=broker.id,
            client_id=contact.id,
            direction="outbound",
            body="Hi Dana, sorry we missed your call - this is Acme Insurance.",
        )
    )
    policy = Policy(
        client_id=contact.id,
        broker_id=broker.id,
        policy_type="auto",
        renewal_date=date(2026, 9, 1),
    )
    db.add(policy)
    db.flush()
    flag = RenewalFlag(policy_id=policy.id, window_days=30)
    db.add(flag)
    db.commit()
    db.refresh(flag)
    return flag


def test_dashboard_shows_messages_and_flags(client: TestClient, seeded: RenewalFlag) -> None:
    response = client.get("/")

    assert response.status_code == 200
    body = response.text
    assert "Dana Reyes" in body
    assert "sorry we missed your call" in body
    assert "auto" in body
    assert "2026-09-01" in body


def test_acknowledging_a_flag_hides_it(client: TestClient, db: Session, seeded: RenewalFlag) -> None:
    response = client.post(f"/flags/{seeded.id}/acknowledge", follow_redirects=False)

    assert response.status_code == 303
    db.refresh(seeded)
    assert seeded.notified is True
    assert "2026-09-01" not in client.get("/").text


def test_acknowledging_an_unknown_flag_is_404(client: TestClient) -> None:
    assert client.post("/flags/does-not-exist/acknowledge").status_code == 404
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `.venv/Scripts/python -m pytest tests/test_dashboard.py -v`
Expected: FAIL — `404 Not Found` for `GET /` (the router doesn't exist yet)

- [ ] **Step 3: Write `app/routers/dashboard.py`**

```python
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Client, Message, Policy, RenewalFlag

router = APIRouter(tags=["dashboard"])
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parent.parent / "templates"))


@router.get("/", response_class=HTMLResponse)
def dashboard(request: Request, db: Session = Depends(get_db)) -> HTMLResponse:
    messages = (
        db.execute(
            select(Message, Client)
            .join(Client, Message.client_id == Client.id)
            .where(Message.direction == "outbound")
            .order_by(Message.sent_at.desc())
            .limit(50)
        )
        .tuples()
        .all()
    )
    flags = (
        db.execute(
            select(RenewalFlag, Policy, Client)
            .join(Policy, RenewalFlag.policy_id == Policy.id)
            .join(Client, Policy.client_id == Client.id)
            .where(RenewalFlag.notified.is_(False))
            .order_by(Policy.renewal_date.asc())
        )
        .tuples()
        .all()
    )
    return templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context={"messages": messages, "flags": flags},
    )


@router.post("/flags/{flag_id}/acknowledge")
def acknowledge_flag(flag_id: str, db: Session = Depends(get_db)) -> RedirectResponse:
    flag = db.get(RenewalFlag, flag_id)
    if flag is None:
        raise HTTPException(status_code=404, detail="Unknown flag")
    flag.notified = True
    db.commit()
    return RedirectResponse(url="/", status_code=303)
```

- [ ] **Step 4: Write `app/templates/dashboard.html`**

```html
<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>Broker Follow-Up Dashboard</title>
    <style>
      :root { color-scheme: light dark; }
      body { font-family: system-ui, sans-serif; margin: 2rem auto; max-width: 60rem; padding: 0 1rem; }
      h1 { font-size: 1.4rem; }
      h2 { font-size: 1.1rem; margin-top: 2.5rem; }
      table { border-collapse: collapse; width: 100%; font-size: 0.9rem; }
      th, td { text-align: left; padding: 0.5rem 0.6rem; border-bottom: 1px solid rgba(128,128,128,0.35); vertical-align: top; }
      th { font-weight: 600; }
      .empty { opacity: 0.7; font-style: italic; }
      button { padding: 0.25rem 0.6rem; cursor: pointer; }
    </style>
  </head>
  <body>
    <h1>Broker Follow-Up &amp; Renewal Tracker</h1>

    <h2>Upcoming renewals</h2>
    {% if flags %}
    <table>
      <thead>
        <tr><th>Renewal date</th><th>Client</th><th>Phone</th><th>Policy</th><th>Window</th><th></th></tr>
      </thead>
      <tbody>
        {% for flag, policy, client in flags %}
        <tr>
          <td>{{ policy.renewal_date }}</td>
          <td>{{ client.full_name or "(no name on file)" }}</td>
          <td>{{ client.phone_number }}</td>
          <td>{{ policy.policy_type }}</td>
          <td>{{ flag.window_days }}d</td>
          <td>
            <form method="post" action="/flags/{{ flag.id }}/acknowledge">
              <button type="submit">Mark handled</button>
            </form>
          </td>
        </tr>
        {% endfor %}
      </tbody>
    </table>
    {% else %}
    <p class="empty">No renewals flagged right now.</p>
    {% endif %}

    <h2>Recent missed-call texts</h2>
    {% if messages %}
    <table>
      <thead>
        <tr><th>Sent</th><th>To</th><th>Phone</th><th>Message</th></tr>
      </thead>
      <tbody>
        {% for message, client in messages %}
        <tr>
          <td>{{ message.sent_at }}</td>
          <td>{{ client.full_name or "(unknown caller)" }}</td>
          <td>{{ client.phone_number }}</td>
          <td>{{ message.body }}</td>
        </tr>
        {% endfor %}
      </tbody>
    </table>
    {% else %}
    <p class="empty">No texts sent yet.</p>
    {% endif %}
  </body>
</html>
```

- [ ] **Step 5: Register the router in `app/main.py`**

```python
from app.routers import dashboard, imports, renewals, webhooks

app.include_router(webhooks.router)
app.include_router(imports.router)
app.include_router(renewals.router)
app.include_router(dashboard.router)
```

- [ ] **Step 6: Run the test to verify it passes**

Run: `.venv/Scripts/python -m pytest tests/test_dashboard.py -v`
Expected: PASS (3 passed)

- [ ] **Step 7: Run the whole suite**

Run: `.venv/Scripts/python -m pytest -v`
Expected: PASS (all tests)

- [ ] **Step 8: Commit**

```bash
git add app/routers/dashboard.py app/templates app/main.py tests/test_dashboard.py
git commit -m "feat: broker dashboard for missed-call texts and renewal flags"
```

---

### Task 9: Deployment, scheduling, and README

**Files:**
- Create: `README.md`, `Procfile`, `render.yaml`
- Test: manual verification steps below (no new automated tests)

**Interfaces:**
- Consumes: everything above.
- Produces: a deployed service with a daily cron hitting `POST /jobs/renewal-scan`.

- [ ] **Step 1: Write `Procfile`**

```
web: uvicorn app.main:app --host 0.0.0.0 --port $PORT
```

- [ ] **Step 2: Write `render.yaml`**

```yaml
services:
  - type: web
    name: broker-followup
    runtime: python
    plan: free
    buildCommand: pip install -r requirements.txt
    startCommand: uvicorn app.main:app --host 0.0.0.0 --port $PORT
    healthCheckPath: /health
    envVars:
      - key: TWILIO_ACCOUNT_SID
        sync: false
      - key: TWILIO_AUTH_TOKEN
        sync: false
      - key: TWILIO_PHONE_NUMBER
        sync: false
      - key: DATABASE_URL
        sync: false
      - key: PUBLIC_BASE_URL
        sync: false
      - key: IMPORT_API_KEY
        sync: false
      - key: RENEWAL_WINDOW_DAYS
        value: "30"

  - type: cron
    name: broker-renewal-scan
    runtime: python
    plan: starter
    schedule: "0 12 * * *"   # 12:00 UTC = 8am ET
    buildCommand: pip install -r requirements.txt
    startCommand: >
      python -c "import os,urllib.request;
      req=urllib.request.Request(os.environ['PUBLIC_BASE_URL'].rstrip('/')+'/jobs/renewal-scan',
      method='POST', headers={'X-API-Key': os.environ['IMPORT_API_KEY']});
      print(urllib.request.urlopen(req).read().decode())"
    envVars:
      - key: PUBLIC_BASE_URL
        sync: false
      - key: IMPORT_API_KEY
        sync: false
```

- [ ] **Step 3: Write `README.md`**

````markdown
# Broker Follow-Up & Renewal Tracker (MVP)

Pilot service for insurance brokers. Two features:

1. **Missed-call text-back** — Twilio posts call-status webhooks; unanswered calls get an automatic follow-up SMS.
2. **Renewal flagging** — a daily job flags policies renewing inside a configurable window (default 30 days) for the broker to review.

Design doc: [`system-design.md`](system-design.md).

## Local setup

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
cp .env.example .env    # then fill it in
```

`DATABASE_URL` comes from Supabase → Project Settings → Database → Connection string → URI.
Change the scheme to `postgresql+psycopg://` and substitute your database password.

Apply the schema by pasting [`sql/schema.sql`](sql/schema.sql) into the Supabase SQL editor.

Add the pilot broker (phone number in E.164, matching the Twilio number):

```sql
insert into brokers (id, name, phone_number, timezone)
values (gen_random_uuid()::text, 'Acme Insurance', '+15550001111', 'America/New_York');
```

## Run

```bash
.venv/Scripts/python -m uvicorn app.main:app --reload --port 8000
```

- Dashboard: http://localhost:8000/
- Health: http://localhost:8000/health
- API docs: http://localhost:8000/docs

## Tests

```bash
.venv/Scripts/python -m pytest -v
```

Tests run against in-memory SQLite and a fake SMS sender — no Twilio or Supabase credentials needed, and no real texts are ever sent.

## Twilio setup

Console → Phone Numbers → your number → Voice Configuration → **Call status changes** →
`POST https://<your-host>/webhooks/call-status`.

Set `PUBLIC_BASE_URL` to the same host. It's used to reconstruct the URL Twilio signed;
without it, signature validation fails behind a proxy or load balancer.

STOP/UNSUBSCRIBE handling is done by Twilio's built-in Advanced Opt-Out — no application code required.

## Importing policies

Endpoint:

```bash
curl -X POST "https://<your-host>/import/policies?broker_id=<uuid>" \
  -H "X-API-Key: $IMPORT_API_KEY" \
  -F "file=@policies.csv"
```

Or locally:

```bash
.venv/Scripts/python -m scripts.import_csv <broker_id> sample_data/policies_sample.csv
```

Required columns: name, phone, policy type, renewal date (header aliases are accepted —
see `HEADER_ALIASES` in `app/services/csv_import.py`). Optional: email, premium.
Re-importing updates existing rows rather than duplicating them.

## Renewal scan

```bash
curl -X POST "https://<your-host>/jobs/renewal-scan" -H "X-API-Key: $IMPORT_API_KEY"
```

Optional query params: `window_days`, `broker_id`. Runs daily via the cron service in
`render.yaml`. Re-running the same day is safe — it won't duplicate flags.

## Scope guardrails

- Only contacts numbers that just called the broker. No cold outreach.
- Renewal output is broker-facing only — no client-facing renewal SMS.
- The system surfaces renewal dates; it makes no coverage recommendations.
````

- [ ] **Step 4: Deploy and verify**

1. Push to GitHub; connect the repo in Render (it will pick up `render.yaml`).
2. Fill in the `sync: false` env vars in the Render dashboard.
3. Confirm `GET https://<host>/health` returns `{"status":"ok"}`.
4. Point the Twilio status callback at the deployed URL and repeat the live missed-call test from Task 5, Step 8.
5. Import `sample_data/policies_sample.csv` against the pilot broker and confirm the rows land.
6. Trigger `POST /jobs/renewal-scan` manually and confirm flags appear on the dashboard.
7. Only then leave the cron service enabled.

- [ ] **Step 5: Commit**

```bash
git add README.md Procfile render.yaml
git commit -m "chore: deployment config, cron schedule, and README"
```

---

## Remaining open questions (from the design doc, §8)

These do **not** block the build — each has a working default in place:

1. **Exact CSV column format** — handled by `HEADER_ALIASES`. Once a real AMS export arrives, add its headers to that dict and add a test row to `tests/test_csv_import.py`.
2. **Where renewal notifications land** — dashboard only for v1. If the pilot broker wants an email digest, that's a new task: a `notify_renewals` service that reads unnotified flags, sends one digest, and sets `notified = True` (the column and the acknowledge flow already exist).
3. **Name-mismatch fallback for personalization** — `missed_call_body` already degrades to the generic greeting when `full_name` is empty. For joint policyholders and business names, the current behavior is to use the leading token of whatever is on file. If that reads badly on real data, add a `preferred_name` column to `clients` and prefer it in `first_name()`.
