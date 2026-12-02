from contextlib import asynccontextmanager

from app.api.routes import incidents, telemetry
from app.core.config import get_settings
from app.core.db import close_pool, get_db_conn, get_pool
from app.core.logging import configure_logging, get_logger
from fastapi import FastAPI
from fastapi.responses import PlainTextResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

settings = get_settings()
configure_logging(settings.log_level)
logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    get_pool()
    logger.info("SentinelOps backend started")
    yield
    close_pool()


app = FastAPI(
    title="SentinelOps Application Observability & Incident Intelligence API",
    version="1.0.0",
    description="ML anomaly detection (IsolationForest), structured log analysis, Prometheus metrics, AI incident summaries, and human-approved remediations.",
    lifespan=lifespan,
)


@app.get("/health")
def health():
    db_ok = False
    try:
        with get_db_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                db_ok = True
    except Exception:
        db_ok = False
    return {"status": "healthy" if db_ok else "degraded", "service": "sentinelops-backend"}


@app.get("/metrics")
def prometheus_metrics():
    return PlainTextResponse(generate_latest().decode("utf-8"), media_type=CONTENT_TYPE_LATEST)


app.include_router(telemetry.router)
app.include_router(incidents.router)
