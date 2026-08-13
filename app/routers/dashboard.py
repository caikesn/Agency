from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import require_dashboard_login
from app.db import get_db
from app.models import Client, Message, Policy, RenewalFlag

router = APIRouter(tags=["dashboard"], dependencies=[Depends(require_dashboard_login)])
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
