"""
Stage 2 offline evaluation of the frozen LSTM models (milestone M3).

M3a, this part:
1. Snapshot. The Metric rows of the evaluation period are read once (SELECT only,
   read-only session) into a local CSV file with a JSON sidecar that records the
   file's sha256. Every later run reads the snapshot and checks the hash, so a rerun
   gives the same report even if the database changes. Snapshots are not committed
   (eval/snapshots/ is git-ignored); the report records the hash.
2. Replay. Every reading is scored as live scoring would have scored it at the
   moment that reading arrived: the newest INFERENCE_FETCH_ROWS rows, rows with a
   missing feature dropped, and a score only when the newest WINDOW_SIZE of them have
   no gap > MAX_GAP_SECONDS. The model input and the error come from the same
   functions live scoring uses (inference.model_input and inference.window_error),
   one window at a time, so each replay score equals the live score exactly.

3. Live checks (the main result). The NestJS rule engine asks for a score every 30 s
   (@Cron EVERY_30_SECONDS, at :00 and :30 of the API clock). live_checks() gives the
   score each of those checks would have received: the newest reading must be at most
   STALE_AFTER_SECONDS old, and the window must lie inside the newest
   INFERENCE_FETCH_ROWS rows at that moment. "k in a row" in the main result means
   k consecutive 30 s checks. reading_scores() keeps the per-reading view (agent
   reading about every 12 s) for the secondary table.
4. Run (M3c). Validation errors are recomputed from each frozen model's
   prepared/val_sequences.npy and must reproduce the stored P95 threshold exactly.
   Every grid setting (decision 2: percentile x margin x k) is scored with
   eval/scoring.py on the live checks (main) and on the readings (secondary). The
   report (report.json + report.md) records every input hash, the assumptions and
   the known limitations. A rerun with the same inputs and code must give a
   byte-identical report; a different one is refused. `--split test` needs `--final`,
   which evaluates only the locked setting, once: a lock file refuses a second run.
5. Baselines (M4). The z-score baseline (eval/baseline_zscore.py, two std variants) is
   computed in the same replay, on the same windows, and the static rules
   (eval/baseline_rules.py) are scored on the LSTM's own checks, so every detector
   shares events, covered time and the scoring code. The rules come from
   eval/static_rules.json (owner-approved): the snapshot step reads the active
   METRIC_THRESHOLD rules (SELECT only) and refuses unless they equal that list, and
   records them in the sidecar; the run refuses a snapshot whose rules differ.

Usage (from apps/ai-service, venv active):
    python eval/evaluate.py snapshot --split dev --until 2026-12-10T07:00:00
    python eval/evaluate.py run --split dev --snapshot eval/snapshots/dev-20261210T070000.csv
    python eval/evaluate.py run --split test --snapshot <file> --final --setting 99,1.5,1 \
        --zscore-setting floor=95,1.0,3 --zscore-setting min_std=95,1.0,3
    (every detector is locked on dev, each at its own setting, and run once on test; the
    run refuses any setting other than those in eval/locked_settings.json, D29)

The models are read from eval/frozen_models/, a protected read-only copy of the
evaluated models checked against eval/frozen_models.json, never from artifacts/ (the
live models), so the evaluation stays reproducible whatever happens to the live models.

Nothing here writes to the database or to artifacts/, and nothing trains.
"""

import argparse
import hashlib
import itertools
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import torch

EVAL_DIR = os.path.dirname(os.path.abspath(__file__))
AI_DIR = os.path.dirname(EVAL_DIR)
sys.path.insert(0, AI_DIR)
sys.path.insert(0, EVAL_DIR)

import baseline_rules as B
import baseline_zscore as Z
import eval_report as R
import inject_faults
import scoring as S

import inference
import lstm_config as C

SNAPSHOT_DIR = os.path.join(EVAL_DIR, "snapshots")
SNAPSHOT_COLUMNS = ["serverId", "timestamp", *C.FEATURE_COLUMNS]
# Protected copy of the evaluated (frozen) models, so the evaluation never depends on
# artifacts/ (the live models). Git-ignored and read-only; frozen_models.json lists
# every file's sha256 and the tools refuse to read the copy if any file differs.
FROZEN_MODELS_DIR = os.path.join(EVAL_DIR, "frozen_models")
FROZEN_MANIFEST = os.path.join(EVAL_DIR, "frozen_models.json")


class SnapshotError(Exception):
    pass


def check_frozen_models(models_dir: str = FROZEN_MODELS_DIR, manifest_path: str = FROZEN_MANIFEST) -> None:
    """Refuse unless every file in the manifest exists in models_dir with the same sha256
    and the folder holds no other file."""
    with open(manifest_path, encoding="utf-8") as f:
        expected = json.load(f)["files"]
    found = {}
    for root, _, names in os.walk(models_dir):
        for n in names:
            p = os.path.join(root, n)
            found[os.path.relpath(p, models_dir).replace(os.sep, "/")] = p
    problems = [f"{rel}: missing" for rel in sorted(set(expected) - set(found))]
    problems += [f"{rel}: not in the manifest" for rel in sorted(set(found) - set(expected))]
    problems += [f"{rel}: sha256 differs" for rel in sorted(set(expected) & set(found))
                 if sha256_file(found[rel]) != expected[rel]]
    if problems:
        raise EvaluationError(f"{models_dir} does not match {os.path.basename(manifest_path)}: "
                            + "; ".join(problems[:5]))


def _check_if_frozen(models_dir: str) -> None:
    if os.path.abspath(models_dir) == os.path.abspath(FROZEN_MODELS_DIR):
        check_frozen_models(models_dir, FROZEN_MANIFEST)


# ---------------------------------------------------------------------------
# Snapshot
# ---------------------------------------------------------------------------
def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def fetch_metrics(server_ids: list[str], start: datetime, end: datetime) -> pd.DataFrame:
    """Read-only SELECT of the snapshot columns for start < timestamp <= end."""
    from data_pipeline import get_connection

    cols = ", ".join(f'"{c}"' for c in SNAPSHOT_COLUMNS)
    conn = get_connection()
    try:
        conn.set_session(readonly=True)
        with conn.cursor() as cur:
            cur.execute(f'SELECT {cols} FROM "Metric" WHERE "serverId" = ANY(%s) '
                        'AND "timestamp" > %s AND "timestamp" <= %s ORDER BY "serverId", "timestamp"',
                        (list(server_ids), start, end))
            rows = cur.fetchall()
    finally:
        conn.close()
    return pd.DataFrame(rows, columns=SNAPSHOT_COLUMNS)


def fetch_metric_rules(server_ids: list[str]) -> list[dict]:
    """Read-only SELECT of the active METRIC_THRESHOLD rules the live engine applies to
    these servers (rules belong to the servers' organization)."""
    from data_pipeline import get_connection

    conn = get_connection()
    try:
        conn.set_session(readonly=True)
        with conn.cursor() as cur:
            cur.execute('SELECT DISTINCT "organizationId" FROM "Server" WHERE id = ANY(%s)', (list(server_ids),))
            orgs = [r[0] for r in cur.fetchall()]
            if len(orgs) != 1:
                raise SnapshotError(f"the evaluated servers belong to {len(orgs)} organizations, expected 1")
            cur.execute('SELECT name, "metricField"::text, operator::text, threshold, "durationSeconds" FROM "Rule" '
                        'WHERE "organizationId" = %s AND "ruleType" = %s AND "isActive" ORDER BY name',
                        (orgs[0], "METRIC_THRESHOLD"))
            rows = cur.fetchall()
    finally:
        conn.close()
    return [dict(zip(B.RULE_KEYS, r)) for r in rows]


STATIC_RULES_FILE = os.path.join(EVAL_DIR, "static_rules.json")


def load_static_rules(path: str = STATIC_RULES_FILE) -> tuple[list[dict], dict]:
    """The owner-approved rules (validated, sorted by name) and the file's record for the report."""
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    rules = sorted(B.validate_rules(doc["rules"]), key=lambda r: r["name"])
    extra = {r["name"]: {k: v for k, v in r.items() if k not in B.RULE_KEYS} for r in doc["rules"]}
    info = {"file": os.path.basename(path), "sha256": sha256_file(path), "rules": len(rules),
            "approved_utc_date": doc.get("approved_utc_date")}
    return [{**r, **extra[r["name"]]} for r in rules], info


def rule_differences(found: list[dict], approved: list[dict]) -> list[str]:
    """Differences between rules read from the database and the approved list (rule fields only)."""
    def canon(rules):
        return {r["name"]: r for r in B.validate_rules(rules)} if rules else {}
    got, want = canon(found), canon(approved)
    out = [f"not approved: {got[n]}" for n in sorted(set(got) - set(want))]
    out += [f"approved but not active: {want[n]}" for n in sorted(set(want) - set(got))]
    out += [f"changed: {got[n]} != approved {want[n]}" for n in sorted(set(got) & set(want)) if got[n] != want[n]]
    return out


def _normalise(df: pd.DataFrame) -> pd.DataFrame:
    df = df[SNAPSHOT_COLUMNS].copy()
    df["timestamp"] = inference._to_naive_utc(df["timestamp"])
    for col in C.FEATURE_COLUMNS:
        df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")
    return df.sort_values(["serverId", "timestamp"], kind="stable").reset_index(drop=True)


def save_snapshot(df: pd.DataFrame, path: str, start: datetime, end: datetime,
                  metric_rules: list[dict] | None = None) -> dict:
    """Write the CSV and its sidecar (path + '.json'). Refuses to overwrite.
    metric_rules: the active METRIC_THRESHOLD rules read with the rows, kept in the sidecar."""
    if os.path.exists(path) or os.path.exists(path + ".json"):
        raise SnapshotError(f"{path} already exists; snapshots are never overwritten")
    df = _normalise(df)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    # repr-style floats and microsecond timestamps: reading it back gives the same values.
    df.to_csv(path, index=False, lineterminator="\n", date_format="%Y-%m-%dT%H:%M:%S.%f")
    servers = {sid: {"rows": len(g), "first": g["timestamp"].iloc[0].isoformat(),
                     "last": g["timestamp"].iloc[-1].isoformat()}
               for sid, g in df.groupby("serverId", sort=True)}
    meta = {"created_utc": datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds"),
            "start_exclusive": start.isoformat(), "end_inclusive": end.isoformat(),
            "columns": SNAPSHOT_COLUMNS, "rows": len(df), "servers": servers,
            "csv_sha256": sha256_file(path)}
    if metric_rules is not None:
        meta["metric_rules"] = sorted(B.validate_rules(metric_rules), key=lambda r: r["name"])
    with open(path + ".json", "w", encoding="utf-8", newline="\n") as f:
        json.dump(meta, f, indent=2)
        f.write("\n")
    return meta


def load_snapshot(path: str) -> tuple[pd.DataFrame, dict]:
    """Read a snapshot back; the CSV must still match the hash in its sidecar."""
    with open(path + ".json", encoding="utf-8") as f:
        meta = json.load(f)
    actual = sha256_file(path)
    if actual != meta["csv_sha256"]:
        raise SnapshotError(f"{path}: sha256 {actual} does not match the sidecar ({meta['csv_sha256']})")
    df = pd.read_csv(path, float_precision="round_trip", dtype={"serverId": str})
    df["timestamp"] = pd.to_datetime(df["timestamp"], format="%Y-%m-%dT%H:%M:%S.%f")
    return _normalise(df), meta


# ---------------------------------------------------------------------------
# Replay
# ---------------------------------------------------------------------------
def scorable_ends(timestamps: pd.Series, valid: np.ndarray, window: int = C.WINDOW_SIZE,
                  fetch_rows: int = C.INFERENCE_FETCH_ROWS, max_gap: float = C.MAX_GAP_SECONDS) -> np.ndarray:
    """Row positions at which live scoring would have given a score, had it run just as
    that row arrived: the newest `fetch_rows` rows (that row included) still hold `window`
    valid rows, and the newest `window` valid rows have no gap > max_gap between them.
    Same rule as inference.latest_contiguous_window; a test checks they agree row by row."""
    pos = np.flatnonzero(valid)
    if len(pos) < window:
        return np.array([], dtype=int)
    t = inference._to_naive_utc(pd.Series(timestamps)).iloc[pos]
    gaps = t.diff().dt.total_seconds().to_numpy()
    too_big = np.concatenate([[1], (gaps[1:] > max_gap).astype(int)])  # gap into each valid row
    breaks = np.cumsum(too_big)
    ends = []
    for j in range(window - 1, len(pos)):
        first = j - window + 1
        # no break inside the window (a break at its first row is the gap before it, which is fine)
        if breaks[j] != breaks[first]:
            continue
        if pos[j] - pos[first] > fetch_rows - 1:
            continue
        ends.append(j)
    return np.array(ends, dtype=int)


def replay_server(artifacts: dict, df: pd.DataFrame, score_after: datetime | None = None,
                  scorers: dict | None = None) -> pd.DataFrame:
    """Reconstruction error for every reading live scoring would have scored.

    df: one server's rows, oldest first (snapshot columns). Rows at or before
    score_after only give context to the first windows; they are not scored.
    A reading with a missing feature gets no score of its own (live scoring would
    only repeat the score of the window before it).
    Returns columns timestamp, error, first_row, end_row (one row per scored reading;
    first_row and end_row are the window's first and last row positions in df sorted
    by timestamp, as live_checks() needs them).
    scorers: optional {column: fn(scaled window)} for baseline scores of the same windows
    (M4); each adds a column after `error`."""
    features, window = artifacts["features"], artifacts["config"]["window_size"]
    scorers = scorers or {}
    df = _sorted(df)
    valid = df[features].notna().all(axis=1).to_numpy()
    pos = np.flatnonzero(valid)
    ends = scorable_ends(df["timestamp"], valid, window)
    rows = df.loc[valid].reset_index(drop=True)
    stamps = inference._to_naive_utc(rows["timestamp"])
    if score_after is not None and len(ends):
        ends = ends[(stamps.iloc[ends] > pd.Timestamp(score_after)).to_numpy()]
    if not len(ends):
        return pd.DataFrame({"timestamp": pd.Series(dtype="datetime64[ns]"), "error": pd.Series(dtype=float),
                             **{c: pd.Series(dtype=float) for c in scorers},
                             "first_row": pd.Series(dtype=int), "end_row": pd.Series(dtype=int)})
    values = inference.model_input(artifacts, rows)
    windows = [values[j - window + 1:j + 1] for j in ends]
    return pd.DataFrame({"timestamp": stamps.iloc[ends].to_numpy(),
                         "error": [inference.window_error(artifacts, w) for w in windows],
                         **{c: [fn(w) for w in windows] for c, fn in scorers.items()},
                         "first_row": pos[ends - window + 1], "end_row": pos[ends]})


def _sorted(df: pd.DataFrame) -> pd.DataFrame:
    return df.sort_values("timestamp", kind="stable").reset_index(drop=True)


RULE_ENGINE_EVERY_S = 30  # apps/api rule-engine.service.ts: @Cron(CronExpression.EVERY_30_SECONDS)


def live_checks(artifacts: dict, df: pd.DataFrame, replay: pd.DataFrame, start, end,
                every_s: int = RULE_ENGINE_EVERY_S) -> pd.DataFrame:
    """The score each rule-engine check in [start, end] would have received.

    A check at time t sees the rows with timestamp <= t. Like inference.score_server it
    gets no score when the newest row is older than STALE_AFTER_SECONDS, or when the
    window ending at the newest valid row is not gap-free or does not lie inside the
    newest INFERENCE_FETCH_ROWS rows. Otherwise its score is the replay score of that
    window. A test checks this against score_server check by check.
    Each check is taken exactly at its tick; live queries can run up to ~25 s later (seen in
    the real-alert cross-check), so live and simulated alerts can differ by one check.
    Returns columns timestamp (check time), error, any baseline score columns of the
    replay, valid_until (= the next check)."""
    df = _sorted(df)
    times = inference._to_naive_utc(df["timestamp"]).to_numpy()
    valid_pos = np.flatnonzero(df[artifacts["features"]].notna().all(axis=1).to_numpy())
    cols = _score_columns(replay)
    by_end = {int(e): (i, int(f)) for i, (e, f) in enumerate(zip(replay["end_row"], replay["first_row"]))}
    step = pd.Timedelta(seconds=every_s)
    ticks = pd.date_range(pd.Timestamp(start).ceil(step), pd.Timestamp(end), freq=step)
    newest = np.searchsorted(times, ticks.to_numpy(), side="right") - 1
    out = []
    for tick, n in zip(ticks, newest):
        if n < 0 or (tick - pd.Timestamp(times[n])).total_seconds() > C.STALE_AFTER_SECONDS:
            continue  # no data yet, or "stale"
        k = np.searchsorted(valid_pos, n, side="right") - 1
        hit = by_end.get(int(valid_pos[k])) if k >= 0 else None
        if hit is None or hit[1] < n - (C.INFERENCE_FETCH_ROWS - 1):
            continue  # "insufficient_data"
        out.append((tick, hit[0]))
    res = pd.DataFrame({"timestamp": pd.to_datetime([t for t, _ in out])})
    picked = replay.iloc[[i for _, i in out]]
    for c in cols:
        res[c] = picked[c].to_numpy(dtype=float)
    res["valid_until"] = res["timestamp"] + step
    return res


def _score_columns(replay: pd.DataFrame) -> list[str]:
    return [c for c in replay.columns if c not in ("timestamp", "first_row", "end_row")]


def reading_scores(df: pd.DataFrame, replay: pd.DataFrame) -> pd.DataFrame:
    """Per-reading view (secondary table): each reading's score counts until the next
    reading arrives, and for at most MAX_GAP_SECONDS.
    Returns columns timestamp, error, any baseline score columns, valid_until."""
    times = inference._to_naive_utc(_sorted(df)["timestamp"]).reset_index(drop=True)
    ends = replay["end_row"].to_numpy()
    nxt = pd.Series([times.iloc[e + 1] if e + 1 < len(times) else pd.NaT for e in ends], dtype="datetime64[ns]")
    cap = pd.to_datetime(replay["timestamp"]).reset_index(drop=True) + pd.Timedelta(seconds=C.MAX_GAP_SECONDS)
    return pd.DataFrame({"timestamp": pd.to_datetime(replay["timestamp"]).to_numpy(),
                         **{c: replay[c].to_numpy() for c in _score_columns(replay)},
                         "valid_until": nxt.where(nxt < cap, cap).to_numpy()})


# ---------------------------------------------------------------------------
# Run (M3c)
# ---------------------------------------------------------------------------
RESULTS_DIR = os.path.join(EVAL_DIR, "results")
LOCKED_SETTINGS_FILE = os.path.join(EVAL_DIR, "locked_settings.json")  # D29: the final run uses only these
SNAPSHOT_CONTEXT = timedelta(minutes=20)  # rows before T0 that only give the first windows context
CODE_FILES = ("eval/evaluate.py", "eval/scoring.py", "eval/eval_report.py", "eval/inject_faults.py",
              "eval/baseline_zscore.py", "eval/baseline_rules.py", "inference.py", "lstm_config.py", "model.py")
MODEL_FILES = ("config.json", "model.pt", "scaler.pkl", "prepared/val_sequences.npy",
               "prepared/train_sequences.npy", "prepared/scaler.pkl", "prepared/meta.json")
LIVE_SETTING = (C.THRESHOLD_PERCENTILE, C.THRESHOLD_MARGIN, 1)  # live today: P95 x 1.0, alert on one check
Z_COLUMNS = {"floor": "z_floor", "min_std": "z_min_std"}  # z-score variant -> score column
Z_NAMES = {"floor": "z-score (std floor only)", "min_std": "z-score (minimum std)"}
RULES_KEY = "static rules"


class EvaluationError(Exception):
    pass


def setting_key(p, m, k) -> str:
    return f"P{p:g} x{m:g} k={k}"


def validation_errors(artifacts: dict, server_dir: str) -> np.ndarray:
    """Per-window validation error, computed exactly as train.py does. Refuses unless it
    reproduces the stored window count and the stored P95 threshold to the last bit."""
    cfg = artifacts["config"]
    val = np.load(os.path.join(server_dir, "prepared", "val_sequences.npy"))
    expected = cfg.get("data", {}).get("val_windows")
    if expected is not None and len(val) != expected:
        raise EvaluationError(f"{server_dir}: {len(val)} validation windows, config says {expected}")
    tensor = torch.tensor(val, dtype=torch.float32)
    with torch.no_grad():
        errors = ((artifacts["model"](tensor) - tensor) ** 2).numpy().mean(axis=(1, 2))
    again = S.threshold_for(errors, C.THRESHOLD_PERCENTILE, C.THRESHOLD_MARGIN)
    if again != cfg["anomaly_threshold"]:
        raise EvaluationError(f"{server_dir}: recomputed threshold {again!r} != stored {cfg['anomaly_threshold']!r}")
    return errors


def load_models(artifacts_dir: str, server_ids) -> dict:
    """Frozen models, read only: artifacts, T0 (data_end), validation errors and file hashes."""
    names = {sid: name for name, sid in inject_faults.DEFAULT_SERVERS.items()}
    out = {}
    for sid in sorted(server_ids):
        sdir = os.path.join(artifacts_dir, sid)
        art = inference.load_server_artifacts(sid, artifacts_dir)
        if art is None:
            raise EvaluationError(f"no model for server {sid} in {artifacts_dir}")
        out[sid] = {"art": art, "dir": sdir, "name": names.get(sid, sid[:8]),
                    "t0": pd.Timestamp(art["config"]["data"]["data_end"]),
                    "val_errors": validation_errors(art, sdir),
                    "files": {f: sha256_file(os.path.join(sdir, f)) for f in MODEL_FILES}}
        try:
            out[sid]["zscore"] = Z.load_zscore(art, sdir)
        except Z.ZScoreError as e:
            raise EvaluationError(f"z-score baseline: {e}") from e
    return out


def make_snapshot(split: str, until: datetime, artifacts_dir: str = FROZEN_MODELS_DIR,
                  out_dir: str = SNAPSHOT_DIR, fetch=fetch_metrics, fetch_rules=fetch_metric_rules,
                  rules_path: str = STATIC_RULES_FILE) -> tuple[str, dict]:
    """Read the evaluation period once (read-only) into eval/snapshots/<split>-<until>.csv.
    Refuses, before reading any metric, unless the active METRIC_THRESHOLD rules equal
    the approved list; the rules read are kept in the sidecar."""
    _check_if_frozen(artifacts_dir)
    sids = [d for d in sorted(os.listdir(artifacts_dir)) if os.path.isfile(os.path.join(artifacts_dir, d, "config.json"))]
    approved, _ = load_static_rules(rules_path)
    found = fetch_rules(sids)
    diff = rule_differences(found, approved)
    if diff:
        raise SnapshotError("active METRIC_THRESHOLD rules differ from " + os.path.basename(rules_path)
                            + ": " + "; ".join(diff))
    t0 = []
    for sid in sids:
        with open(os.path.join(artifacts_dir, sid, "config.json"), encoding="utf-8") as f:
            t0.append(pd.Timestamp(json.load(f)["data"]["data_end"]))
    start = min(t0) - SNAPSHOT_CONTEXT
    until = pd.Timestamp(until)
    path = os.path.join(out_dir, f"{split}-{until:%Y%m%dT%H%M%S}.csv")
    return path, save_snapshot(fetch(sids, start.to_pydatetime(), until.to_pydatetime()), path, start, until,
                               metric_rules=found)


def _read_labels(labels_dir: str, split: str) -> tuple[list[dict], list[dict], dict]:
    path = os.path.join(labels_dir, f"{split}.jsonl")
    with open(path, encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]
    info = {"labels": {"file": os.path.basename(path), "sha256": sha256_file(path), "rows": len(rows)}}
    unl_path = os.path.join(labels_dir, f"{split}_unlabelled_load.json")
    periods = []
    if os.path.exists(unl_path):
        with open(unl_path, encoding="utf-8") as f:
            periods = json.load(f)["periods"]
        info["unlabelled_load"] = {"file": os.path.basename(unl_path), "sha256": sha256_file(unl_path),
                                   "periods": len(periods)}
    return rows, periods, info


def _git() -> dict:
    def git(*args):
        r = subprocess.run(["git", *args], cwd=AI_DIR, capture_output=True, text=True, check=False)
        return r.stdout.strip() if r.returncode == 0 else None
    status = git("status", "--porcelain")
    return {"head": git("rev-parse", "HEAD"), "dirty": bool(status) if status is not None else None}


def _summary(p, m, k, res: dict, key: str | None = None) -> dict:
    fa = res["false_alarms"]
    return {"percentile": p, "margin": m, "k": k, "key": key or setting_key(p, m, k), "thresholds": res["thresholds"],
            "recall": res["recall"], "high_recall": res["recall_by_intensity"].get("high"),
            "recall_alert_not_open": res["recall_alert_not_open"],
            "high_recall_alert_not_open": res["high_recall_alert_not_open"],
            "alert_open_at_start": res["alert_open_at_start"],
            "median_delay_s": res["median_delay_s"], "alerts": fa["alerts"], "alarms": fa["alarms"],
            "normal_hours": fa["normal_hours"], "false_alarms_per_server_day": fa["per_server_day"],
            "benign": res["benign"], "counts": res["counts"], "criteria": S.check_criteria(res)}


def _view(frames: dict, column: str) -> dict:
    """One detector's scores in the form scoring.evaluate_setting takes (column -> error)."""
    return {sid: f[["timestamp", column, "valid_until"]].rename(columns={column: "error"}).astype({"error": float})
            for sid, f in frames.items()}


def _grid_eval(cells, val_scores: dict, check_frames: dict, reading_frames: dict, ctx: tuple, setting) -> tuple:
    """Every cell of the grid (or the locked setting) for one detector with calibrated
    thresholds. Returns (main section, secondary section, main cells with details)."""
    labels, unlabelled, row_times, ranges = ctx
    main, secondary = [], []
    for p, m_, k in cells:
        thr = {sid: S.threshold_for(v, p, m_) for sid, v in val_scores.items()}
        main.append({"percentile": p, "margin": m_, "k": k, "result": S.evaluate_setting(
            labels, unlabelled, row_times, check_frames, thr, k, ranges)})
        secondary.append({"percentile": p, "margin": m_, "k": k, "result": S.evaluate_setting(
            labels, unlabelled, row_times, reading_frames, thr, k, ranges)})
    candidate = None if setting else S.pick_candidate(main)
    detail = main if setting else [c for c in main
                                   if (c["percentile"], c["margin"], c["k"]) == LIVE_SETTING or c is candidate]
    section = {"cells": [_summary(c["percentile"], c["margin"], c["k"], c["result"]) for c in main],
               "candidate": setting_key(candidate["percentile"], candidate["margin"], candidate["k"])
               if candidate else None,
               "details": {setting_key(c["percentile"], c["margin"], c["k"]): c["result"] for c in detail}}
    return section, {"cells": [_summary(c["percentile"], c["margin"], c["k"], c["result"]) for c in secondary]}, detail


def _comparison_rows(name: str, section: dict, setting, role: str) -> list[dict]:
    """The reference (or locked) cell of a detector and, on dev, its candidate."""
    by_key = {c["key"]: c for c in section["cells"]}
    if setting:
        return [{"detector": name, "role": "locked setting", **section["cells"][0]}]
    ref = setting_key(*LIVE_SETTING)
    rows = [{"detector": name, "role": role, **by_key[ref]}]
    if section["candidate"] and section["candidate"] != ref:
        rows.append({"detector": name, "role": "candidate", **by_key[section["candidate"]]})
    return rows


def build_report(split: str, snap_path: str, df: pd.DataFrame, snap_meta: dict, models: dict,
                 labels: list[dict], unlabelled: list[dict], input_info: dict, final: bool, setting=None,
                 rules: list[dict] | None = None, zscore_settings: dict | None = None,
                 revision: str | None = None) -> dict:
    """setting / zscore_settings: the LSTM's and each z-score variant's own setting, locked
    on dev (final test run). Without them every detector is scored on the whole grid."""
    end = pd.Timestamp(snap_meta["end_inclusive"])
    t0_iso = {sid: m["t0"].isoformat() for sid, m in models.items()}
    problems = inject_faults.validate_rows(labels, t0_iso)
    if problems:
        raise EvaluationError("labels do not validate: " + "; ".join(problems[:5]))
    if not rules:
        raise EvaluationError("no approved static rules")
    if setting and set(zscore_settings or {}) != set(Z_COLUMNS):
        raise EvaluationError("a locked run needs a locked setting for every z-score variant: "
                              + ", ".join(Z_COLUMNS))

    checks, readings, rule_checks, rule_readings, row_times, ranges = {}, {}, {}, {}, {}, {}
    for sid, m in models.items():
        sdf = df[df["serverId"] == sid]
        stats = m["zscore"]["stats"]
        scorers = {col: (lambda w, v=v, s=stats: Z.window_score(s, v, w)) for v, col in Z_COLUMNS.items()}
        replay = replay_server(m["art"], sdf, score_after=m["t0"], scorers=scorers)
        checks[sid] = live_checks(m["art"], sdf, replay, m["t0"], end)
        readings[sid] = reading_scores(sdf, replay)
        # decision 4 of M4: the rules are scored on exactly the LSTM's checks (and readings)
        rule_checks[sid] = B.rule_scores(sdf, rules, checks[sid])
        rule_readings[sid] = B.rule_scores(sdf, rules, readings[sid])
        row_times[sid] = list(sdf["timestamp"])
        ranges[sid] = (m["t0"], end)
    ctx = (labels, unlabelled, row_times, ranges)

    cells = [tuple(setting)] if setting else list(itertools.product(S.GRID_PERCENTILES, S.GRID_MARGINS, S.GRID_K))
    lstm_main, lstm_secondary, detail_cells = _grid_eval(
        cells, {sid: m["val_errors"] for sid, m in models.items()}, _view(checks, "error"),
        _view(readings, "error"), ctx, setting)
    coverage_from = detail_cells[0]["result"]["events"]
    names = {sid: m["name"] for sid, m in models.items()}

    zscore = {}
    for v, col in Z_COLUMNS.items():
        # each variant at its own setting locked on dev, never the LSTM's
        z_setting = tuple(zscore_settings[v]) if setting else None
        z_main, z_secondary, _ = _grid_eval(
            [z_setting] if z_setting else cells, {sid: m["zscore"]["val_scores"][v] for sid, m in models.items()},
            _view(checks, col), _view(readings, col), ctx, z_setting)
        zscore[v] = {"name": Z_NAMES[v], "main": z_main, "secondary": z_secondary}

    rule_thr = {sid: B.RULE_THRESHOLD for sid in models}

    def rule_eval(frames, column):
        return S.evaluate_setting(labels, unlabelled, row_times, _view(frames, column), rule_thr, B.RULE_K, ranges)
    rules_main = rule_eval(rule_checks, "error")
    rules_summary = _summary(None, None, B.RULE_K, rules_main, key=RULES_KEY)
    per_rule = [_summary(None, None, B.RULE_K, rule_eval(rule_checks, r["name"]), key=r["name"]) for r in rules]

    comparison = (_comparison_rows("LSTM", lstm_main, setting, "live setting")
                  + [row for v in Z_COLUMNS for row in _comparison_rows(Z_NAMES[v], zscore[v]["main"], setting,
                                                                         "reference (same as LSTM live)")]
                  + [{"detector": "Static rules", "role": "approved rules", **rules_summary}])
    return {
        "schema": 1, "split": split, "final": final, "revision": revision,
        "inputs": {"snapshot": {"file": os.path.basename(snap_path), "sha256": snap_meta["csv_sha256"],
                                "start_exclusive": snap_meta["start_exclusive"],
                                "end_inclusive": snap_meta["end_inclusive"], "rows": snap_meta["rows"]},
                   **input_info,
                   "code": {f: sha256_file(os.path.join(AI_DIR, f)) for f in CODE_FILES}},
        "models": {sid: {"server_name": m["name"], "t0": m["t0"].isoformat(),
                         "stored_threshold": m["art"]["config"]["anomaly_threshold"],
                         "validation_windows": len(m["val_errors"]), "threshold_reproduced": True,
                         "files": m["files"]} for sid, m in models.items()},
        "constants": {"rule_engine_every_s": RULE_ENGINE_EVERY_S, "stale_after_s": C.STALE_AFTER_SECONDS,
                      "fetch_rows": C.INFERENCE_FETCH_ROWS, "window_size": C.WINDOW_SIZE,
                      "max_gap_s": C.MAX_GAP_SECONDS, "after_s": S.AFTER_S, "cooldown_s": S.COOLDOWN_S,
                      "alert_resolves_after_s": S.EPISODE_GAP_S,
                      "lock_criteria": {"min_high_recall": S.MIN_HIGH_RECALL,
                                        "max_false_alarms_per_server_day": S.MAX_FALSE_ALARMS_PER_DAY,
                                        "max_median_delay_s": S.MAX_MEDIAN_DELAY_S}},
        "grid": ({"locked": list(setting), "zscore_locked": {v: list(zscore_settings[v]) for v in Z_COLUMNS}}
                 if setting else
                 {"percentiles": list(S.GRID_PERCENTILES), "margins": list(S.GRID_MARGINS), "k": list(S.GRID_K)}),
        "server_names": names,
        "main": {"view": "live rule-engine checks every 30 s", **lstm_main, "live_setting": setting_key(*LIVE_SETTING)},
        "secondary": {"view": "every reading (about every 12 s)", **lstm_secondary},
        "baselines": {
            "comparison": comparison,
            "zscore": {
                "score": "max over features of |x - mean| / std, newest reading of the LSTM's window",
                "divide_floor": Z.DIVIDE_FLOOR, "min_std": Z.MIN_STD,
                "servers": {sid: {"train_rows": m["zscore"]["train_rows"],
                                  "val_windows": m["zscore"]["val_windows"],
                                  "std": {f: float(s) for f, s in zip(m["zscore"]["stats"]["features"],
                                                                      m["zscore"]["stats"]["std_native"])},
                                  "min_std_used_for": [f for f, used, s in zip(
                                      m["zscore"]["stats"]["features"], m["zscore"]["stats"]["std_used"]["min_std"],
                                      m["zscore"]["stats"]["std"]) if used > s]}
                            for sid, m in models.items()},
                "variants": zscore},
            "static_rules": {
                "rules": rules, "threshold": B.RULE_THRESHOLD, "k": B.RULE_K,
                "main": {"cell": rules_summary, "per_rule": per_rule, "details": rules_main},
                "secondary": {"cell": _summary(None, None, B.RULE_K, rule_eval(rule_readings, "error"),
                                               key=RULES_KEY)}},
        },
        "coverage": [{k_: e[k_] for k_ in ("id", "server_name", "kind", "fault_type", "intensity", "status", "reason")}
                     for e in coverage_from],
        "assumptions": R.ASSUMPTIONS,
        "limitations": R.limitations({names[s]: len(m["val_errors"]) for s, m in models.items()}, rules),
    }


def run_evaluation(split: str, snapshot_path: str, *, artifacts_dir: str = FROZEN_MODELS_DIR,
                   labels_dir: str = C.LABELS_DIR, results_dir: str = RESULTS_DIR,
                   final: bool = False, setting=None, rules_path: str = STATIC_RULES_FILE,
                   zscore_settings: dict | None = None, revision: str | None = None,
                   locked_path: str = LOCKED_SETTINGS_FILE) -> tuple[str, str]:
    """Write <results>/<split>-<snapshot>[-final][-<revision>]/report.json + report.md.
    Returns (dir, status): status "written", or "reproduced" when an identical report was
    already there. revision: a new report version next to an older one that must be kept
    (e.g. "r2" after the report gained a column); short lowercase letters, digits and '-'."""
    if revision is not None and not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,19}", revision):
        raise EvaluationError(f"revision {revision!r}: use lowercase letters, digits and '-', e.g. r2")
    if split == "test" and not final:
        raise EvaluationError("--split test needs --final: the test set is evaluated once, with the locked setting")
    if final and split != "test":
        raise EvaluationError("--final is only for the test split")
    if final and not setting:
        raise EvaluationError("--final needs --setting P,M,K (the setting locked on dev)")
    if final and set(zscore_settings or {}) != set(Z_COLUMNS):
        raise EvaluationError("--final needs --zscore-setting VARIANT=P,M,K for each z-score variant ("
                              + ", ".join(Z_COLUMNS) + "): each variant's own setting locked on dev")
    if not final and zscore_settings:
        raise EvaluationError("--zscore-setting is only for the final test run")
    if final:
        check_locked_settings(setting, zscore_settings, locked_path)
    lock = os.path.join(results_dir, f"{split}.final.lock")
    if final and os.path.exists(lock):
        raise EvaluationError(f"{lock} exists: the final {split} evaluation has already been run")

    _check_if_frozen(artifacts_dir)
    df, snap_meta = load_snapshot(snapshot_path)
    rules, rules_info = load_static_rules(rules_path)
    if "metric_rules" not in snap_meta:
        raise EvaluationError(f"{snapshot_path}: the sidecar records no METRIC_THRESHOLD rules; "
                              "take the snapshot with `evaluate.py snapshot`")
    diff = rule_differences(snap_meta["metric_rules"], rules)
    if diff:
        raise EvaluationError("the snapshot's rules differ from " + rules_info["file"] + ": " + "; ".join(diff))
    snap_servers = set(snap_meta["servers"])
    sids = [d for d in sorted(os.listdir(artifacts_dir)) if d in snap_servers]
    if not sids:
        raise EvaluationError("no server in the snapshot has a model")
    models = load_models(artifacts_dir, sids)
    labels, unlabelled, info = _read_labels(labels_dir, split)
    info["static_rules"] = rules_info
    report = build_report(split, snapshot_path, df, snap_meta, models, labels, unlabelled, info, final, setting,
                          rules=rules, zscore_settings=zscore_settings, revision=revision)

    text = json.dumps(report, sort_keys=True, indent=1, allow_nan=False) + "\n"
    stem = os.path.splitext(os.path.basename(snapshot_path))[0]
    out = os.path.join(results_dir, f"{split}-{stem}" + ("-final" if final else "")
                       + (f"-{revision}" if revision else ""))
    path = os.path.join(out, "report.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            if f.read() != text:
                raise EvaluationError(f"{path} exists with different content: inputs or code changed. "
                                      "Keep the old report; move it away only on purpose.")
        status = "reproduced"
    else:
        os.makedirs(out, exist_ok=True)
        for name, body in (("report.json", text), ("report.md", R.render_markdown(report))):
            with open(os.path.join(out, name), "w", encoding="utf-8", newline="\n") as f:
                f.write(body)
        status = "written"

    record = {"run_utc": datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds"),
              "report": os.path.relpath(path, results_dir).replace(os.sep, "/"), "status": status,
              "report_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(), "git": _git()}
    os.makedirs(results_dir, exist_ok=True)
    with open(os.path.join(results_dir, "runs.jsonl"), "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(record, sort_keys=True) + "\n")
    if final:
        with open(lock, "x", encoding="utf-8", newline="\n") as f:
            json.dump(record, f, sort_keys=True, indent=1)
            f.write("\n")
    return out, status


def _same_setting(a, b) -> bool:
    return (float(a[0]), float(a[1]), int(a[2])) == (float(b[0]), float(b[1]), int(b[2]))


def check_locked_settings(setting, zscore_settings: dict, locked_path: str = LOCKED_SETTINGS_FILE) -> None:
    """The final run must use exactly the settings locked on dev (D29), for every detector."""
    try:
        with open(locked_path, encoding="utf-8") as f:
            locked = json.load(f)
    except FileNotFoundError:
        raise EvaluationError(f"{locked_path} is missing: lock the settings on dev first") from None
    wrong = [] if _same_setting(setting, locked["lstm"]) else [f"LSTM {setting} (locked {locked['lstm']})"]
    wrong += [f"z-score {v} {zscore_settings[v]} (locked {locked['zscore'][v]})" for v in Z_COLUMNS
              if not _same_setting(zscore_settings[v], locked["zscore"][v])]
    if wrong:
        raise EvaluationError("the final run must use the settings locked on dev in "
                              f"{os.path.basename(locked_path)}: " + "; ".join(wrong))


def parse_setting(text: str) -> tuple:
    """'P,M,K' -> (percentile, margin, k)."""
    try:
        p_, m_, k_ = text.split(",")
        return float(p_), float(m_), int(k_)
    except ValueError as e:
        raise EvaluationError(f"setting {text!r}: expected P,M,K, e.g. 95,1.0,2") from e


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Stage 2 offline evaluation of the frozen LSTM models")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("snapshot", help="read the evaluation period once (read-only) into eval/snapshots/")
    p.add_argument("--split", required=True, choices=["dev", "test"])
    p.add_argument("--until", required=True, help="end of the period, naive UTC, e.g. 2026-12-10T07:00:00")
    p = sub.add_parser("run", help="score a snapshot and write the report")
    p.add_argument("--split", required=True, choices=["dev", "test"])
    p.add_argument("--snapshot", required=True)
    p.add_argument("--final", action="store_true", help="test split only: the one final evaluation")
    p.add_argument("--setting", help="P,M,K, e.g. 95,1.0,2 (required with --final)")
    p.add_argument("--zscore-setting", action="append", default=[],
                   help="VARIANT=P,M,K, e.g. floor=99,1.5,2; with --final, once per variant: "
                        + ", ".join(Z_COLUMNS) + " (each variant's own setting locked on dev)")
    p.add_argument("--revision", help="write a new report version next to the old one, e.g. r2")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "snapshot":
            path, meta = make_snapshot(args.split, datetime.fromisoformat(args.until))
            print(f"snapshot {path}: {meta['rows']} rows, sha256 {meta['csv_sha256']}, "
                  f"{len(meta['metric_rules'])} approved METRIC_THRESHOLD rules")
            return 0
        setting = parse_setting(args.setting) if args.setting else None
        zscore_settings = {}
        for item in args.zscore_setting:
            variant, _, value = item.partition("=")
            if variant not in Z_COLUMNS or variant in zscore_settings:
                raise EvaluationError(f"--zscore-setting {item!r}: expected one of {', '.join(Z_COLUMNS)}, once each")
            zscore_settings[variant] = parse_setting(value)
        out, status = run_evaluation(args.split, args.snapshot, final=args.final, setting=setting,
                                     zscore_settings=zscore_settings or None, revision=args.revision)
        print(f"{status}: {out}")
        return 0
    except (EvaluationError, SnapshotError, B.RuleError) as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
