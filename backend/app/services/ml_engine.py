from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.metrics import average_precision_score, precision_recall_fscore_support, roc_auc_score
from sklearn.preprocessing import StandardScaler

FEATURE_COLS = ["cpu_pct", "memory_mb", "latency_p99_ms", "throughput_rps", "error_rate"]

SCENARIO_PROFILES: dict[str, dict[str, tuple[float, float]]] = {
    "normal": {
        "cpu_pct": (32.0, 6.0),
        "memory_mb": (540.0, 35.0),
        "latency_p99_ms": (65.0, 14.0),
        "throughput_rps": (180.0, 22.0),
        "error_rate": (0.004, 0.002),
    },
    "cpu_saturation": {
        "cpu_pct": (93.0, 4.0),
        "memory_mb": (710.0, 45.0),
        "latency_p99_ms": (340.0, 55.0),
        "throughput_rps": (95.0, 15.0),
        "error_rate": (0.035, 0.012),
    },
    "memory_leak": {
        "cpu_pct": (62.0, 8.0),
        "memory_mb": (1680.0, 140.0),
        "latency_p99_ms": (260.0, 40.0),
        "throughput_rps": (125.0, 18.0),
        "error_rate": (0.045, 0.015),
    },
    "db_latency_cascade": {
        "cpu_pct": (48.0, 7.0),
        "memory_mb": (640.0, 40.0),
        "latency_p99_ms": (1180.0, 180.0),
        "throughput_rps": (65.0, 12.0),
        "error_rate": (0.085, 0.025),
    },
    "http_5xx_burst": {
        "cpu_pct": (58.0, 9.0),
        "memory_mb": (690.0, 50.0),
        "latency_p99_ms": (420.0, 70.0),
        "throughput_rps": (240.0, 35.0),
        "error_rate": (0.24, 0.05),
    },
}


def generate_synthetic_telemetry(
    *,
    service_name: str = "checkout-api",
    scenario: str = "normal",
    count: int = 30,
    seed: int = 42,
) -> pd.DataFrame:
    if scenario not in SCENARIO_PROFILES:
        raise ValueError(f"Unknown scenario '{scenario}'. Valid: {list(SCENARIO_PROFILES)}")
    rng = np.random.default_rng(seed)
    prof = SCENARIO_PROFILES[scenario]
    rows: list[dict[str, Any]] = []
    now = datetime.now(timezone.utc)

    for idx in range(count):
        # For memory_leak, add upward drift to mirror realistic heap growth
        mem_drift = idx * 14.0 if scenario == "memory_leak" else 0.0
        rows.append(
            {
                "service_name": service_name,
                "telemetry_source": "simulated",
                "scenario_label": scenario,
                "is_true_anomaly": 0 if scenario == "normal" else 1,
                "cpu_pct": float(np.clip(rng.normal(*prof["cpu_pct"]), 1.0, 99.9)),
                "memory_mb": float(max(64.0, rng.normal(*prof["memory_mb"]) + mem_drift)),
                "latency_p99_ms": float(max(5.0, rng.normal(*prof["latency_p99_ms"]))),
                "throughput_rps": float(max(1.0, rng.normal(*prof["throughput_rps"]))),
                "error_rate": float(np.clip(rng.normal(*prof["error_rate"]), 0.0, 1.0)),
                "recorded_at": (now - timedelta(seconds=(count - idx) * 15)).isoformat(),
            }
        )
    return pd.DataFrame(rows)


@dataclass
class AnomalyDetectorBundle:
    scaler: StandardScaler
    model: IsolationForest
    baseline_means: np.ndarray
    baseline_stds: np.ndarray


def fit_baseline_detector(seed: int = 7) -> AnomalyDetectorBundle:
    train_df = generate_synthetic_telemetry(scenario="normal", count=320, seed=seed)
    X_train = train_df[FEATURE_COLS].to_numpy(dtype=float)
    scaler = StandardScaler()
    X_scaled = scaler.fit_transform(X_train)
    model = IsolationForest(
        n_estimators=150,
        contamination=0.03,
        random_state=seed,
    )
    model.fit(X_scaled)
    return AnomalyDetectorBundle(
        scaler=scaler,
        model=model,
        baseline_means=X_train.mean(axis=0),
        baseline_stds=np.maximum(X_train.std(axis=0), 1e-6),
    )


DEFAULT_DETECTOR = fit_baseline_detector()


def score_telemetry(df: pd.DataFrame, bundle: AnomalyDetectorBundle = DEFAULT_DETECTOR) -> pd.DataFrame:
    if df.empty:
        return df.copy()
    scored = df.copy()
    X = scored[FEATURE_COLS].to_numpy(dtype=float)
    X_scaled = bundle.scaler.transform(X)

    # Higher anomaly_score indicates stronger anomaly (negated decision_function)
    raw_decision = bundle.model.decision_function(X_scaled)
    if_pred = bundle.model.predict(X_scaled)  # -1 anomaly, 1 normal

    z_scores = np.abs((X - bundle.baseline_means) / bundle.baseline_stds)
    max_z = z_scores.max(axis=1)

    scored["anomaly_score"] = np.round(-raw_decision + 0.5, 4)
    scored["zscore_max"] = np.round(max_z, 3)
    scored["is_anomaly"] = (if_pred == -1) | (max_z >= 3.5)
    return scored


def evaluate_ml_on_labeled_scenarios(seed: int = 101) -> dict[str, Any]:
    frames = [
        generate_synthetic_telemetry(scenario="normal", count=180, seed=seed),
        generate_synthetic_telemetry(scenario="cpu_saturation", count=25, seed=seed + 1),
        generate_synthetic_telemetry(scenario="memory_leak", count=25, seed=seed + 2),
        generate_synthetic_telemetry(scenario="db_latency_cascade", count=25, seed=seed + 3),
        generate_synthetic_telemetry(scenario="http_5xx_burst", count=25, seed=seed + 4),
    ]
    eval_df = pd.concat(frames, ignore_index=True)
    y_true = eval_df["is_true_anomaly"].to_numpy(dtype=int)

    X = eval_df[FEATURE_COLS].to_numpy(dtype=float)
    X_scaled = DEFAULT_DETECTOR.scaler.transform(X)
    raw_decision = DEFAULT_DETECTOR.model.decision_function(X_scaled)
    if_scores = -raw_decision
    if_preds = (DEFAULT_DETECTOR.model.predict(X_scaled) == -1).astype(int)

    z_scores = np.abs((X - DEFAULT_DETECTOR.baseline_means) / DEFAULT_DETECTOR.baseline_stds).max(axis=1)
    z_preds = (z_scores >= 3.0).astype(int)

    if_prec, if_rec, if_f1, _ = precision_recall_fscore_support(y_true, if_preds, average="binary", zero_division=0)
    _, _, z_f1, _ = precision_recall_fscore_support(y_true, z_preds, average="binary", zero_division=0)

    per_scenario: dict[str, float] = {}
    for scen in SCENARIO_PROFILES:
        mask = eval_df["scenario_label"] == scen
        if scen == "normal":
            per_scenario[scen] = round(float((if_preds[mask] == 0).mean()), 4)
        else:
            per_scenario[scen] = round(float((if_preds[mask] == 1).mean()), 4)

    return {
        "dataset_size": int(len(eval_df)),
        "anomaly_count": int(y_true.sum()),
        "if_precision": round(float(if_prec), 4),
        "if_recall": round(float(if_rec), 4),
        "if_f1": round(float(if_f1), 4),
        "if_pr_auc": round(float(average_precision_score(y_true, if_scores)), 4),
        "if_roc_auc": round(float(roc_auc_score(y_true, if_scores)), 4),
        "zscore_f1": round(float(z_f1), 4),
        "zscore_pr_auc": round(float(average_precision_score(y_true, z_scores)), 4),
        "details": {"per_scenario_accuracy_or_recall": per_scenario},
    }
