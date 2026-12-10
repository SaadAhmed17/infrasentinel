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

Nothing here writes to the database or to artifacts/, and nothing trains.
"""

import hashlib
import json
import os
import sys
from datetime import datetime, timezone

import numpy as np
import pandas as pd

EVAL_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(EVAL_DIR))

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
