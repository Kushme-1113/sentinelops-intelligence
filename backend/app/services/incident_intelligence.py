import json
from typing import Any

from app.core.config import get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)


def classify_severity(metrics: dict[str, Any], anomaly_score: float) -> str:
    err = float(metrics.get("error_rate", 0.0))
    lat = float(metrics.get("latency_p99_ms", 0.0))
    cpu = float(metrics.get("cpu_pct", 0.0))
    mem = float(metrics.get("memory_mb", 0.0))

    if err >= 0.15 or lat >= 1000.0 or (cpu >= 92.0 and err >= 0.03):
        return "SEV1"
    if err >= 0.05 or lat >= 350.0 or cpu >= 85.0 or mem >= 1500.0 or anomaly_score >= 0.68:
        return "SEV2"
    if err >= 0.02 or lat >= 200.0 or anomaly_score >= 0.55:
        return "SEV3"
    return "SEV4"


def analyze_root_causes(
    *,
    service_name: str,
    metrics: dict[str, Any],
    recent_error_logs: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], str, str]:
    cpu = float(metrics.get("cpu_pct", 0.0))
    mem = float(metrics.get("memory_mb", 0.0))
    lat = float(metrics.get("latency_p99_ms", 0.0))
    err = float(metrics.get("error_rate", 0.0))
    rps = float(metrics.get("throughput_rps", 0.0))

    log_msgs = " ".join(str(log_entry.get("message", "")) for log_entry in recent_error_logs).lower()
    err_log_count = len(recent_error_logs)
    hypotheses: list[dict[str, Any]] = []

    if lat >= 350.0 or "timeout" in log_msgs or "connection pool" in log_msgs:
        hypotheses.append(
            {
                "cause": "Downstream database / connection-pool saturation causing tail-latency cascade",
                "confidence": 0.88 if lat >= 700.0 else 0.74,
                "evidence": f"Observed latency_p99={lat:.1f}ms, error_rate={err*100:.2f}%, correlated_error_logs={err_log_count}",
            }
        )
    if cpu >= 85.0:
        hypotheses.append(
            {
                "cause": "Compute thread saturation / hot request loop",
                "confidence": 0.86,
                "evidence": f"CPU utilization reached {cpu:.1f}% at throughput={rps:.1f} RPS",
            }
        )
    if mem >= 1400.0 or "oom" in log_msgs or "heap" in log_msgs:
        hypotheses.append(
            {
                "cause": "Unbounded memory growth / cache or buffer retention leak",
                "confidence": 0.84,
                "evidence": f"Resident memory climbed to {mem:.0f} MB with p99={lat:.1f}ms",
            }
        )
    if err >= 0.10 or "5xx" in log_msgs or "exception" in log_msgs:
        hypotheses.append(
            {
                "cause": "Faulty deployment or upstream dependency throwing HTTP 5xx burst",
                "confidence": 0.82,
                "evidence": f"Error rate spiked to {err*100:.2f}% across {err_log_count} structured error logs",
            }
        )

    if not hypotheses:
        hypotheses.append(
            {
                "cause": "Multivariate deviation from baseline telemetry distribution",
                "confidence": 0.62,
                "evidence": f"CPU={cpu:.1f}%, Mem={mem:.0f}MB, p99={lat:.1f}ms, Err={err*100:.2f}%",
            }
        )

    hypotheses.sort(key=lambda h: h["confidence"], reverse=True)
    top_cause = hypotheses[0]["cause"].lower()
    if "database" in top_cause or "connection-pool" in top_cause:
        remediation = "Increase DB pool max connections and enable read-replica circuit breaker"
    elif "memory" in top_cause:
        remediation = "Capture heap profile, cap in-memory LRU cache, and trigger rolling pod restart"
    elif "5xx" in top_cause or "deployment" in top_cause:
        remediation = "Halt canary rollout and roll back latest deployment revision"
    else:
        remediation = "Scale horizontal worker replicas (+2) and apply rate-limit shedding"

    title = f"[{service_name}] {hypotheses[0]['cause'][:85]}"
    return hypotheses, remediation, title


def generate_ai_incident_summary(
    *,
    service_name: str,
    telemetry_source: str,
    severity: str,
    metrics: dict[str, Any],
    hypotheses: list[dict[str, Any]],
    recent_error_logs: list[dict[str, Any]],
) -> str:
    settings = get_settings()
    if settings.llm_provider.lower() == "gemini" and settings.gemini_api_key:
        try:
            from google import genai

            client = genai.Client(api_key=settings.gemini_api_key)
            prompt = (
                "Summarize this production incident concisely in 3 sentences using ONLY the exact telemetry numbers "
                "and hypotheses provided. Clearly note whether telemetry_source is real or simulated.\n"
                f"Data: {json.dumps({'service': service_name, 'telemetry_source': telemetry_source, 'severity': severity, 'metrics': metrics, 'hypotheses': hypotheses, 'error_log_samples': recent_error_logs[:3]})}"
            )
            interaction = client.interactions.create(model=settings.gemini_model, input=prompt, store=False)
            if interaction.output_text:
                return interaction.output_text.strip()
        except Exception as exc:
            logger.warning("Gemini summary failed, using deterministic telemetry summary: %s", exc)

    top = hypotheses[0]
    return (
        f"[{severity} | source={telemetry_source.upper()}] Service `{service_name}` exhibited anomalous telemetry: "
        f"CPU={float(metrics.get('cpu_pct', 0)):.1f}%, Memory={float(metrics.get('memory_mb', 0)):.0f} MB, "
        f"P99 Latency={float(metrics.get('latency_p99_ms', 0)):.1f} ms, Error Rate={float(metrics.get('error_rate', 0))*100:.2f}%, "
        f"Throughput={float(metrics.get('throughput_rps', 0)):.1f} RPS ({len(recent_error_logs)} correlated error logs). "
        f"Primary hypothesis ({int(top['confidence']*100)}% confidence): {top['cause']}."
    )
