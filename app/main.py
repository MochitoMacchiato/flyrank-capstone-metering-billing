from fastapi import FastAPI, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api import checkout, generate, webhooks
from app.db import get_db
from app.errors import AppError

app = FastAPI(title="Usage Metering & Billing Engine")
app.include_router(generate.router)
app.include_router(checkout.router)
app.include_router(webhooks.router)


@app.exception_handler(AppError)
async def app_error_handler(request: Request, exc: AppError):
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": exc.error, "message": exc.message, **exc.extra},
        headers=exc.headers,
    )


@app.get("/health")
def health(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    return {"status": "ok"}