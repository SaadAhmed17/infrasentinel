"""
Turns raw metric rows into training/validation windows for each server.

Changes in this version (Stage 1 reliability fixes):
1. Per-server feature set: a feature is used only if >= 95% of rows have it, so a
   server that never sends loadAverage (Windows) keeps its rows and gets an
   8-feature model instead of losing everything.
2. Gap-aware windows: readings more than 30 s apart start a new segment. Windows
   never stitch together data from before and after the agent or VM was off.
3. Validation is the last 10% of EACH segment (not the last 10% of the whole
   timeline), with a purge gap before it, so validation covers both busy and
   quiet periods without overlapping training data.
4. One failing server no longer stops the others; every server gets a status
   line in artifacts/preprocess_report.json.
5. Output goes to artifacts/<serverId>/prepared/, so preparing new data never
   touches the model that is currently live. train.py promotes it.
"""

import json
import os
import pickle
import traceback
from datetime import datetime, timezone

import numpy as np
import pandas as pd
from sklearn.preprocessing import MinMaxScaler

import lstm_config as C


class InsufficientDataError(Exception):
    """Not enough usable history to train a model yet (cold start)."""


# ----------------------------------------------------------------------------
# Pure, testable steps
# ----------------------------------------------------------------------------
def select_features(df: pd.DataFrame) -> tuple[list[str], dict]:
    """Pick the features this server reliably reports."""
    if len(df) == 0:
        raise InsufficientDataError("no rows")
    availability = {c: float(df[c].notna().mean()) for c in C.FEATURE_COLUMNS}
    missing_required = [
        c for c in C.REQUIRED_FEATURES if availability[c] < C.FEATURE_AVAILABILITY_MIN]
    if missing_required:
        raise ValueError(
            f"required features too sparse: {missing_required} (availability {availability})")
    features = [c for c in C.FEATURE_COLUMNS if availability[c]
                >= C.FEATURE_AVAILABILITY_MIN]
    return features, availability


def clean_and_transform(df: pd.DataFrame, features: list[str] | None = None) -> pd.DataFrame:
    """Drop rows missing a SELECTED feature, then log-transform skewed columns."""
    features = features or list(C.FEATURE_COLUMNS)
    df = df.dropna(subset=features).reset_index(drop=True).copy()
    for col in C.SKEWED_COLUMNS:
        if col in features:
            df[col] = np.log1p(df[col].clip(lower=0))
    return df


def split_into_segments(df: pd.DataFrame) -> list[pd.DataFrame]:
    """Cut the timeline wherever two consecutive readings are > MAX_GAP_SECONDS apart."""
    if len(df) == 0:
        return []
    ts = pd.to_datetime(df["timestamp"])
    gaps = ts.diff().dt.total_seconds()
    segment_id = (gaps > C.MAX_GAP_SECONDS).cumsum()
    return [seg.reset_index(drop=True) for _, seg in df.groupby(segment_id, sort=True)]


def split_segment(seg: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Chronological split inside one segment: [train ... | purge | validation].
    Segments too short to split go entirely to training.
    """
    n = len(seg)
    n_val = max(C.WINDOW_SIZE, round(n * C.VAL_FRACTION))
    n_train = n - n_val - C.PURGE_ROWS
    if n_train < C.WINDOW_SIZE:
        return seg, seg.iloc[0:0]
    return seg.iloc[:n_train], seg.iloc[n - n_val:]


def create_sequences(data: np.ndarray, window_size: int = C.WINDOW_SIZE) -> np.ndarray:
    """Slide a window one step at a time: (rows, features) -> (windows, steps, features)."""
    if len(data) < window_size:
        return np.empty((0, window_size, data.shape[1] if data.ndim == 2 else 0), dtype=np.float32)
    return np.stack([data[i:i + window_size] for i in range(len(data) - window_size + 1)]).astype(np.float32)


def prepare_server(df: pd.DataFrame) -> dict:
    """Full preprocessing for one server. Raises on bad or insufficient data."""
    features, availability = select_features(df)
    clean = clean_and_transform(df, features)

    segments = [s for s in split_into_segments(
        clean) if len(s) >= C.WINDOW_SIZE]
    usable_rows = sum(len(s) for s in segments)
    if usable_rows < C.MIN_TRAIN_ROWS:
        raise InsufficientDataError(
            f"{usable_rows} usable gap-free rows, need {C.MIN_TRAIN_ROWS} "
            f"(about {C.MIN_TRAIN_ROWS / 360:.0f} h at one reading per 10 s)"
        )

    train_parts, val_parts = [], []
    for seg in segments:
        tr, va = split_segment(seg)
        train_parts.append(tr)
        if len(va) >= C.WINDOW_SIZE:
            val_parts.append(va)
    if not val_parts:
        raise InsufficientDataError(
            "no segment long enough to hold out validation data")

    # Scaler is fitted on training rows ONLY (no information from validation leaks in).
    scaler = MinMaxScaler()
    scaler.fit(pd.concat(train_parts)[features].to_numpy())

    def windows(parts):
        seqs = [create_sequences(scaler.transform(
            p[features].to_numpy())) for p in parts]
        seqs = [s for s in seqs if len(s)]
        return np.concatenate(seqs) if seqs else np.empty((0, C.WINDOW_SIZE, len(features)), np.float32)

    train_seq, val_seq = windows(train_parts), windows(val_parts)

    ts = pd.to_datetime(df["timestamp"])
    meta = {
        "features": features,
        "skewed_features": [c for c in C.SKEWED_COLUMNS if c in features],
        "feature_availability": availability,
        "rows_total": len(df),
        "rows_after_null_drop": len(clean),
        "rows_usable": int(usable_rows),
        "segments_used": len(segments),
        "segments_with_validation": len(val_parts),
        "train_rows": int(sum(len(p) for p in train_parts)),
        "val_rows": int(sum(len(p) for p in val_parts)),
        "train_windows": len(train_seq),
        "val_windows": len(val_seq),
        "data_start": str(ts.min()),
        "data_end": str(ts.max()),
        "window_size": C.WINDOW_SIZE,
        "max_gap_seconds": C.MAX_GAP_SECONDS,
        "purge_rows": C.PURGE_ROWS,
        "prepared_at": datetime.now(timezone.utc).isoformat(),
    }
    return {"train_seq": train_seq, "val_seq": val_seq, "scaler": scaler, "meta": meta}


# ----------------------------------------------------------------------------
# Saving and the batch runner
# ----------------------------------------------------------------------------
def save_prepared(server_id: str, prepared: dict, artifacts_dir: str | None = None) -> str:
    out = os.path.join(artifacts_dir or C.ARTIFACTS_DIR, server_id, "prepared")
    os.makedirs(out, exist_ok=True)
    np.save(os.path.join(out, "train_sequences.npy"), prepared["train_seq"])
    np.save(os.path.join(out, "val_sequences.npy"), prepared["val_seq"])
    with open(os.path.join(out, "scaler.pkl"), "wb") as f:
        pickle.dump(prepared["scaler"], f)
    with open(os.path.join(out, "meta.json"), "w") as f:
        json.dump(prepared["meta"], f, indent=2)
    return out


def run_all(server_ids, loader, artifacts_dir: str | None = None) -> dict:
    """Prepare every server independently; a failure is recorded, never fatal."""
    report = {}
    for sid in server_ids:
        try:
            prepared = prepare_server(loader(sid))
            save_prepared(sid, prepared, artifacts_dir)
            m = prepared["meta"]
            report[sid] = {"status": "prepared", "features": len(m["features"]),
                           "train_windows": m["train_windows"], "val_windows": m["val_windows"]}
            print(f"[prepared] {sid}: {len(m['features'])} features, "
                  f"{m['train_windows']} train / {m['val_windows']} val windows, "
                  f"{m['segments_used']} segments")
        except InsufficientDataError as e:
            report[sid] = {
                "status": "skipped_insufficient_data", "reason": str(e)}
            print(f"[skipped]  {sid}: {e}")
        except Exception as e:  # noqa: BLE001 - one bad server must not stop the rest
            report[sid] = {"status": "failed",
                           "reason": f"{type(e).__name__}: {e}"}
            print(f"[failed]   {sid}: {e}")
            traceback.print_exc()

    out_dir = artifacts_dir or C.ARTIFACTS_DIR
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "preprocess_report.json"), "w") as f:
        json.dump({"generated_at": datetime.now(
            timezone.utc).isoformat(), "servers": report}, f, indent=2)
    return report


if __name__ == "__main__":
    from data_pipeline import list_server_ids, load_metrics_for_server

    run_all(list_server_ids(), load_metrics_for_server)
