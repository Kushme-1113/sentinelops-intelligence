import json
from typing import Any

import pandas as pd
from app.core.db import get_db_conn
from app.services.incident_intelligence import (
    analyze_root_causes,
    classify_severity,
    generate_ai_incident_summary,
)
from app.services.ml_engine import (
    evaluate_ml_on_labeled_scenarios,
    generate_synthetic_telemetry,
    score_telemetry,
)
from prometheus_client import Counter, Gauge

SENTINEL_TELEMETRY_INGESTED = Counter(
    "sentinelops_telemetry_points_total",
    "Total telemetry points ingested",
    ["service_name", "telemetry_source"],
)
SENTINEL_INCIDENTS_CREATED = Counter(
    "sentinelops_incidents_created_total",
    "Total incidents created by anomaly detector",
    ["service_name", "severity", "telemetry_source"],
)
SENTINEL_LATEST_ANOMALY_SCORE = Gauge(
    "sentinelops_latest_anomaly_score",
    "Latest IsolationForest anomaly score per service",
    ["service_name"],
)


def ingest_telemetry_batch(points: list[dict[str, Any]]) -> dict[str, Any]:
    if not points:
        return {"ingested": 0, "anomalies": 0, "incidents_created": []}

    df = pd.DataFrame(points)
    scored = score_telemetry(df)
    incidents_created: list[dict[str, Any]] = []

    with get_db_conn() as conn:
        with conn.cursor() as cur:
            for row in scored.to_dict(orient="records"):
                cur.execute(
                    """
                    INSERT INTO telemetry_points (
                        service_name, telemetry_source, scenario_label,
                        cpu_pct, memory_mb, latency_p99_ms, throughput_rps, error_rate,
                        anomaly_score, is_anomaly
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        row["service_name"],
                        row["telemetry_source"],
                        row.get("scenario_label", "normal"),
                        float(row["cpu_pct"]),
                        float(row["memory_mb"]),
                        float(row["latency_p99_ms"]),
                        float(row["throughput_rps"]),
                        float(row["error_rate"]),
                        float(row["anomaly_score"]),
                        bool(row["is_anomaly"]),
                    ),
                )
                SENTINEL_TELEMETRY_INGESTED.labels(row["service_name"], row["telemetry_source"]).inc()
                SENTINEL_LATEST_ANOMALY_SCORE.labels(row["service_name"]).set(float(row["anomaly_score"]))

            # Create one incident per (service_name, telemetry_source) if anomalies exist in the batch
            anomalous_df = scored[scored["is_anomaly"]]
            if not anomalous_df.empty:
                for (svc, src), grp in anomalous_df.groupby(["service_name", "telemetry_source"]):
                    peak = grp.sort_values("anomaly_score", ascending=False).iloc[0].to_dict()
                    severity = classify_severity(peak, float(peak["anomaly_score"]))

                    cur.execute(
                        """
                        SELECT level, trace_id, message, logged_at
                        FROM log_entries
                        WHERE service_name = %s AND level IN ('ERROR', 'CRITICAL', 'WARN')
                        ORDER BY logged_at DESC
                        LIMIT 8
                        """,
                        (svc,),
                    )
                    recent_logs = [dict(r) for r in cur.fetchall()]
                    hypotheses, remediation, title = analyze_root_causes(
                        service_name=svc,
                        metrics=peak,
                        recent_error_logs=recent_logs,
                    )
                    ai_summary = generate_ai_incident_summary(
                        service_name=svc,
                        telemetry_source=src,
                        severity=severity,
                        metrics=peak,
                        hypotheses=hypotheses,
                        recent_error_logs=recent_logs,
                    )
                    cur.execute(
                        """
                        INSERT INTO incidents (
                            service_name, telemetry_source, title, severity, status,
                            anomaly_score, evidence, ai_summary, root_cause_hypotheses, recommended_action
                        )
                        VALUES (%s, %s, %s, %s, 'open', %s, %s::jsonb, %s, %s::jsonb, %s)
                        RETURNING id, service_name, telemetry_source, title, severity, status, anomaly_score, created_at
                        """,
                        (
                            svc,
                            src,
                            title,
                            severity,
                            float(peak["anomaly_score"]),
                            json.dumps(
                                {
                                    "cpu_pct": float(peak["cpu_pct"]),
                                    "memory_mb": float(peak["memory_mb"]),
                                    "latency_p99_ms": float(peak["latency_p99_ms"]),
                                    "throughput_rps": float(peak["throughput_rps"]),
                                    "error_rate": float(peak["error_rate"]),
                                    "anomalous_samples": int(len(grp)),
                                }
                            ),
                            ai_summary,
                            json.dumps(hypotheses),
                            remediation,
                        ),
                    )
                    inc = dict(cur.fetchone())
                    incidents_created.append(inc)
                    SENTINEL_INCIDENTS_CREATED.labels(svc, severity, src).inc()

                    # Trigger matching enabled alert rules (simulated notifications)
                    cur.execute("SELECT name, metric_name, threshold, severity, channel FROM alert_rules WHERE enabled = TRUE")
                    for rule in cur.fetchall():
                        val = float(peak.get(rule["metric_name"], 0.0))
                        if val >= float(rule["threshold"]):
                            cur.execute(
                                """
                                INSERT INTO alert_notifications (incident_id, rule_name, channel, delivery_mode, payload)
                                VALUES (%s, %s, %s, 'simulated', %s::jsonb)
                                """,
                                (
                                    inc["id"],
                                    rule["name"],
                                    rule["channel"],
                                    json.dumps({"severity": severity, "service": svc, "metric": rule["metric_name"], "value": val}),
                                ),
                            )
            conn.commit()

    return {
        "ingested": int(len(scored)),
        "anomalies": int(scored["is_anomaly"].sum()),
        "incidents_created": incidents_created,
    }


def simulate_incident_scenario(service_name: str, scenario: str, count: int = 15) -> dict[str, Any]:
    df = generate_synthetic_telemetry(service_name=service_name, scenario=scenario, count=count, seed=99)
    # Also emit realistic correlated structured logs for non-normal scenarios
    if scenario != "normal":
        log_map = {
            "cpu_saturation": ("ERROR", "Worker event loop blocked >450ms; CPU saturation 94%"),
            "memory_leak": ("CRITICAL", "Heap memory allocation approaching OOM threshold (1720MB)"),
            "db_latency_cascade": ("ERROR", "PostgreSQL connection pool timeout after 1000ms waiting for slot"),
            "http_5xx_burst": ("ERROR", "HTTP 503 upstream exception burst across checkout endpoints"),
        }
        level, msg = log_map.get(scenario, ("WARN", f"Anomalous scenario {scenario}"))
        with get_db_conn() as conn:
            with conn.cursor() as cur:
                for i in range(4):
                    cur.execute(
                        """
                        INSERT INTO log_entries (service_name, telemetry_source, level, trace_id, message, attributes)
                        VALUES (%s, 'simulated', %s, %s, %s, %s::jsonb)
                        """,
                        (
                            service_name,
                            level,
                            f"sim-trace-{scenario[:4]}-{i}",
                            msg,
                            json.dumps({"scenario": scenario, "simulated": True}),
                        ),
                    )
                conn.commit()

    return ingest_telemetry_batch(df.to_dict(orient="records"))


def run_and_store_ml_evaluation() -> dict[str, Any]:
    metrics = evaluate_ml_on_labeled_scenarios()
    with get_db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO ml_evaluations (
                    dataset_size, anomaly_count, if_precision, if_recall,
                    if_f1, if_pr_auc, if_roc_auc, zscore_f1, zscore_pr_auc, details
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                RETURNING *
                """,
                (
                    metrics["dataset_size"],
                    metrics["anomaly_count"],
                    metrics["if_precision"],
                    metrics["if_recall"],
                    metrics["if_f1"],
                    metrics["if_pr_auc"],
                    metrics["if_roc_auc"],
                    metrics["zscore_f1"],
                    metrics["zscore_pr_auc"],
                    json.dumps(metrics["details"]),
                ),
            )
            row = dict(cur.fetchone())
            conn.commit()
    return row
