"""
Live anomaly scoring for one server.

Changes in this version (Stage 1 reliability fixes):
1. Fetches only the newest INFERENCE_FETCH_ROWS rows instead of the whole history.
2. Freshness check: if the newest reading is older than STALE_AFTER_SECONDS the
   server is offline, so no verdict is given (status "stale").
3. Only a gap-free run of 20 readings is scored, never readings stitched across
   an agent restart (status "insufficient_data" until 20 contiguous readings exist).
4. The model cache reloads automatically when config.json changes, so a retrained
   model goes live without restarting the AI service.
5. Uses the server's own feature list from config.json. Models trained before this
   change (no "features" key) keep working with the original 9 features.

The response keeps the same fields as before. When no verdict can be given it
still includes "error", which NestJS already treats as "no score, no alert".
"""

import json
import os
import pickle
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import torch

import lstm_config as C
from model import LSTMAutoencoder

# serverId -> (config.json modification time, artifacts)
_model_cache: dict = {}


def load_server_artifacts(server_id: str, artifacts_dir: str | None = None):
    server_dir = os.path.join(artifacts_dir or C.ARTIFACTS_DIR, server_id)
    config_path = os.path.join(server_dir, "config.json")
    if not os.path.isfile(config_path):
        return None

    mtime = os.path.getmtime(config_path)
    cached = _model_cache.get(server_id)
    if cached and cached[0] == mtime:
        return cached[1]

    with open(config_path) as f:
        config = json.load(f)
    # Backward compatibility with models trained before per-server feature sets.
    features = config.get("features", list(C.FEATURE_COLUMNS))
    skewed = config.get("skewed_features", [c for c in C.SKEWED_COLUMNS if c in features])

    model = LSTMAutoencoder(num_features=len(features), window_size=config["window_size"],
                            hidden_size=config["hidden_size"])
    model.load_state_dict(torch.load(os.path.join(server_dir, "model.pt"), map_location="cpu"))
    model.eval()
    with open(os.path.join(server_dir, "scaler.pkl"), "rb") as f:
        scaler = pickle.load(f)

    artifacts = {"model": model, "scaler": scaler, "config": config,
                 "features": features, "skewed": skewed}
    _model_cache[server_id] = (mtime, artifacts)
    return artifacts


def _to_naive_utc(series: pd.Series) -> pd.Series:
    ts = pd.to_datetime(series)
    if ts.dt.tz is not None:
        ts = ts.dt.tz_convert("UTC").dt.tz_localize(None)
    return ts


def latest_contiguous_window(df: pd.DataFrame, features: list[str], window: int) -> pd.DataFrame | None:
    """Newest `window` rows with no gap > MAX_GAP_SECONDS between them, or None."""
    df = df.dropna(subset=features).reset_index(drop=True)
    if len(df) < window:
        return None
    gaps = _to_naive_utc(df["timestamp"]).diff().dt.total_seconds().to_numpy()
    start = len(df) - 1
    while start > 0 and gaps[start] <= C.MAX_GAP_SECONDS:
        start -= 1
        if len(df) - start >= window:
            break
    run = df.iloc[start:]
    return run.tail(window).reset_index(drop=True) if len(run) >= window else None


def model_input(artifacts: dict, rows: pd.DataFrame) -> np.ndarray:
    """Raw readings -> model input: log1p on the skewed byte rates, then the training scaler.
    Every step works row by row, so transforming a long series once gives each row exactly
    the values it gets inside a 20-row window. The offline evaluation (eval/evaluate.py)
    relies on this and uses the same function as live scoring."""
    rows = rows.copy()
    for col in artifacts["skewed"]:
        rows[col] = np.log1p(rows[col].clip(lower=0))
    features, scaler = artifacts["features"], artifacts["scaler"]
    # Old scalers were fitted on a DataFrame (with column names), new ones on arrays.
    values = rows[features] if hasattr(scaler, "feature_names_in_") else rows[features].to_numpy()
    return scaler.transform(values)


def window_error(artifacts: dict, values: np.ndarray) -> float:
    """Reconstruction error (mean squared error) of one window of model input."""
    sequence = torch.tensor(values, dtype=torch.float32).unsqueeze(0)
    with torch.no_grad():
        return torch.mean((artifacts["model"](sequence) - sequence) ** 2).item()


def score_server(server_id: str, loader=None, now: datetime | None = None,
                 artifacts_dir: str | None = None) -> dict:
    artifacts = load_server_artifacts(server_id, artifacts_dir)
    if artifacts is None:
        return {"serverId": server_id, "status": "no_model",
                "error": f"No trained model exists for server {server_id}"}

    if loader is None:
        from data_pipeline import load_recent_metrics
        loader = load_recent_metrics

    features, window = artifacts["features"], artifacts["config"]["window_size"]
    df = loader(server_id, C.INFERENCE_FETCH_ROWS)
    if df is None or len(df) == 0:
        return {"serverId": server_id, "status": "insufficient_data", "error": "No metrics received yet"}

    # Freshness: never give a verdict on old data. Timestamps are stored as UTC.
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)
    last_seen = _to_naive_utc(df["timestamp"]).iloc[-1].to_pydatetime()
    age = (now - last_seen).total_seconds()
    if age > C.STALE_AFTER_SECONDS:
        return {"serverId": server_id, "status": "stale", "lastSeenSecondsAgo": round(age),
                "error": f"Latest metrics are {round(age)}s old; server appears offline"}

    recent = latest_contiguous_window(df, features, window)
    if recent is None:
        return {"serverId": server_id, "status": "insufficient_data", "lastSeenSecondsAgo": round(age),
                "error": f"Need {window} consecutive readings without gaps; collecting"}

    error = window_error(artifacts, model_input(artifacts, recent))

    trained = artifacts["config"]["anomaly_threshold"]
    threshold = trained * C.live_threshold_multiplier()  # live alerting margin (lstm_config.py)
    return {
        "serverId": server_id,
        "status": "ok",
        "reconstructionError": round(error, 6),
        "threshold": round(threshold, 6),
        "trainedThreshold": round(trained, 6),
        "isAnomaly": error > threshold,
        "windowSize": window,
        "features": features,
        "lastSeenSecondsAgo": round(age),
    }
