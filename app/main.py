import logging

from fastapi import FastAPI

from app.routers import dashboard, imports, renewals, webhooks

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

app = FastAPI(title="Broker Follow-Up & Renewal Tracker")
app.include_router(webhooks.router)
app.include_router(imports.router)
app.include_router(renewals.router)
app.include_router(dashboard.router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
