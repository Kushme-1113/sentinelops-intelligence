CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS schema_migrations (
    version TEXT PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS telemetry_points (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    service_name TEXT NOT NULL,
    telemetry_source TEXT NOT NULL CHECK (telemetry_source IN ('real', 'simulated')),
    scenario_label TEXT NOT NULL DEFAULT 'normal',
    cpu_pct DOUBLE PRECISION NOT NULL,
    memory_mb DOUBLE PRECISION NOT NULL,
    latency_p99_ms DOUBLE PRECISION NOT NULL,
    throughput_rps DOUBLE PRECISION NOT NULL,
    error_rate DOUBLE PRECISION NOT NULL,
    anomaly_score DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    is_anomaly BOOLEAN NOT NULL DEFAULT FALSE,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_telemetry_svc_time ON telemetry_points (service_name, recorded_at DESC);
CREATE INDEX IF NOT EXISTS idx_telemetry_source ON telemetry_points (telemetry_source);

CREATE TABLE IF NOT EXISTS log_entries (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    service_name TEXT NOT NULL,
    telemetry_source TEXT NOT NULL CHECK (telemetry_source IN ('real', 'simulated')),
    level TEXT NOT NULL CHECK (level IN ('DEBUG', 'INFO', 'WARN', 'ERROR', 'CRITICAL')),
    trace_id TEXT NOT NULL DEFAULT '',
    message TEXT NOT NULL,
    attributes JSONB NOT NULL DEFAULT '{}'::jsonb,
    logged_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_logs_svc_level ON log_entries (service_name, level, logged_at DESC);

CREATE TABLE IF NOT EXISTS alert_rules (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL UNIQUE,
    service_name TEXT NOT NULL DEFAULT '*',
    metric_name TEXT NOT NULL,
    threshold DOUBLE PRECISION NOT NULL,
    severity TEXT NOT NULL CHECK (severity IN ('SEV1', 'SEV2', 'SEV3', 'SEV4')),
    channel TEXT NOT NULL DEFAULT 'slack:#sre-alerts',
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS incidents (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    service_name TEXT NOT NULL,
    telemetry_source TEXT NOT NULL CHECK (telemetry_source IN ('real', 'simulated')),
    title TEXT NOT NULL,
    severity TEXT NOT NULL CHECK (severity IN ('SEV1', 'SEV2', 'SEV3', 'SEV4')),
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'acknowledged', 'remediated', 'resolved')),
    anomaly_score DOUBLE PRECISION NOT NULL,
    evidence JSONB NOT NULL DEFAULT '{}'::jsonb,
    ai_summary TEXT NOT NULL,
    root_cause_hypotheses JSONB NOT NULL DEFAULT '[]'::jsonb,
    recommended_action TEXT NOT NULL,
    remediation_approved_by TEXT,
    remediation_result TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS alert_notifications (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    incident_id UUID REFERENCES incidents(id) ON DELETE CASCADE,
    rule_name TEXT NOT NULL,
    channel TEXT NOT NULL,
    delivery_mode TEXT NOT NULL DEFAULT 'simulated',
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    sent_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS ml_evaluations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    dataset_size INTEGER NOT NULL,
    anomaly_count INTEGER NOT NULL,
    if_precision DOUBLE PRECISION NOT NULL,
    if_recall DOUBLE PRECISION NOT NULL,
    if_f1 DOUBLE PRECISION NOT NULL,
    if_pr_auc DOUBLE PRECISION NOT NULL,
    if_roc_auc DOUBLE PRECISION NOT NULL,
    zscore_f1 DOUBLE PRECISION NOT NULL,
    zscore_pr_auc DOUBLE PRECISION NOT NULL,
    details JSONB NOT NULL DEFAULT '{}'::jsonb,
    evaluated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
