# SentinelOps — Engineering, ML & Observability Interview Guide

This guide explains the telemetry pipeline, IsolationForest ML anomaly engine, incident intelligence & root-cause ranking, Prometheus/Grafana monitoring architecture, trade-offs, and 26 technical interview questions with answers grounded in `sentinelops-intelligence`.

---

## 1. Architecture & Request Lifecycle

### Core Modules
- **Instrumented Demo Service (`demo_services/demo_app.py`)**: FastAPI microservice exposing Prometheus metrics (`/metrics`), `/work` traffic handler, `/fault/{mode}` controllable chaos injection (`cpu_spike`, `latency`, `error_burst`), and `/telemetry/snapshot`.
- **Telemetry Ingestion & Provenance (`backend/app/services/telemetry_service.py`)**: Scores incoming telemetry batches with `score_telemetry`, writes `telemetry_points` tagged explicitly with `telemetry_source = 'real' | 'simulated'`, updates Prometheus counters/gauges, and triggers incident + alert creation when anomalies occur.
- **ML Anomaly Detection Engine (`backend/app/services/ml_engine.py`)**: Fits `StandardScaler` + `IsolationForest` (`n_estimators=150`, `contamination=0.03`) over 5 multivariate telemetry features (`cpu_pct`, `memory_mb`, `latency_p99_ms`, `throughput_rps`, `error_rate`) and evaluates against a rolling Z-score baseline on 280 labeled synthetic samples across 5 scenarios.
- **Incident Intelligence (`backend/app/services/incident_intelligence.py`)**: Classifies severity (`SEV1`–`SEV4`), correlates recent `ERROR`/`CRITICAL` logs with anomalous metric dimensions to rank evidence-based root-cause hypotheses, generates a grounded AI summary (`gemini-4-hydrogen` or deterministic telemetry synthesis), and recommends human-approved remediations.
- **Standalone Public Demo (`streamlit_app/dashboard.py`)**: Runs against FastAPI + PostgreSQL when `SENTINELOPS_API_URL` is available, or seamlessly in self-contained standalone mode on Streamlit Community Cloud with zero privileged Docker/host access.

---

## 2. Architectural Trade-Offs

- **Multivariate `IsolationForest` + Z-Score Hybrid vs. Thresholds Only**:
  - *Choice*: Multivariate `IsolationForest` combined with a `z >= 3.5` extreme-spike guard.
  - *Why*: Static thresholds miss correlated multivariate drifts (e.g., moderate CPU + rising memory + dropping throughput during a memory leak), while Z-score catches single-metric extreme spikes instantaneously.
- **Explicit `telemetry_source` Provenance Column (`real` vs `simulated`)**:
  - *Choice*: Non-null CHECK-constrained `telemetry_source` column propagated across `telemetry_points`, `log_entries`, `incidents`, and Prometheus labels.
  - *Why*: Prevents synthetic chaos simulations from ever being misread as real production outages in dashboards or postmortems.
- **Dual-Mode Streamlit App (API-Backed vs Standalone)**:
  - *Choice*: Share the exact Python `ml_engine` and `incident_intelligence` modules across FastAPI and Streamlit.
  - *Why*: Local developers get full PostgreSQL + Prometheus + Grafana observability via Docker Compose, while public Streamlit Cloud visitors get a working interactive ML & incident demo without requiring privileged host access or paid databases.

---

## 3. 26 Technical Interview Questions & Answers

1. **Q: Why use Isolation Forest for application telemetry anomaly detection?**
   A: Telemetry anomalies are rare, unlabeled in real time, and span multiple correlated dimensions (`cpu_pct`, `memory_mb`, `latency_p99_ms`, `throughput_rps`, `error_rate`). Isolation Forest isolates anomalies via random feature splits in `O(n log n)` training and `O(trees * height)` inference without requiring labeled failure data at training time.
2. **Q: Why standardize features with `StandardScaler` before Isolation Forest?**
   A: Although tree splits are scale-invariant per feature, standardizing keeps feature distributions consistent with our Z-score baseline (`(X - mean) / std`) and ensures clean interpretability across features spanning `0.004` (`error_rate`) to `1680` (`memory_mb`).
3. **Q: Why evaluate with PR-AUC alongside ROC-AUC on anomaly datasets?**
   A: Anomaly detection is class-imbalanced (`100` anomalies vs `180` normal points here, and even more skewed in production). ROC-AUC can appear optimistic when negatives dominate, whereas Precision-Recall AUC focuses directly on positive anomaly detection precision and recall.
4. **Q: How does SentinelOps classify incident severity (`SEV1`–`SEV4`)?**
   A: `classify_severity` evaluates observed `error_rate`, `latency_p99_ms`, `cpu_pct`, `memory_mb`, and `anomaly_score` deterministically (e.g., `error_rate >= 15%` or `latency_p99 >= 1000ms` triggers `SEV1`).
5. **Q: How does evidence-based root-cause analysis avoid hallucinated explanations?**
   A: `analyze_root_causes` pairs quantitative metric thresholds with keyword/count correlation over actual `ERROR`/`WARN` rows in `log_entries`, attaching concrete `evidence` strings (exact latency, CPU %, and log count) to every ranked hypothesis.
6. **Q: Why require human approval before executing remediations?**
   A: Automated actions like pod restarts, canary rollbacks, or rate shedding carry blast-radius risk; `POST /api/incidents/{id}/remediate` records `remediation_approved_by` and transitions `open -> remediated` only after explicit operator action.
7. **Q: How do you prevent synthetic incident simulator data from polluting real service metrics?**
   A: Every table (`telemetry_points`, `log_entries`, `incidents`) and Prometheus label enforces `telemetry_source IN ('real', 'simulated')`, and API endpoints + Streamlit charts visibly separate and filter both sources.
8. **Q: Explain Prometheus pull scraping vs push ingestion in SentinelOps.**
   A: Both `demo-service:8010/metrics` and `backend:8005/metrics` expose Prometheus text format (`Counter`, `Gauge`, `Histogram`) scraped every 10s by `monitoring/prometheus.yml`, while `/api/telemetry/ingest` accepts push batches for ML scoring and PostgreSQL incident persistence.
9. **Q: Why use a Prometheus `Histogram` (`demo_http_request_duration_seconds`) instead of only averaging latency?**
   A: Averages hide tail latency spikes. Histograms allow PromQL `histogram_quantile(0.99, ...)` across multiple instances cleanly, unlike pre-aggregated client percentiles.
10. **Q: How does Grafana connect to Prometheus automatically in `docker-compose.yml`?**
    A: Mounting `monitoring/grafana/provisioning/datasources/datasource.yml` and `dashboards/dashboards.yml` provisions the Prometheus datasource and `sentinelops-overview.json` dashboard declaratively on startup.
11. **Q: What happens in `generate_synthetic_telemetry` for `memory_leak` vs `cpu_saturation`?**
    A: `cpu_saturation` draws from elevated CPU (`mean=93%`) and depressed throughput (`95 RPS`), whereas `memory_leak` adds progressive linear heap drift (`+14 MB` per step) to test drift detection.
12. **Q: Why pair `IsolationForest` with a `zscore_max >= 3.5` guard in `score_telemetry`?**
    A: Tree-based `IsolationForest` can saturate at boundary regions if `contamination` is low; adding `max_z >= 3.5` ensures an extreme single-axis spike (e.g., 50x latency jump) is never missed.
13. **Q: How does AI incident summarization stay grounded when Gemini API is enabled?**
    A: `generate_ai_incident_summary` passes the exact JSON snapshot of observed metrics, top hypotheses, and up to 3 correlated error logs, instructing the model to cite only provided figures—and falls back to deterministic formatting offline.
14. **Q: Why does `remediate_incident` use `SELECT ... FOR UPDATE`?**
    A: Prevents two on-call engineers from concurrently triggering conflicting remediation decisions on the same incident row.
15. **Q: How are alert notifications simulated and audited?**
    A: Matching `alert_rules` insert rows into `alert_notifications` with `delivery_mode='simulated'`, target channel (`slack:#sre-alerts`, `pagerduty:primary-oncall`), and exact triggering metric value.
16. **Q: How does the Streamlit public demo work without Docker, Prometheus, or PostgreSQL?**
    A: `_api_available()` probes `SENTINELOPS_API_URL/health`; when absent, `_init_standalone_state()` runs the exact same `ml_engine` and `incident_intelligence` Python modules inside `st.session_state`.
17. **Q: Why store telemetry in PostgreSQL with composite `(service_name, recorded_at DESC)` index?**
    A: Time-ordered slice queries per service hit an index scan rather than sequential scans; for multi-billion row production scale, partitioning by day or using TimescaleDB hypertables would be the next step.
18. **Q: What happens if a new microservice emits different baseline CPU/throughput levels?**
    A: In production, `fit_baseline_detector` should be fit per `service_name` (per-service `AnomalyDetectorBundle`) rather than a single global baseline so high-throughput gateways and batch workers aren't compared on the same scale.
19. **Q: How do you test the ML pipeline deterministically in CI?**
    A: Using fixed NumPy/Scikit-learn `random_state` seeds (`seed=7` training, `seed=101` evaluation) so `test_ml_anomaly_evaluation_benchmark` asserts exact reproducibility (`F1 >= 0.85`, `PR-AUC >= 0.90`, `ROC-AUC >= 0.90`).
20. **Q: How do structured JSON logs help incident triage?**
    A: Every log carries `service_name`, `level`, `trace_id`, `telemetry_source`, and `attributes` JSONB, letting operators filter `ERROR` bursts by keyword or trace ID during an active outage.
21. **Q: What is the trade-off of `contamination=0.03` in `IsolationForest`?**
    A: Lower `contamination` minimizes false-positive alert fatigue on noisy production services, while higher values increase recall at the cost of noisier alerts.
22. **Q: How could you reduce alert storms during a cascading outage?**
    A: Group anomalies per `(service_name, telemetry_source)` batch (already done in `ingest_telemetry_batch`) and add a cooldown deduplication window on open incidents for the same service.
23. **Q: Why separate `demo_services/demo_app.py` from `backend/app/main.py`?**
    A: Mirrors real microservice observability: the monitored service exposes standard `/metrics` and `/telemetry/snapshot` independently of the central observability collector.
24. **Q: How do you ensure `telemetry_points` inserts don't become a bottleneck under high ingestion rates?**
    A: Batch ingestion (`POST /api/telemetry/ingest`) scores the whole DataFrame in one vectorized Scikit-learn call; for higher throughput, buffering into Kafka/Redis Streams + `COPY` bulk inserts would scale further.
25. **Q: What security risks exist when exposing `/fault/{mode}` on a demo microservice?**
    A: Chaos/fault-injection endpoints must NEVER be exposed in production without strict internal network isolation or admin auth; in SentinelOps, `/fault/{mode}` lives solely on the isolated synthetic `demo_app.py` container.
26. **Q: What are the key limitations of synthetic evaluation benchmarks?**
    A: Synthetic Gaussian/drift scenarios validate pipeline behavior and relative detector ranking, but real production services exhibit diurnal traffic cycles and deployment step-changes that require rolling/seasonal baseline retraining.
