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
