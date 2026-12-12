"""
Per-feature z-score baseline for the Stage 2 evaluation (milestone M4, decision 9).

The simplest detector the LSTM has to beat: how many standard deviations is the
newest reading away from the training average, on its worst feature?

- Same training rows as the LSTM. preprocess.py saved every training window in
  prepared/train_sequences.npy. Consecutive windows of one segment overlap by
  WINDOW_SIZE - 1 rows, so the rows are rebuilt exactly, and the rebuild must match
  the row and segment counts in prepared/meta.json.
- Same preprocessing. Those rows are already log1p-transformed and scaled by the
  model's own MinMaxScaler. That scaling is linear per feature with a positive factor,
  so a z-score in scaled units equals the z-score after the log step.
- Score of one reading: max over features of |x - mean| / std (population std of the
  training rows). At a rule-engine check the reading scored is the newest reading of
  the window the LSTM scores, so both detectors see the same checks (decision 4 of M4).
- Same calibration: the newest reading of every validation window, the windows the
  LSTM threshold comes from. Threshold = Pp of those scores x margin
  (scoring.threshold_for), over the same grid.
- Two std variants, both fixed before any evaluation result was seen:
    "floor"   std only floored at DIVIDE_FLOOR, to avoid dividing by zero (the plain
              textbook baseline; a feature constant in training alarms on any change);
    "min_std" std at least MIN_STD[feature], given in the feature's own units (log1p
              units for the byte rates): the smallest spread treated as real variation.

Nothing here writes anything; the frozen artifacts are only read.
"""

import json
import os
import pickle

import numpy as np

VARIANTS = ("floor", "min_std")
DIVIDE_FLOOR = 1e-12  # scaled units; only stops a division by zero

# Variant "min_std": smallest std per feature, in the feature's own units.
MIN_STD = {
    "cpuUsage": 1.0,       # percentage points
    "memUsage": 1.0,       # percentage points
    "diskUsage": 1.0,      # percentage points
    "networkIn": 0.1,      # log1p(bytes/s): about a 10 % change in the rate
    "networkOut": 0.1,
    "diskReadRate": 0.1,
    "diskWriteRate": 0.1,
    "processCount": 5.0,   # processes
    "loadAverage": 0.1,
}


class ZScoreError(Exception):
    pass


def rows_from_windows(windows: np.ndarray) -> tuple[np.ndarray, int]:
    """Rebuild the rows behind stride-1 windows (windows, steps, features).

    A window continues the one before it when its first steps - 1 rows are that
    window's last steps - 1 rows; otherwise a new part (segment) starts.
    Returns (rows as float64, number of parts)."""
    if len(windows) == 0:
        return np.empty((0, windows.shape[2]), dtype=np.float64), 0
    continues = np.all(windows[1:, :-1] == windows[:-1, 1:], axis=(1, 2))
    starts = np.flatnonzero(np.concatenate([[True], ~continues]))
    stops = np.concatenate([starts[1:], [len(windows)]])
    parts = [np.concatenate([windows[s:e, 0], windows[e - 1, 1:]]) for s, e in zip(starts, stops)]
    return np.concatenate(parts).astype(np.float64), len(parts)


def min_std_scaled(scaler, features: list[str]) -> np.ndarray:
    """MIN_STD in the scaled units the model sees (MinMaxScaler: x * scale_ + min_)."""
    return np.array([MIN_STD[f] for f in features], dtype=np.float64) * np.abs(scaler.scale_)


def fit(train_rows: np.ndarray, scaler, features: list[str]) -> dict:
    """Mean and std per feature from the (scaled) training rows, and the std each variant uses."""
    if train_rows.shape[1] != len(features):
        raise ZScoreError(f"{train_rows.shape[1]} columns, {len(features)} features")
    mean = train_rows.mean(axis=0)
    std = train_rows.std(axis=0)
    scale = np.abs(scaler.scale_)
    return {"features": list(features), "mean": mean, "std": std,
            "std_native": std / scale,  # in the feature's own units, for the report
            "std_used": {"floor": np.maximum(std, DIVIDE_FLOOR),
                         "min_std": np.maximum(std, min_std_scaled(scaler, features))}}


def reading_scores(stats: dict, variant: str, rows: np.ndarray) -> np.ndarray:
    """Max |z| over features for each scaled row (rows, features)."""
    z = np.abs(np.asarray(rows, dtype=np.float64) - stats["mean"]) / stats["std_used"][variant]
    return z.max(axis=1)


def window_score(stats: dict, variant: str, values: np.ndarray) -> float:
    """Score of a scaled window (steps, features) as inference.model_input gives it:
    the z-score of its newest reading only."""
    return float(reading_scores(stats, variant, np.asarray(values)[-1:])[0])


def validation_scores(stats: dict, variant: str, val_windows: np.ndarray) -> np.ndarray:
    """Calibration scores: the newest reading of every validation window."""
    return reading_scores(stats, variant, val_windows[:, -1, :])


def _same_scaler(a, b) -> bool:
    return all(np.array_equal(getattr(a, k), getattr(b, k)) for k in ("data_min_", "data_max_", "scale_", "min_"))


def load_zscore(artifacts: dict, server_dir: str) -> dict:
    """Fit the baseline for one frozen model, read only, with every consistency check.

    artifacts: as inference.load_server_artifacts gives it (features, scaler, config).
    Returns the fitted stats, the validation scores per variant and the row counts."""
    prep = os.path.join(server_dir, "prepared")
    with open(os.path.join(prep, "meta.json"), encoding="utf-8") as f:
        meta = json.load(f)
    with open(os.path.join(prep, "scaler.pkl"), "rb") as f:
        prepared_scaler = pickle.load(f)
    features, scaler = list(artifacts["features"]), artifacts["scaler"]
    if meta["features"] != features:
        raise ZScoreError(f"{server_dir}: prepared features {meta['features']} != model features {features}")
    if not _same_scaler(scaler, prepared_scaler):
        raise ZScoreError(f"{server_dir}: scaler.pkl differs from prepared/scaler.pkl")

    train, train_parts = rows_from_windows(np.load(os.path.join(prep, "train_sequences.npy")))
    val_windows = np.load(os.path.join(prep, "val_sequences.npy"))
    _, val_parts = rows_from_windows(val_windows)
    expected = {"train_rows": (len(train), meta["train_rows"]),
                "train_segments": (train_parts, meta["segments_used"]),
                "val_windows": (len(val_windows), meta["val_windows"]),
                "val_segments": (val_parts, meta["segments_with_validation"])}
    for name, (got, want) in expected.items():
        if got != want:
            raise ZScoreError(f"{server_dir}: rebuilt {name} {got}, prepared/meta.json says {want}")
    # The scaler was fitted on exactly these rows: each feature spans 0..1 (0..0 if constant).
    span = (scaler.data_max_ > scaler.data_min_).astype(float)
    if not (np.allclose(train.min(axis=0), 0, atol=1e-6) and np.allclose(train.max(axis=0), span, atol=1e-6)):
        raise ZScoreError(f"{server_dir}: rebuilt training rows do not span the scaler's fitted range")

    stats = fit(train, scaler, features)
    return {"stats": stats, "train_rows": len(train), "val_windows": len(val_windows),
            "val_scores": {v: validation_scores(stats, v, val_windows) for v in VARIANTS}}
