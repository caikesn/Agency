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
    # NOTE: any holder of the shared IMPORT_API_KEY can import for any
    # broker_id — there is no per-broker ownership check. Acceptable for
    # the pilot (operator-run imports, 1-3 brokers); per-broker keys are
    # required before this endpoint is exposed to brokers directly.
    broker_id: str,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    broker = db.get(Broker, broker_id)
    if broker is None:
        raise HTTPException(status_code=404, detail="Unknown broker_id")

    csv_text = (await file.read()).decode("utf-8-sig")
    return asdict(import_policies_csv(db, broker, csv_text))
