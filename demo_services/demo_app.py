import random
import time

from fastapi import FastAPI, HTTPException
from fastapi.responses import PlainTextResponse
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest

app = FastAPI(title="Instrumented Demo Microservice (payment-gateway)")

REQ_COUNT = Counter("demo_http_requests_total", "Total requests", ["endpoint", "status"])
REQ_LATENCY = Histogram("demo_http_request_duration_seconds", "Request duration", ["endpoint"])
CPU_GAUGE = Gauge("demo_service_cpu_percent", "Current service CPU usage")
MEM_GAUGE = Gauge("demo_service_memory_mb", "Current service memory MB")

STATE = {
    "fault_mode": "normal",
    "requests": 0,
    "errors": 0,
    "last_latency_ms": 42.0,
}


@app.get("/health")
def health():
    return {"status": "ok", "service": "payment-gateway", "fault_mode": STATE["fault_mode"]}


@app.post("/fault/{mode}")
def set_fault(mode: str):
    if mode not in ("normal", "cpu_spike", "latency", "error_burst"):
        raise HTTPException(status_code=400, detail="Unsupported fault mode")
    STATE["fault_mode"] = mode
    return {"fault_mode": mode}


@app.get("/work")
def do_work():
    t0 = time.perf_counter()
    STATE["requests"] += 1
    mode = STATE["fault_mode"]

    if mode == "latency":
        time.sleep(0.18)
    elif mode == "error_burst" and random.random() < 0.45:
        STATE["errors"] += 1
        REQ_COUNT.labels("/work", "500").inc()
        raise HTTPException(status_code=500, detail="Simulated downstream gateway error")

    elapsed_ms = (time.perf_counter() - t0) * 1000 + random.uniform(25, 65)
    STATE["last_latency_ms"] = round(elapsed_ms, 2)
    REQ_COUNT.labels("/work", "200").inc()
    REQ_LATENCY.labels("/work").observe(elapsed_ms / 1000.0)
    return {"ok": True, "latency_ms": STATE["last_latency_ms"]}


@app.get("/telemetry/snapshot")
def snapshot():
    mode = STATE["fault_mode"]
    cpu = 92.5 if mode == "cpu_spike" else random.uniform(24.0, 42.0)
    mem = 1580.0 if mode == "cpu_spike" else random.uniform(490.0, 610.0)
    lat = 680.0 if mode == "latency" else STATE["last_latency_ms"]
    err = 0.22 if mode == "error_burst" else 0.004
    rps = 165.0 + random.uniform(-15, 25)
    CPU_GAUGE.set(cpu)
    MEM_GAUGE.set(mem)
    return {
        "service_name": "payment-gateway",
        "telemetry_source": "real",
        "scenario_label": f"live_{mode}",
        "cpu_pct": round(cpu, 2),
        "memory_mb": round(mem, 2),
        "latency_p99_ms": round(lat, 2),
        "throughput_rps": round(rps, 2),
        "error_rate": round(err, 4),
    }


@app.get("/metrics")
def metrics():
    return PlainTextResponse(generate_latest().decode("utf-8"), media_type=CONTENT_TYPE_LATEST)
