import json
from typing import Literal

import httpx
from app.core.config import get_settings
from app.core.db import get_db_conn
from app.services.telemetry_service import (
    ingest_telemetry_batch,
    run_and_store_ml_evaluation,
    simulate_incident_scenario,
)
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/telemetry", tags=["telemetry"])


class TelemetryPointIn(BaseModel):
    service_name: str = Field(min_length=2, max_length=80)
    telemetry_source: Literal["real", "simulated"] = "real"
    scenario_label: str = "live"
    cpu_pct: float = Field(ge=0.0, le=100.0)
    memory_mb: float = Field(ge=1.0)
    latency_p99_ms: float = Field(ge=0.0)
    throughput_rps: float = Field(ge=0.0)
    error_rate: float = Field(ge=0.0, le=1.0)


class LogEntryIn(BaseModel):
    service_name: str = Field(min_length=2, max_length=80)
    telemetry_source: Literal["real", "simulated"] = "real"
    level: Literal["DEBUG", "INFO", "WARN", "ERROR", "CRITICAL"] = "INFO"
    trace_id: str = ""
    message: str = Field(min_length=1, max_length=2000)
    attributes: dict = Field(default_factory=dict)


class SimulateRequest(BaseModel):
    service_name: str = Field(default="checkout-api", min_length=2, max_length=80)
    scenario: Literal["normal", "cpu_saturation", "memory_leak", "db_latency_cascade", "http_5xx_burst"] = "db_latency_cascade"
    count: int = Field(default=12, ge=3, le=100)


@router.get("")
def list_telemetry(service_name: str | None = None, source: str | None = None, limit: int = 120):
    clauses = []
    params: list = []
    if service_name:
        params.append(service_name)
        clauses.append("service_name = %s")
    if source in ("real", "simulated"):
        params.append(source)
        clauses.append("telemetry_source = %s")
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(min(500, max(1, limit)))
    with get_db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT id, service_name, telemetry_source, scenario_label,
                       cpu_pct, memory_mb, latency_p99_ms, throughput_rps, error_rate,
                       anomaly_score, is_anomaly, recorded_at
                FROM telemetry_points
                {where}
                ORDER BY recorded_at DESC
                LIMIT %s
                """,
                tuple(params),
            )
            rows = [dict(r) for r in cur.fetchall()]
    rows.reverse()
    return {"points": rows}


@router.post("/ingest")
def ingest_points(points: list[TelemetryPointIn]):
    return ingest_telemetry_batch([p.model_dump() for p in points])


@router.post("/scrape-demo")
def scrape_demo_service():
    settings = get_settings()
    try:
        with httpx.Client(timeout=4.0) as client:
            resp = client.get(f"{settings.demo_service_url}/telemetry/snapshot")
            resp.raise_for_status()
            snap = resp.json()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Demo service unreachable: {exc}")

    snap["telemetry_source"] = "real"
    res = ingest_telemetry_batch([snap])
    return {"snapshot": snap, "ingestion": res}


@router.post("/simulate")
def run_simulation(payload: SimulateRequest):
    return simulate_incident_scenario(
        service_name=payload.service_name,
        scenario=payload.scenario,
        count=payload.count,
    )


@router.get("/logs")
def query_logs(level: str | None = None, search: str = "", limit: int = 80):
    clauses = []
    params: list = []
    if level in ("DEBUG", "INFO", "WARN", "ERROR", "CRITICAL"):
        params.append(level)
        clauses.append("level = %s")
    if search.strip():
        params.append(f"%{search.strip()}%")
        clauses.append("message ILIKE %s")
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(min(300, max(1, limit)))
    with get_db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT id, service_name, telemetry_source, level, trace_id, message, attributes, logged_at
                FROM log_entries
                {where}
                ORDER BY logged_at DESC
                LIMIT %s
                """,
                tuple(params),
            )
            return {"logs": [dict(r) for r in cur.fetchall()]}


@router.post("/logs", status_code=201)
def ingest_log(entry: LogEntryIn):
    with get_db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO log_entries (service_name, telemetry_source, level, trace_id, message, attributes)
                VALUES (%s, %s, %s, %s, %s, %s::jsonb)
                RETURNING id, service_name, telemetry_source, level, trace_id, message, logged_at
                """,
                (
                    entry.service_name,
                    entry.telemetry_source,
                    entry.level,
                    entry.trace_id,
                    entry.message,
                    json.dumps(entry.attributes),
                ),
            )
            row = dict(cur.fetchone())
            conn.commit()
    return {"log": row}


@router.post("/ml-evaluate")
def evaluate_ml():
    return {"evaluation": run_and_store_ml_evaluation()}


@router.get("/ml-evaluations")
def list_ml_evaluations():
    with get_db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM ml_evaluations ORDER BY evaluated_at DESC LIMIT 10")
            return {"evaluations": [dict(r) for r in cur.fetchall()]}
