"""
Single source of truth for every LSTM pipeline setting.

Before this file existed, WINDOW_SIZE, the feature list and the artifacts path
were copied into several scripts, and ARTIFACTS_DIR was a relative path that
broke depending on which folder a script was launched from.
"""

import os

# Absolute path next to this file, so it works no matter where Python is started.
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ARTIFACTS_DIR = os.path.join(BASE_DIR, "artifacts")

# Periods of known synthetic load (stress tests) that must never be used for training.
# See docs/TECHNICAL_DECISIONS.md D21 and eval/analysis/.
EXCLUSIONS_FILE = os.path.join(BASE_DIR, "eval", "exclusions.json")
EXCLUSION_SCOPES = ("training_data", "future_retrains")

# Stage 2 M2: labelled evaluation periods (faults, benign-busy and normal periods in
# eval/labels/*.jsonl) and fault load that ran without a label (*unlabelled_load*.json)
# are evaluation data, so training never uses them. Each period gets this buffer on
# both sides, the same 10 minutes as exclusion list A and the protocol's cooldown.
LABELS_DIR = os.path.join(BASE_DIR, "eval", "labels")
NOT_LABEL_FILES = ("clock_checks.jsonl",)
LABEL_BUFFER_MINUTES = 10

# --- Features -----------------------------------------------------------------
# All features the agent can send, in a fixed order.
FEATURE_COLUMNS = [
    "cpuUsage",
    "memUsage",
    "diskUsage",
    "networkIn",
    "networkOut",
    "diskReadRate",
    "diskWriteRate",
    "processCount",
    "loadAverage",
]

# A server cannot be modeled without these three.
REQUIRED_FEATURES = ["cpuUsage", "memUsage", "diskUsage"]

# Right-skewed byte rates (mostly near zero, occasional huge bursts): log1p-transformed.
SKEWED_COLUMNS = ["networkIn", "networkOut", "diskReadRate", "diskWriteRate"]

# A feature is used for a server only if at least this share of its rows have it.
# Fixes the Windows case: a server that never sends loadAverage simply gets an
# 8-feature model instead of losing every row.
FEATURE_AVAILABILITY_MIN = 0.95

# --- Windows and gaps ---------------------------------------------------------
WINDOW_SIZE = 20  # unchanged: 20 readings x 10 s = about 200 s of history

# The agent pushes every 10 s. A gap longer than 30 s (3 missed pushes) means the
# agent or VM stopped, so readings on either side are NOT one continuous sequence.
MAX_GAP_SECONDS = 30

# --- Train / validation split -------------------------------------------------
VAL_FRACTION = 0.10  # unchanged ratio
# Readings dropped between the training part and the validation part of each
# segment, so overlapping behaviour cannot leak across the boundary (~10 minutes).
PURGE_ROWS = 60

# --- Cold start / minimum data ------------------------------------------------
# 12 hours of usable, gap-free readings (12 h x 360 readings per hour).
MIN_TRAIN_ROWS = 4320

# --- Model (unchanged) --------------------------------------------------------
HIDDEN_SIZE = 32
EPOCHS = 50
BATCH_SIZE = 32
LEARNING_RATE = 0.001
PATIENCE = 5
SEED = 42

# --- Threshold (unchanged strategy: P95 of validation window error, no margin) --
# This is the formula the original train.py used. Changing it is a detection-
# strategy decision that needs Stage 2 evaluation evidence first.
THRESHOLD_PERCENTILE = 95
THRESHOLD_MARGIN = 1.0

# Live alerting only (owner decision, 2026-12-16): normal desktop use on the Ubuntu VMs, such as
# opening a browser, raised the error just above the trained threshold and showed an anomaly.
# The live check multiplies each server's stored threshold by this factor. The trained models,
# their stored thresholds and the Stage 2 evaluation are unchanged. LSTM_THRESHOLD_MULTIPLIER in
# the environment overrides it (between 1.0 and 3.0).
LIVE_THRESHOLD_MULTIPLIER = 1.4


def live_threshold_multiplier() -> float:
    raw = os.getenv("LSTM_THRESHOLD_MULTIPLIER")
    if raw is None or raw.strip() == "":
        return LIVE_THRESHOLD_MULTIPLIER
    value = float(raw)
    if not 1.0 <= value <= 3.0:
        raise ValueError(f"LSTM_THRESHOLD_MULTIPLIER must be between 1.0 and 3.0, got {value}")
    return value

# --- Runtime inference --------------------------------------------------------
# A verdict is only given on readings this fresh; older data means the server is
# offline, and scoring it would produce a stale, misleading result.
STALE_AFTER_SECONDS = 60
# Rows fetched per score: enough to find 20 contiguous readings after dropping nulls.
INFERENCE_FETCH_ROWS = 60
