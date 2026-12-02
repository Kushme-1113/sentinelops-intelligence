import json

from app.core.db import get_db_conn
from app.core.logging import configure_logging
from app.services.ml_engine import generate_synthetic_telemetry
from app.services.telemetry_service import (
    ingest_telemetry_batch,
    run_and_store_ml_evaluation,
    simulate_incident_scenario,
)

DEFAULT_RULES = [
    ("High CPU Saturation", "*", "cpu_pct", 85.0, "SEV2", "slack:#sre-alerts"),
    ("P99 Latency Cascade", "*", "latency_p99_ms", 400.0, "SEV1", "pagerduty:primary-oncall"),
    ("HTTP 5xx Error Spike", "*", "error_rate", 0.10, "SEV1", "slack:#eng-incidents"),
    ("Memory Leak Warning", "*", "memory_mb", 1450.0, "SEV2", "slack:#sre-alerts"),
]


def seed_initial_data() -> None:
    with get_db_conn() as conn:
        with conn.cursor() as cur:
            for name, svc, metric, thresh, sev, chan in DEFAULT_RULES:
                cur.execute(
                    """
                    INSERT INTO alert_rules (name, service_name, metric_name, threshold, severity, channel)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT (name) DO NOTHING
                    """,
                    (name, svc, metric, thresh, sev, chan),
                )

            cur.execute("SELECT COUNT(*)::int AS cnt FROM telemetry_points")
            if cur.fetchone()["cnt"] == 0:
                cur.execute(
                    """
                    INSERT INTO log_entries (service_name, telemetry_source, level, trace_id, message, attributes)
                    VALUES ('checkout-api', 'simulated', 'INFO', 'sim-boot-01', 'Baseline healthy traffic observed', %s::jsonb)
                    """,
                    (json.dumps({"simulated": True}),),
                )
            conn.commit()

    with get_db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*)::int AS cnt FROM telemetry_points")
            existing = cur.fetchone()["cnt"]
    if existing == 0:
        normal_df = generate_synthetic_telemetry(service_name="checkout-api", scenario="normal", count=25, seed=12)
        ingest_telemetry_batch(normal_df.to_dict(orient="records"))
        simulate_incident_scenario("checkout-api", "db_latency_cascade", count=8)
        run_and_store_ml_evaluation()


if __name__ == "__main__":
    configure_logging()
    seed_initial_data()
    print("SentinelOps seed complete.")
