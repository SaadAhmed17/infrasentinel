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

Usage (from apps/ai-service, venv active):
    python eval/evaluate.py snapshot --split dev --until 2026-12-10T07:00:00
    python eval/evaluate.py run --split dev --snapshot eval/snapshots/dev-20261210T070000.csv
    python eval/evaluate.py run --split test --snapshot <file> --final --setting 95,1.0,2

Nothing here writes to the database or to artifacts/, and nothing trains.
"""

import argparse
import hashlib
import itertools
import json
import os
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

import eval_report as R
import inject_faults
import scoring as S

import inference
import lstm_config as C

SNAPSHOT_DIR = os.path.join(EVAL_DIR, "snapshots")
SNAPSHOT_COLUMNS = ["serverId", "timestamp", *C.FEATURE_COLUMNS]


class SnapshotError(Exception):
    pass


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


def _normalise(df: pd.DataFrame) -> pd.DataFrame:
    df = df[SNAPSHOT_COLUMNS].copy()
    df["timestamp"] = inference._to_naive_utc(df["timestamp"])
    for col in C.FEATURE_COLUMNS:
        df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")
    return df.sort_values(["serverId", "timestamp"], kind="stable").reset_index(drop=True)


def save_snapshot(df: pd.DataFrame, path: str, start: datetime, end: datetime) -> dict:
    """Write the CSV and its sidecar (path + '.json'). Refuses to overwrite."""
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


def replay_server(artifacts: dict, df: pd.DataFrame, score_after: datetime | None = None) -> pd.DataFrame:
    """Reconstruction error for every reading live scoring would have scored.

    df: one server's rows, oldest first (snapshot columns). Rows at or before
    score_after only give context to the first windows; they are not scored.
    A reading with a missing feature gets no score of its own (live scoring would
    only repeat the score of the window before it).
    Returns columns timestamp, error, first_row, end_row (one row per scored reading;
    first_row and end_row are the window's first and last row positions in df sorted
    by timestamp, as live_checks() needs them)."""
    features, window = artifacts["features"], artifacts["config"]["window_size"]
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
                             "first_row": pd.Series(dtype=int), "end_row": pd.Series(dtype=int)})
    values = inference.model_input(artifacts, rows)
    errors = [inference.window_error(artifacts, values[j - window + 1:j + 1]) for j in ends]
    return pd.DataFrame({"timestamp": stamps.iloc[ends].to_numpy(), "error": errors,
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
    Sub-second effects (the order of rules inside one tick, insert latency) are ignored.
    Returns columns timestamp (check time), error, valid_until (= the next check)."""
    df = _sorted(df)
    times = inference._to_naive_utc(df["timestamp"]).to_numpy()
    valid_pos = np.flatnonzero(df[artifacts["features"]].notna().all(axis=1).to_numpy())
    by_end = {int(e): (err, int(f)) for e, err, f in zip(replay["end_row"], replay["error"], replay["first_row"])}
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
    res = pd.DataFrame(out, columns=["timestamp", "error"])
    res["timestamp"] = pd.to_datetime(res["timestamp"])
    res["valid_until"] = res["timestamp"] + step
    return res


def reading_scores(df: pd.DataFrame, replay: pd.DataFrame) -> pd.DataFrame:
    """Per-reading view (secondary table): each reading's score counts until the next
    reading arrives, and for at most MAX_GAP_SECONDS.
    Returns columns timestamp, error, valid_until."""
    times = inference._to_naive_utc(_sorted(df)["timestamp"]).reset_index(drop=True)
    ends = replay["end_row"].to_numpy()
    nxt = pd.Series([times.iloc[e + 1] if e + 1 < len(times) else pd.NaT for e in ends], dtype="datetime64[ns]")
    cap = pd.to_datetime(replay["timestamp"]).reset_index(drop=True) + pd.Timedelta(seconds=C.MAX_GAP_SECONDS)
    return pd.DataFrame({"timestamp": pd.to_datetime(replay["timestamp"]).to_numpy(),
                         "error": replay["error"].to_numpy(),
                         "valid_until": nxt.where(nxt < cap, cap).to_numpy()})


# ---------------------------------------------------------------------------
# Run (M3c)
# ---------------------------------------------------------------------------
RESULTS_DIR = os.path.join(EVAL_DIR, "results")
SNAPSHOT_CONTEXT = timedelta(minutes=20)  # rows before T0 that only give the first windows context
CODE_FILES = ("eval/evaluate.py", "eval/scoring.py", "eval/eval_report.py", "eval/inject_faults.py",
              "inference.py", "lstm_config.py", "model.py")
MODEL_FILES = ("config.json", "model.pt", "scaler.pkl", "prepared/val_sequences.npy")
LIVE_SETTING = (C.THRESHOLD_PERCENTILE, C.THRESHOLD_MARGIN, 1)  # live today: P95 x 1.0, alert on one check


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
    return out


def make_snapshot(split: str, until: datetime, artifacts_dir: str = C.ARTIFACTS_DIR,
                  out_dir: str = SNAPSHOT_DIR, fetch=fetch_metrics) -> tuple[str, dict]:
    """Read the evaluation period once (read-only) into eval/snapshots/<split>-<until>.csv."""
    sids = [d for d in sorted(os.listdir(artifacts_dir)) if os.path.isfile(os.path.join(artifacts_dir, d, "config.json"))]
    t0 = []
    for sid in sids:
        with open(os.path.join(artifacts_dir, sid, "config.json"), encoding="utf-8") as f:
            t0.append(pd.Timestamp(json.load(f)["data"]["data_end"]))
    start = min(t0) - SNAPSHOT_CONTEXT
    until = pd.Timestamp(until)
    path = os.path.join(out_dir, f"{split}-{until:%Y%m%dT%H%M%S}.csv")
    return path, save_snapshot(fetch(sids, start.to_pydatetime(), until.to_pydatetime()), path, start, until)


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


def _summary(p, m, k, res: dict) -> dict:
    fa = res["false_alarms"]
    return {"percentile": p, "margin": m, "k": k, "key": setting_key(p, m, k), "thresholds": res["thresholds"],
            "recall": res["recall"], "high_recall": res["recall_by_intensity"].get("high"),
            "median_delay_s": res["median_delay_s"], "alerts": fa["alerts"], "alarms": fa["alarms"],
            "normal_hours": fa["normal_hours"], "false_alarms_per_server_day": fa["per_server_day"],
            "benign": res["benign"], "counts": res["counts"], "criteria": S.check_criteria(res)}


def build_report(split: str, snap_path: str, df: pd.DataFrame, snap_meta: dict, models: dict,
                 labels: list[dict], unlabelled: list[dict], input_info: dict, final: bool, setting=None) -> dict:
    end = pd.Timestamp(snap_meta["end_inclusive"])
    t0_iso = {sid: m["t0"].isoformat() for sid, m in models.items()}
    problems = inject_faults.validate_rows(labels, t0_iso)
    if problems:
        raise EvaluationError("labels do not validate: " + "; ".join(problems[:5]))

    checks, readings, row_times, ranges = {}, {}, {}, {}
    for sid, m in models.items():
        sdf = df[df["serverId"] == sid]
        replay = replay_server(m["art"], sdf, score_after=m["t0"])
        checks[sid] = live_checks(m["art"], sdf, replay, m["t0"], end)
        readings[sid] = reading_scores(sdf, replay)
        row_times[sid] = list(sdf["timestamp"])
        ranges[sid] = (m["t0"], end)

    cells = [tuple(setting)] if setting else list(itertools.product(S.GRID_PERCENTILES, S.GRID_MARGINS, S.GRID_K))
    main, secondary = [], []
    for p, m_, k in cells:
        thr = {sid: S.threshold_for(m["val_errors"], p, m_) for sid, m in models.items()}
        main.append({"percentile": p, "margin": m_, "k": k, "result": S.evaluate_setting(
            labels, unlabelled, row_times, checks, thr, k, ranges)})
        secondary.append({"percentile": p, "margin": m_, "k": k, "result": S.evaluate_setting(
            labels, unlabelled, row_times, readings, thr, k, ranges)})

    candidate = None if setting else S.pick_candidate(main)
    detail_cells = [c for c in main if (c["percentile"], c["margin"], c["k"]) == LIVE_SETTING or c is candidate]
    if setting:
        detail_cells = main
    coverage_from = detail_cells[0]["result"]["events"] if detail_cells else main[0]["result"]["events"]
    names = {sid: m["name"] for sid, m in models.items()}
    return {
        "schema": 1, "split": split, "final": final,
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
        "grid": ({"locked": list(setting)} if setting else
                 {"percentiles": list(S.GRID_PERCENTILES), "margins": list(S.GRID_MARGINS), "k": list(S.GRID_K)}),
        "server_names": names,
        "main": {"view": "live rule-engine checks every 30 s",
                 "cells": [_summary(c["percentile"], c["margin"], c["k"], c["result"]) for c in main],
                 "candidate": setting_key(candidate["percentile"], candidate["margin"], candidate["k"])
                 if candidate else None,
                 "live_setting": setting_key(*LIVE_SETTING),
                 "details": {setting_key(c["percentile"], c["margin"], c["k"]): c["result"] for c in detail_cells}},
        "secondary": {"view": "every reading (about every 12 s)",
                      "cells": [_summary(c["percentile"], c["margin"], c["k"], c["result"]) for c in secondary]},
        "coverage": [{k_: e[k_] for k_ in ("id", "server_name", "kind", "fault_type", "intensity", "status", "reason")}
                     for e in coverage_from],
        "assumptions": R.ASSUMPTIONS,
        "limitations": R.limitations({names[s]: len(m["val_errors"]) for s, m in models.items()}),
    }


def run_evaluation(split: str, snapshot_path: str, *, artifacts_dir: str = C.ARTIFACTS_DIR,
                   labels_dir: str = C.LABELS_DIR, results_dir: str = RESULTS_DIR,
                   final: bool = False, setting=None) -> tuple[str, str]:
    """Write <results>/<split>-<snapshot>/report.json + report.md. Returns (dir, status):
    status "written", or "reproduced" when an identical report was already there."""
    if split == "test" and not final:
        raise EvaluationError("--split test needs --final: the test set is evaluated once, with the locked setting")
    if final and split != "test":
        raise EvaluationError("--final is only for the test split")
    if final and not setting:
        raise EvaluationError("--final needs --setting P,M,K (the setting locked on dev)")
    lock = os.path.join(results_dir, f"{split}.final.lock")
    if final and os.path.exists(lock):
        raise EvaluationError(f"{lock} exists: the final {split} evaluation has already been run")

    df, snap_meta = load_snapshot(snapshot_path)
    snap_servers = set(snap_meta["servers"])
    sids = [d for d in sorted(os.listdir(artifacts_dir)) if d in snap_servers]
    if not sids:
        raise EvaluationError("no server in the snapshot has a model")
    models = load_models(artifacts_dir, sids)
    labels, unlabelled, info = _read_labels(labels_dir, split)
    report = build_report(split, snapshot_path, df, snap_meta, models, labels, unlabelled, info, final, setting)

    text = json.dumps(report, sort_keys=True, indent=1, allow_nan=False) + "\n"
    stem = os.path.splitext(os.path.basename(snapshot_path))[0]
    out = os.path.join(results_dir, f"{split}-{stem}" + ("-final" if final else ""))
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
    args = ap.parse_args(argv)
    try:
        if args.cmd == "snapshot":
            path, meta = make_snapshot(args.split, datetime.fromisoformat(args.until))
            print(f"snapshot {path}: {meta['rows']} rows, sha256 {meta['csv_sha256']}")
            return 0
        setting = None
        if args.setting:
            p_, m_, k_ = args.setting.split(",")
            setting = (float(p_), float(m_), int(k_))
        out, status = run_evaluation(args.split, args.snapshot, final=args.final, setting=setting)
        print(f"{status}: {out}")
        return 0
    except (EvaluationError, SnapshotError) as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
