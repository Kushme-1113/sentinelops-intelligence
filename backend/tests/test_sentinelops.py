import pytest
from app.core.db import close_pool
from app.db.migrate import run_migrations
from app.db.seed import seed_initial_data
from app.main import app
from app.services.ml_engine import evaluate_ml_on_labeled_scenarios
from fastapi.testclient import TestClient


@pytest.fixture(scope="session", autouse=True)
def setup_db():
    run_migrations()
    seed_initial_data()
    yield
    close_pool()


@pytest.fixture(scope="session")
def client() -> TestClient:
    with TestClient(app) as tc:
        yield tc


def test_ml_anomaly_evaluation_benchmark():
    metrics = evaluate_ml_on_labeled_scenarios()
    assert metrics["dataset_size"] == 280
    assert metrics["anomaly_count"] == 100
    assert metrics["if_f1"] >= 0.85
    assert metrics["if_pr_auc"] >= 0.90
    assert metrics["if_roc_auc"] >= 0.90


def test_simulate_incident_and_human_remediation(client):
    sim = client.post(
        "/api/telemetry/simulate",
        json={"service_name": "billing-api", "scenario": "http_5xx_burst", "count": 10},
    )
    assert sim.status_code == 200, sim.text
    body = sim.json()
    assert body["ingested"] == 10
    assert body["anomalies"] >= 5
    assert len(body["incidents_created"]) >= 1

    inc = body["incidents_created"][0]
    assert inc["telemetry_source"] == "simulated"
    assert inc["severity"] in ("SEV1", "SEV2")

    # Approve remediation
    rem = client.post(
        f"/api/incidents/{inc['id']}/remediate",
        json={"approved_by": "oncall-sre", "decision": "approve_and_execute"},
    )
    assert rem.status_code == 200
    assert rem.json()["incident"]["status"] == "remediated"
    assert rem.json()["incident"]["remediation_approved_by"] == "oncall-sre"


def test_real_vs_simulated_provenance_and_logs(client):
    # Ingest a real service point
    real_ingest = client.post(
        "/api/telemetry/ingest",
        json=[
            {
                "service_name": "payment-gateway",
                "telemetry_source": "real",
                "scenario_label": "live_normal",
                "cpu_pct": 31.2,
                "memory_mb": 520.0,
                "latency_p99_ms": 58.0,
                "throughput_rps": 190.0,
                "error_rate": 0.002,
            }
        ],
    )
    assert real_ingest.status_code == 200

    real_points = client.get("/api/telemetry?source=real").json()["points"]
    sim_points = client.get("/api/telemetry?source=simulated").json()["points"]
    assert all(p["telemetry_source"] == "real" for p in real_points)
    assert all(p["telemetry_source"] == "simulated" for p in sim_points)
    assert len(real_points) >= 1 and len(sim_points) >= 1

    # Structured log ingestion & query
    log_res = client.post(
        "/api/telemetry/logs",
        json={
            "service_name": "payment-gateway",
            "telemetry_source": "real",
            "level": "ERROR",
            "trace_id": "tr-real-901",
            "message": "Upstream bank timeout on UPI capture",
        },
    )
    assert log_res.status_code == 201
    filtered = client.get("/api/telemetry/logs?level=ERROR&search=UPI").json()["logs"]
    assert any("UPI capture" in row["message"] for row in filtered)


def test_prometheus_metrics_and_alert_rules(client):
    metrics_resp = client.get("/metrics")
    assert metrics_resp.status_code == 200
    assert "sentinelops_telemetry_points_total" in metrics_resp.text

    alerts_resp = client.get("/api/incidents/alerts/rules")
    assert alerts_resp.status_code == 200
    assert len(alerts_resp.json()["rules"]) >= 4
    assert len(alerts_resp.json()["notifications"]) >= 1
