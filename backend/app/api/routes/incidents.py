from typing import Literal

from app.core.db import get_db_conn
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/incidents", tags=["incidents"])


class RemediationApprovalRequest(BaseModel):
    approved_by: str = Field(min_length=2, max_length=120)
    decision: Literal["approve_and_execute", "acknowledge", "resolve"] = "approve_and_execute"


class AlertRuleRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    service_name: str = "*"
    metric_name: Literal["cpu_pct", "memory_mb", "latency_p99_ms", "error_rate"]
    threshold: float = Field(gt=0.0)
    severity: Literal["SEV1", "SEV2", "SEV3", "SEV4"]
    channel: str = "slack:#sre-alerts"


@router.get("")
def list_incidents(status: str | None = None, source: str | None = None):
    clauses = []
    params: list = []
    if status in ("open", "acknowledged", "remediated", "resolved"):
        params.append(status)
        clauses.append("status = %s")
    if source in ("real", "simulated"):
        params.append(source)
        clauses.append("telemetry_source = %s")
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with get_db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT * FROM incidents {where} ORDER BY created_at DESC LIMIT 50",
                tuple(params),
            )
            return {"incidents": [dict(r) for r in cur.fetchall()]}


@router.post("/{incident_id}/remediate")
def remediate_incident(incident_id: str, payload: RemediationApprovalRequest):
    new_status = {
        "approve_and_execute": "remediated",
        "acknowledge": "acknowledged",
        "resolve": "resolved",
    }[payload.decision]

    with get_db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM incidents WHERE id = %s FOR UPDATE", (incident_id,))
            inc = cur.fetchone()
            if not inc:
                raise HTTPException(status_code=404, detail="Incident not found.")

            result_msg = (
                f"Human-approved by {payload.approved_by}: executed '{inc['recommended_action']}'."
                if payload.decision == "approve_and_execute"
                else f"Transitioned to {new_status} by {payload.approved_by}."
            )
            cur.execute(
                """
                UPDATE incidents
                SET status = %s,
                    remediation_approved_by = %s,
                    remediation_result = %s,
                    updated_at = NOW()
                WHERE id = %s
                RETURNING *
                """,
                (new_status, payload.approved_by, result_msg, incident_id),
            )
            updated = dict(cur.fetchone())
            conn.commit()
    return {"incident": updated}


@router.get("/alerts/rules")
def list_alert_rules():
    with get_db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM alert_rules ORDER BY created_at ASC")
            rules = [dict(r) for r in cur.fetchall()]
            cur.execute(
                """
                SELECT an.*, i.service_name, i.telemetry_source
                FROM alert_notifications an
                LEFT JOIN incidents i ON i.id = an.incident_id
                ORDER BY an.sent_at DESC
                LIMIT 30
                """
            )
            notifications = [dict(r) for r in cur.fetchall()]
    return {"rules": rules, "notifications": notifications}


@router.post("/alerts/rules", status_code=201)
def create_alert_rule(payload: AlertRuleRequest):
    with get_db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO alert_rules (name, service_name, metric_name, threshold, severity, channel)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (name) DO UPDATE
                SET threshold = EXCLUDED.threshold, severity = EXCLUDED.severity, channel = EXCLUDED.channel
                RETURNING *
                """,
                (payload.name, payload.service_name, payload.metric_name, payload.threshold, payload.severity, payload.channel),
            )
            rule = dict(cur.fetchone())
            conn.commit()
    return {"rule": rule}
