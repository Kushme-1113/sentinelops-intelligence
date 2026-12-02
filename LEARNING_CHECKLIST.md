# SentinelOps — Hands-On Learning Checklist

- [ ] Inspect `backend/app/services/ml_engine.py` and trace how `StandardScaler` + `IsolationForest` score the 5 telemetry features.
- [ ] Run `pytest -v` and verify the ML evaluation metrics (`F1`, `PR-AUC`, `ROC-AUC` vs `Z-score` baseline).
- [ ] Start the full stack with `docker compose up --build` and open Prometheus (`:9090`), Grafana (`:3030`), FastAPI docs (`:8005/docs`), and Streamlit (`:8501`).
- [ ] Trigger `/fault/latency` on `demo-service:8010`, call `POST /api/telemetry/scrape-demo`, and verify `telemetry_source: "real"` appears distinctly alongside `"simulated"` points.
- [ ] Inject `db_latency_cascade` in the Streamlit sidebar, inspect the ranked root-cause hypotheses, and click **Approve & Execute Remediation**.
