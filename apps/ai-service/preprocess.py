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

Stage 2 addition: rows inside the stress-test periods listed in
eval/exclusions.json are dropped before anything else, and each removed period
is treated as a gap, so no training or validation window spans it.
Stage 2 M2: the same applies to every labelled evaluation period and every fault
that ran without a label (eval/labels/), each with a 10-minute buffer.
"""

import glob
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


Range = tuple[pd.Timestamp, pd.Timestamp]


# ----------------------------------------------------------------------------
# Training-data exclusions (known stress-test periods)
# ----------------------------------------------------------------------------
def load_exclusions(path: str = C.EXCLUSIONS_FILE) -> dict[str, list[Range]]:
    """
    Read eval/exclusions.json into {server_id: [(start, end), ...]}.
    Every scope applies (including "exclude from future retrains"); server_id "all"
    applies to every server. A malformed range raises instead of being skipped,
    so a broken file can never silently let stress data into training.
    """
    with open(path) as f:
        ranges = json.load(f)["ranges"]
    out: dict[str, list[Range]] = {}
    for i, r in enumerate(ranges):
        if r.get("scope") not in C.EXCLUSION_SCOPES:
            raise ValueError(f"exclusion range {i}: unknown scope {r.get('scope')!r}")
        start, end = pd.Timestamp(r["start"]), pd.Timestamp(r["end"])
        if start.tzinfo is not None or end.tzinfo is not None:
            raise ValueError(f"exclusion range {i}: timestamps must be naive UTC")
        if end < start:
            raise ValueError(f"exclusion range {i}: end {end} is before start {start}")
        out.setdefault(r["server_id"], []).append((start, end))
    return out


def _naive_range(start: str, end: str, where: str, buffer: pd.Timedelta) -> Range:
    s, e = pd.Timestamp(start), pd.Timestamp(end)
    if s.tzinfo is not None or e.tzinfo is not None:
        raise ValueError(f"{where}: timestamps must be naive UTC")
    if e < s:
        raise ValueError(f"{where}: end {e} is before start {s}")
    return s - buffer, e + buffer


def load_label_exclusions(labels_dir: str = C.LABELS_DIR,
                          buffer_minutes: float = C.LABEL_BUFFER_MINUTES,
                          kinds: set[str] | None = None) -> dict[str, list[Range]]:
    """
    Stage 2 M2: every labelled period (fault, benign-busy or normal; dev or test) and every
    fault that ran without a label becomes an excluded range with a buffer on both sides.
    Labels are evaluation data: a model trained on them would be scored on its own
    training data. Times are API time, the clock that stamps Metric.timestamp.
    A malformed row raises instead of being skipped.
    kinds: only labels of these kinds (e.g. {"fault"} for a live candidate model, which
    may learn the normal and benign periods; owner decision 2026-12-11). Unlabelled
    fault load is always excluded.
    """
    buffer = pd.Timedelta(minutes=buffer_minutes)
    out: dict[str, list[Range]] = {}
    for path in sorted(glob.glob(os.path.join(labels_dir, "*.jsonl"))):
        name = os.path.basename(path)
        if name in C.NOT_LABEL_FILES:
            continue
        with open(path, encoding="utf-8") as f:
            for n, line in enumerate(f, 1):
                if not line.strip():
                    continue
                row = json.loads(line)
                where = f"{name} line {n}"
                try:
                    sid, start, end = row["server_id"], row["start_api_utc"], row["end_api_utc"]
                except KeyError as e:
                    raise ValueError(f"{where}: missing {e}") from None
                if kinds is not None and row.get("kind") not in kinds:
                    continue
                out.setdefault(sid, []).append(_naive_range(start, end, where, buffer))
    for path in sorted(glob.glob(os.path.join(labels_dir, "*unlabelled_load*.json"))):
        with open(path, encoding="utf-8") as f:
            periods = json.load(f)["periods"]
        for i, p in enumerate(periods):
            where = f"{os.path.basename(path)} period {i}"
            out.setdefault(p["server_id"], []).append(
                _naive_range(p["start_api_utc"], p["end_api_utc"], where, buffer))
    return out


def load_training_exclusions(exclusions_file: str = C.EXCLUSIONS_FILE,
                             labels_dir: str = C.LABELS_DIR,
                             label_kinds: set[str] | None = None) -> dict[str, list[Range]]:
    """Exclusion list A plus every labelled (of label_kinds, default all) or
    unlabelled-load evaluation period."""
    out = {sid: list(r) for sid, r in load_exclusions(exclusions_file).items()}
    for sid, ranges in load_label_exclusions(labels_dir, kinds=label_kinds).items():
        out.setdefault(sid, []).extend(ranges)
    return out


def rows_since(df: pd.DataFrame, since: pd.Timestamp | None) -> pd.DataFrame:
    """Only rows with timestamp >= since (naive UTC); all rows when since is None."""
    if since is None or len(df) == 0:
        return df
    return df[pd.to_datetime(df["timestamp"]) >= since].reset_index(drop=True)


def ranges_for(server_id: str, exclusions: dict[str, list[Range]] | None) -> list[Range]:
    """This server's own ranges plus the ranges marked for "all" servers."""
    if not exclusions:
        return []
    return exclusions.get(server_id, []) + exclusions.get("all", [])


def drop_excluded(df: pd.DataFrame, ranges: list[Range]) -> tuple[pd.DataFrame, int]:
    """Remove rows with start <= timestamp <= end (buffers are already in the ranges)."""
    if not ranges or len(df) == 0:
        return df, 0
    ts = pd.to_datetime(df["timestamp"])
    inside = pd.Series(False, index=df.index)
    for start, end in ranges:
        inside |= (ts >= start) & (ts <= end)
    return df[~inside].reset_index(drop=True), int(inside.sum())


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


def split_into_segments(df: pd.DataFrame, cut_ranges: list[Range] | None = None) -> list[pd.DataFrame]:
    """
    Cut the timeline wherever two consecutive readings are > MAX_GAP_SECONDS apart,
    and wherever an excluded range starts between two consecutive readings (so a
    removed period counts as a gap even when it was shorter than MAX_GAP_SECONDS).
    """
    if len(df) == 0:
        return []
    ts = pd.to_datetime(df["timestamp"])
    gaps = ts.diff().dt.total_seconds()
    cut = gaps > C.MAX_GAP_SECONDS
    if cut_ranges:
        starts = np.sort(np.array([s for s, _ in cut_ranges], dtype="datetime64[ns]"))
        # Number of ranges that have started by each reading; if it grows between
        # two readings, a removed period lies between them.
        started = np.searchsorted(starts, ts.to_numpy(dtype="datetime64[ns]"), side="right")
        cut |= pd.Series(np.diff(started, prepend=started[0]) > 0, index=df.index)
    segment_id = cut.cumsum()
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


def prepare_server(df: pd.DataFrame, exclusions: list[Range] | None = None) -> dict:
    """Full preprocessing for one server. Raises on bad or insufficient data."""
    exclusions = exclusions or []
    kept, rows_excluded = drop_excluded(df, exclusions)
    features, availability = select_features(kept)
    clean = clean_and_transform(kept, features)

    segments = [s for s in split_into_segments(
        clean, exclusions) if len(s) >= C.WINDOW_SIZE]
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
        "rows_excluded": rows_excluded,
        "exclusion_ranges": [[str(s), str(e)] for s, e in exclusions],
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


def run_all(server_ids, loader, artifacts_dir: str | None = None,
            exclusions: dict[str, list[Range]] | None = None) -> dict:
    """Prepare every server independently; a failure is recorded, never fatal."""
    report = {}
    for sid in server_ids:
        try:
            prepared = prepare_server(loader(sid), ranges_for(sid, exclusions))
            save_prepared(sid, prepared, artifacts_dir)
            m = prepared["meta"]
            report[sid] = {"status": "prepared", "features": len(m["features"]),
                           "rows_excluded": m["rows_excluded"], "rows_usable": m["rows_usable"],
                           "train_windows": m["train_windows"], "val_windows": m["val_windows"]}
            print(f"[prepared] {sid}: {len(m['features'])} features, "
                  f"{m['rows_excluded']} rows excluded, {m['rows_usable']} usable, "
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


def main(argv=None) -> int:
    import argparse

    from data_pipeline import list_server_ids, load_metrics_for_server

    ap = argparse.ArgumentParser(description="Prepare training windows for every server")
    ap.add_argument("--artifacts-dir", default=C.ARTIFACTS_DIR,
                    help="where to write <server>/prepared/ (e.g. artifacts_candidate for a candidate model)")
    ap.add_argument("--since", help="use only rows from this time on, naive UTC, e.g. 2026-12-07T00:00:00")
    ap.add_argument("--faults-only", action="store_true",
                    help="exclude only fault labels (and unlabelled load), keeping normal and benign periods; "
                         "for a live candidate model, never for a model that is evaluated on those labels")
    args = ap.parse_args(argv)
    since = pd.Timestamp(args.since) if args.since else None
    # A missing exclusions file is an error: training on stress-test data must never happen silently.
    exclusions = load_training_exclusions(label_kinds={"fault"} if args.faults_only else None)
    run_all(list_server_ids(), lambda sid: rows_since(load_metrics_for_server(sid), since),
            artifacts_dir=args.artifacts_dir, exclusions=exclusions)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
