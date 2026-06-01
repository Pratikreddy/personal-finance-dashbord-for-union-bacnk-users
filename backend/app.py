from __future__ import annotations

from fastapi import FastAPI

from backend.api.routes_data import router as data_router
from backend.api.routes_extract import router as extract_router
from backend.api.routes_phonepe import router as phonepe_router
from backend.auth.routes import router as auth_router
from backend.db.sqlite import init_db
from backend.startup import reconcile_startup_state

app = FastAPI(title="Union Bank Statement Extractor")


@app.on_event("startup")
def on_startup():
    init_db()
    reconcile_startup_state()


@app.get("/health")
def health():
    return {"status": "ok"}


app.include_router(auth_router)
app.include_router(extract_router)
app.include_router(phonepe_router)
app.include_router(data_router)
