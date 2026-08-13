from dataclasses import asdict

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.auth import require_api_key
from app.db import get_db
from app.models import Broker
from app.services.csv_import import import_policies_csv

router = APIRouter(prefix="/import", tags=["import"], dependencies=[Depends(require_api_key)])

# A pilot broker's whole book is a few thousand rows; anything past this is a
# mistake or an attempt to exhaust memory, since we read the upload in full.
MAX_UPLOAD_BYTES = 5 * 1024 * 1024


def _decode(raw: bytes) -> str:
    """Decode a CSV upload, tolerating the encodings AMS exports actually use.

    utf-8-sig first (it strips Excel's BOM), then cp1252, which is what a
    Windows-authored export lands in and which never raises on valid bytes.
    """
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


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

    raw = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"CSV exceeds the {MAX_UPLOAD_BYTES // (1024 * 1024)}MB upload limit",
        )

    return asdict(import_policies_csv(db, broker, _decode(raw)))
