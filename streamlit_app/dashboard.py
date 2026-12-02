import os
import sys
from pathlib import Path
from uuid import uuid4

import httpx
import pandas as pd
import plotly.express as px
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.incident_intelligence import (  # noqa: E402
    analyze_root_causes,
    classify_severity,
    generate_ai_incident_summary,
)
from app.services.ml_engine import (  # noqa: E402
    SCENARIO_PROFILES,
    evaluate_ml_on_labeled_scenarios,
    generate_synthetic_telemetry,
    score_telemetry,
)

st.set_page_config(
    page_title="SentinelOps — AI Observability & Incident Intelligence",
    layout="wide",
    initial_sidebar_state="expanded",
)

API_URL = os.getenv("SENTINELOPS_API_URL", "").strip().rstrip("/")


def _api_available() -> bool:
    if not API_URL:
        return False
    try:
        r = httpx.get(f"{API_URL}/health", timeout=1.5)
        return r.status_code == 200
    except Exception:
        return False


def _init_standalone_state() -> None:
    if "telemetry_df" not in st.session_state:
        base = generate_synthetic_telemetry(service_name="checkout-api", scenario="normal", count=30, seed=12)
        spike = generate_synthetic_telemetry(service_name="checkout-api", scenario="db_latency_cascade", count=8, seed=99)
        combined = pd.concat([base, spike], ignore_index=True)
        st.session_state["telemetry_df"] = score_telemetry(combined)

    if "logs" not in st.session_state:
        st.session_state["logs"] = [
            {
                "service_name": "checkout-api",
                "telemetry_source": "simulated",
                "level": "INFO",
                "trace_id": "sim-boot-001",
                "message": "Baseline HTTP traffic healthy (p99=62ms, err=0.3%)",
            },
            {
                "service_name": "checkout-api",
                "telemetry_source": "simulated",
                "level": "ERROR",
                "trace_id": "sim-db-409",
                "message": "PostgreSQL connection pool timeout after 1000ms waiting for slot",
            },
        ]

    if "incidents" not in st.session_state:
        st.session_state["incidents"] = []
        _create_incident_from_df(st.session_state["telemetry_df"].tail(8), "checkout-api", "simulated")

    if "alerts" not in st.session_state:
        st.session_state["alerts"] = [
            {
                "rule": "P99 Latency Cascade",
                "channel": "pagerduty:primary-oncall",
                "delivery_mode": "simulated",
                "detail": "latency_p99_ms > 400ms on checkout-api",
            }
        ]

    if "ml_eval" not in st.session_state:
        st.session_state["ml_eval"] = evaluate_ml_on_labeled_scenarios()


def _create_incident_from_df(df: pd.DataFrame, service_name: str, source: str) -> None:
    anom = df[df["is_anomaly"]]
    if anom.empty:
        return
    peak = anom.sort_values("anomaly_score", ascending=False).iloc[0].to_dict()
    sev = classify_severity(peak, float(peak["anomaly_score"]))
    err_logs = [entry for entry in st.session_state["logs"] if entry["level"] in ("ERROR", "CRITICAL", "WARN")]
    hyps, rem, title = analyze_root_causes(service_name=service_name, metrics=peak, recent_error_logs=err_logs)
    summary = generate_ai_incident_summary(
        service_name=service_name,
        telemetry_source=source,
        severity=sev,
        metrics=peak,
        hypotheses=hyps,
        recent_error_logs=err_logs,
    )
    st.session_state["incidents"].insert(
        0,
        {
            "id": str(uuid4())[:8],
            "service_name": service_name,
            "telemetry_source": source,
            "title": title,
            "severity": sev,
            "status": "open",
            "anomaly_score": float(peak["anomaly_score"]),
            "ai_summary": summary,
            "hypotheses": hyps,
            "recommended_action": rem,
            "approved_by": None,
        },
    )


USE_API = _api_available()
if not USE_API:
    _init_standalone_state()

st.title("SentinelOps — AI Observability & Incident Intelligence")
mode_badge = f"Connected to FastAPI Backend ({API_URL})" if USE_API else "Standalone Public Demo Mode (No Privileged Infra Required)"
st.caption(f"Execution Mode: **{mode_badge}** | Telemetry provenance (`real` vs `simulated`) is explicitly tagged on every record.")

with st.sidebar:
    st.header("Incident Simulator")
    sim_service = st.selectbox("Target Service", ["checkout-api", "payment-gateway", "auth-service"])
    sim_scenario = st.selectbox("Fault Scenario", [s for s in SCENARIO_PROFILES if s != "normal"])
    sim_count = st.slider("Samples", min_value=5, max_value=30, value=12)

    if st.button("Inject Synthetic Scenario", type="primary", use_container_width=True):
        if USE_API:
            httpx.post(
                f"{API_URL}/api/telemetry/simulate",
                json={"service_name": sim_service, "scenario": sim_scenario, "count": sim_count},
                timeout=10.0,
            )
        else:
            new_df = score_telemetry(
                generate_synthetic_telemetry(
                    service_name=sim_service,
                    scenario=sim_scenario,
                    count=sim_count,
                    seed=len(st.session_state["telemetry_df"]) + 7,
                )
            )
            st.session_state["telemetry_df"] = pd.concat(
                [st.session_state["telemetry_df"], new_df], ignore_index=True
            )
            st.session_state["logs"].insert(
                0,
                {
                    "service_name": sim_service,
                    "telemetry_source": "simulated",
                    "level": "ERROR" if sim_scenario != "memory_leak" else "CRITICAL",
                    "trace_id": f"sim-{str(uuid4())[:6]}",
                    "message": f"Simulated {sim_scenario} fault injected for {sim_service}",
                },
            )
            _create_incident_from_df(new_df, sim_service, "simulated")
            st.session_state["alerts"].insert(
                0,
                {
                    "rule": f"Alert:{sim_scenario}",
                    "channel": "slack:#sre-alerts",
                    "delivery_mode": "simulated",
                    "detail": f"Triggered for {sim_service} ({sim_count} simulated samples)",
                },
            )
        st.rerun()

    st.divider()
    st.markdown(
        "**Provenance Legend**\n"
        "- `simulated`: Synthetic scenario telemetry\n"
        "- `real`: Live scraped microservice `/telemetry/snapshot`"
    )

if USE_API:
    t_df = pd.DataFrame(httpx.get(f"{API_URL}/api/telemetry?limit=150", timeout=5.0).json()["points"])
    logs_data = httpx.get(f"{API_URL}/api/telemetry/logs", timeout=5.0).json()["logs"]
    incidents_data = httpx.get(f"{API_URL}/api/incidents", timeout=5.0).json()["incidents"]
    alerts_resp = httpx.get(f"{API_URL}/api/incidents/alerts/rules", timeout=5.0).json()
    eval_list = httpx.get(f"{API_URL}/api/telemetry/ml-evaluations", timeout=5.0).json()["evaluations"]
    eval_data = eval_list[0] if eval_list else evaluate_ml_on_labeled_scenarios()
else:
    t_df = st.session_state["telemetry_df"]
    logs_data = st.session_state["logs"]
    incidents_data = st.session_state["incidents"]
    alerts_resp = {"rules": [], "notifications": st.session_state["alerts"]}
    eval_data = st.session_state["ml_eval"]

tab1, tab2, tab3, tab4 = st.tabs(
    ["Service Health & ML Anomalies", "Incidents & Human Remediation", "Structured Logs & Alerts", "ML Benchmark Evaluation"]
)

with tab1:
    c1, c2, c3, c4 = st.columns(4)
    if not t_df.empty:
        latest = t_df.iloc[-1]
        c1.metric("Latest CPU %", f"{latest['cpu_pct']:.1f}%", f"Source: {latest['telemetry_source']}")
        c2.metric("Latest P99 Latency", f"{latest['latency_p99_ms']:.1f} ms")
        c3.metric("Error Rate", f"{latest['error_rate']*100:.2f}%")
        c4.metric("Anomalies Detected", int(t_df["is_anomaly"].sum()), f"of {len(t_df)} samples")

        fig_lat = px.line(
            t_df,
            x="recorded_at",
            y="latency_p99_ms",
            color="telemetry_source",
            markers=True,
            title="API P99 Latency (ms) — Real vs Simulated Telemetry",
        )
        st.plotly_chart(fig_lat, use_container_width=True)

        col_a, col_b = st.columns(2)
        with col_a:
            fig_cpu = px.line(t_df, x="recorded_at", y=["cpu_pct"], title="CPU Utilization (%)")
            st.plotly_chart(fig_cpu, use_container_width=True)
        with col_b:
            fig_anom = px.scatter(
                t_df,
                x="recorded_at",
                y="anomaly_score",
                color="is_anomaly",
                symbol="telemetry_source",
                title="IsolationForest Anomaly Scores",
            )
            st.plotly_chart(fig_anom, use_container_width=True)

with tab2:
    st.subheader(f"Active & Historical Incidents ({len(incidents_data)})")
    for inc in incidents_data:
        hyps = inc.get("root_cause_hypotheses", inc.get("hypotheses", []))
        with st.container(border=True):
            cols = st.columns([4, 1, 1])
            cols[0].markdown(f"### {inc['severity']} · {inc['title']}")
            cols[1].markdown(f"**Status:** `{inc['status']}`")
            cols[2].markdown(f"**Source:** `{inc['telemetry_source'].upper()}`")
            st.write(inc["ai_summary"])
            if hyps:
                st.markdown("**Evidence-Based Root-Cause Hypotheses:**")
                for h in hyps:
                    st.markdown(f"- **{int(h['confidence']*100)}%**: {h['cause']} — *{h['evidence']}*")
            st.info(f"**Recommended Remediation:** {inc['recommended_action']}")

            if inc["status"] == "open":
                btn1, btn2 = st.columns(2)
                if btn1.button("Approve & Execute Remediation", key=f"app-{inc['id']}"):
                    if USE_API:
                        httpx.post(
                            f"{API_URL}/api/incidents/{inc['id']}/remediate",
                            json={"approved_by": "sre-operator", "decision": "approve_and_execute"},
                            timeout=5.0,
                        )
                    else:
                        inc["status"] = "remediated"
                        inc["approved_by"] = "sre-operator"
                    st.rerun()
                if btn2.button("Acknowledge", key=f"ack-{inc['id']}"):
                    if USE_API:
                        httpx.post(
                            f"{API_URL}/api/incidents/{inc['id']}/remediate",
                            json={"approved_by": "sre-operator", "decision": "acknowledge"},
                            timeout=5.0,
                        )
                    else:
                        inc["status"] = "acknowledged"
                    st.rerun()

with tab3:
    st.subheader("Centralized Structured Log Search")
    lvl_filter = st.selectbox("Filter Log Level", ["ALL", "INFO", "WARN", "ERROR", "CRITICAL"])
    kw_filter = st.text_input("Search Log Message")
    logs_df = pd.DataFrame(logs_data)
    if not logs_df.empty:
        if lvl_filter != "ALL":
            logs_df = logs_df[logs_df["level"] == lvl_filter]
        if kw_filter.strip():
            logs_df = logs_df[logs_df["message"].str.contains(kw_filter.strip(), case=False, na=False)]
        st.dataframe(logs_df, use_container_width=True)

    st.subheader("Alert Notification Simulation Log")
    st.dataframe(pd.DataFrame(alerts_resp["notifications"]), use_container_width=True)

with tab4:
    st.subheader("IsolationForest vs Rolling Z-Score Evaluation (Labeled Synthetic Scenarios)")
    if st.button("Re-run Labeled ML Benchmark"):
        if USE_API:
            httpx.post(f"{API_URL}/api/telemetry/ml-evaluate", timeout=10.0)
        else:
            st.session_state["ml_eval"] = evaluate_ml_on_labeled_scenarios()
        st.rerun()

    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("Dataset Samples", eval_data["dataset_size"])
    m2.metric("IsolationForest F1", f"{eval_data['if_f1']:.4f}")
    m3.metric("IF PR-AUC", f"{eval_data['if_pr_auc']:.4f}")
    m4.metric("IF ROC-AUC", f"{eval_data['if_roc_auc']:.4f}")
    m5.metric("Z-Score Baseline F1", f"{eval_data['zscore_f1']:.4f}")

    st.json(eval_data.get("details", {}))
