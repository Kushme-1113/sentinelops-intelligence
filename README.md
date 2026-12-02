# SentinelOps — AI-Powered Application Observability & Incident Intelligence Platform

SentinelOps is an application observability and incident intelligence platform combining **FastAPI** telemetry collection, **Prometheus + Grafana** monitoring, **Scikit-learn IsolationForest** multivariate anomaly detection, **centralized structured log analysis**, **evidence-based root-cause analysis**, **AI incident summarization**, **human-approved remediations**, and a standalone-capable **Streamlit** public demo.

> **Live Demo Status:** Pending Streamlit Community Cloud authorization (see [Deployment Instructions](#deployment-instructions) — runs cleanly in standalone mode without privileged Docker/host access).
> **Repository:** [https://github.com/Kushme-1113/sentinelops-intelligence](https://github.com/Kushme-1113/sentinelops-intelligence)

---

## Problem Statement

Modern microservice teams face alert fatigue from brittle static thresholds, disconnected metrics/logs, and slow manual incident triage. SentinelOps ingests real and synthetic telemetry, detects multivariate anomalies with `IsolationForest`, correlates structured error logs, explains likely root causes using observed metrics, and stages human-approved remediations while clearly tagging `real` vs `simulated` telemetry provenance.

---

## Key Features

- **Instrumented Demo Microservice (`demo_services/demo_app.py`):** Exposes `/metrics` (Prometheus `Counter`, `Gauge`, `Histogram`), `/work`, `/fault/{mode}`, and `/telemetry/snapshot`.
- **Telemetry Provenance Separation:** Every metric point, log entry, and incident strictly tags `telemetry_source = "real" | "simulated"`.
- **ML Anomaly Detection (`IsolationForest` + Z-Score):** `StandardScaler` + `IsolationForest` trained over CPU, memory, P99 latency, throughput, and error rate, paired with a `z >= 3.5` spike guard.
- **Incident Intelligence & Severity Classification:** Classifies `SEV1`–`SEV4`, ranks evidence-based root-cause hypotheses from correlated metrics + `ERROR`/`CRITICAL` logs, and synthesizes summaries via `google-genai` (`gemini-4-hydrogen`) or deterministic offline telemetry synthesis.
- **Human-Approved Remediations:** Transitions `open -> acknowledged | remediated | resolved` under `SELECT ... FOR UPDATE` with operator attribution.
- **Prometheus & Grafana Provisioning:** Ready-to-run `monitoring/prometheus.yml` and provisioned Grafana dashboard (`sentinelops-overview.json`).
- **Dual-Mode Streamlit Public Demo:** Connects to FastAPI + PostgreSQL when `SENTINELOPS_API_URL` is configured, or runs completely standalone on Streamlit Community Cloud without privileged infrastructure.

---

## Technology Stack

| Layer | Technologies |
| :--- | :--- |
| **Frontend / Demo UI** | Streamlit, Plotly |
| **Backend & Demo Service** | Python 3.11+, FastAPI, Uvicorn, `prometheus-client`, `google-genai` |
| **ML & Data** | Scikit-learn (`IsolationForest`, `StandardScaler`), Pandas, NumPy |
| **Storage & Monitoring** | PostgreSQL 16 (`psycopg`), Prometheus, Grafana |
| **CI & Quality** | Docker Compose, GitHub Actions, Pytest, Ruff |

---

## Architecture Diagram

```mermaid
flowchart LR
    DS[Demo Microservice :8010] -->|/metrics| PROM[Prometheus :9090]
    DS -->|/telemetry/snapshot| API[FastAPI Collector :8005]
    SIM[Synthetic Simulator] -->|source=simulated| API
    API -->|IsolationForest Scoring| ML[Scikit-learn ML Engine]
    API --> PG[(PostgreSQL 16)]
    API -->|/metrics| PROM
    PROM --> GRAF[Grafana :3030]
    ST[Streamlit UI :8501] -->|REST or Standalone| API
```

## Database ER Diagram

```mermaid
erDiagram
    TELEMETRY_POINTS {
        uuid id PK
        text service_name
        text telemetry_source
        double anomaly_score
        boolean is_anomaly
    }
    LOG_ENTRIES {
        uuid id PK
        text service_name
        text telemetry_source
        text level
        text trace_id
        text message
    }
    INCIDENTS ||--o{ ALERT_NOTIFICATIONS : triggers
    ALERT_RULES {
        uuid id PK
        text name
        text metric_name
        double threshold
        text severity
    }
```

---

## Screenshots (Actual Working Application)

| Service Health & IsolationForest Anomalies | Incidents & Human-Approved Remediation |
| :---: | :---: |
| ![Service Health](docs/screenshots/01-service-health-ml.png) | ![Incidents](docs/screenshots/02-incidents-remediation.png) |

| Centralized Structured Logs & Alert Simulation | ML Benchmark Evaluation |
| :---: | :---: |
| ![Logs Alerts](docs/screenshots/03-logs-alerts.png) | ![ML Benchmark](docs/screenshots/04-ml-benchmark.png) |

| Mobile Responsive Streamlit Demo (390px) |
| :---: |
| ![Mobile](docs/screenshots/05-mobile-streamlit.png) |

---

## Local Setup Instructions

```bash
git clone https://github.com/Kushme-1113/sentinelops-intelligence.git
cd sentinelops-intelligence
cp .env.example .env

# Option 1: Full Docker stack (Postgres, Demo Service, Backend, Prometheus, Grafana, Streamlit)
docker compose up --build

# Option 2: Standalone Streamlit public demo (no Postgres or Docker needed)
uv venv .venv && uv pip install --python .venv/bin/python -e ".[dev]"
.venv/bin/streamlit run streamlit_app/dashboard.py
```

---

## Environment Variables

| Variable | Description | Default / Example |
| :--- | :--- | :--- |
| `DATABASE_URL` | PostgreSQL DSN | `postgresql://sentinel:sentinel_dev_password@localhost:5432/sentinelops` |
| `DEMO_SERVICE_URL` | Instrumented demo service URL | `http://localhost:8010` |
| `SENTINELOPS_API_URL` | FastAPI backend URL for Streamlit (leave empty for standalone mode) | Empty |
| `LLM_PROVIDER` | `local` or `gemini` | `local` |
| `GEMINI_API_KEY` | Optional Google GenAI key | Empty |
| `GEMINI_MODEL` | Gemini model ID | `gemini-4-hydrogen` |

---

## API Documentation

FastAPI OpenAPI 3.1 docs are served at `/docs`:
- `GET /health`, `GET /metrics`
- `GET /api/telemetry`, `POST /api/telemetry/ingest`, `POST /api/telemetry/scrape-demo`, `POST /api/telemetry/simulate`
- `GET /api/telemetry/logs`, `POST /api/telemetry/logs`
- `POST /api/telemetry/ml-evaluate`, `GET /api/telemetry/ml-evaluations`
- `GET /api/incidents`, `POST /api/incidents/{id}/remediate`, `GET/POST /api/incidents/alerts/rules`

---

## Testing & Measured ML Evaluation Results

- **Ruff Lint (`ruff check backend demo_services streamlit_app`)**: 0 errors.
- **Pytest Suite (`pytest -v`)**: **4 / 4 passed** in 1.51s (0 warnings) covering ML evaluation assertions, simulated `http_5xx_burst` incident creation + human remediation approval, `real` vs `simulated` telemetry provenance + structured log queries, and Prometheus `/metrics` + alert notifications.
- **Labeled Synthetic Scenario Benchmark (`n=280` samples: 180 normal, 25 each across `cpu_saturation`, `memory_leak`, `db_latency_cascade`, `http_5xx_burst`)**:
  - `IsolationForest` Precision: **0.9009** | Recall: **1.0000** | F1: **0.9479**
  - `IsolationForest` PR-AUC: **1.0000** | ROC-AUC: **1.0000**
  - Rolling `Z-score` Baseline F1: **0.9852** | PR-AUC: **1.0000**
  - Per-scenario accuracy/recall: `normal=93.89%`, `cpu_saturation=100%`, `memory_leak=100%`, `db_latency_cascade=100%`, `http_5xx_burst=100%`
- **Live Demo Scrape Verification**: Injected `/fault/latency` on `demo_services/demo_app.py` and scraped via `POST /api/telemetry/scrape-demo`, recording `telemetry_source: "real"`, `latency_p99_ms: 680.0`, and automatically raising a `SEV2` incident.

---

## Deployment Instructions

- **Streamlit Community Cloud**: Point app entrypoint to `streamlit_app/dashboard.py` using root `requirements.txt`. Because `SENTINELOPS_API_URL` is unset by default, the public demo runs cleanly in standalone mode without privileged Docker/Prometheus access.
- **Backend + Monitoring**: Deploy `backend/Dockerfile` on Render with PostgreSQL, or run `docker compose up` locally for Prometheus (`:9090`) and Grafana (`:3030`).

---

## Security Considerations, Limitations & Future Improvements

- **Security**: Chaos `/fault/{mode}` endpoints are strictly scoped to the isolated `demo_services` container; operator remediation requires explicit attribution (`remediation_approved_by`) under `FOR UPDATE` row locking.
- **Limitations & Future Work**: Synthetic Gaussian/drift scenarios validate the pipeline deterministically; real production workloads require per-service seasonal baseline retraining and authenticated RBAC on incident remediation endpoints.
- **Guides**: See [INTERVIEW_GUIDE.md](INTERVIEW_GUIDE.md) and [LEARNING_CHECKLIST.md](LEARNING_CHECKLIST.md).
- **License**: [MIT](LICENSE)
