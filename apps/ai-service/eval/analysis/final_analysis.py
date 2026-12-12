"""
Clean-training-data analysis, part 1 (read-only).

Matches the stress-ng commands logged in each VM's shell history
(eval/evidence/server{1,2,3}.txt) to stress plateaus in the Metric table, in
history order, and lists where the calibrated stress-detection rule fires inside
each live model's training range.

The calibrated rule is described in docs/TECHNICAL_DECISIONS.md. Nothing here
writes to the database or touches models.

Run from apps/ai-service with the venv active:
    python eval/analysis/final_analysis.py
"""

import json
import os
import re
import sys
import warnings

import numpy as np
import pandas as pd

AI_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
EVIDENCE_DIR = os.path.join(AI_DIR, "eval", "evidence")
sys.path.insert(0, AI_DIR)

import lstm_config as C
from data_pipeline import load_metrics_for_server
from preprocess import (
    clean_and_transform,
    select_features,
    split_into_segments,
)

warnings.filterwarnings("ignore", category=RuntimeWarning)

VMS = {
    "VM1": ("server1", "7a46cf07-104b-41c3-b7e0-9039a899c63f", "InfraServer01"),
    "VM2": ("server2", "1015919d-0c86-43e5-944c-017522a1d4f8", "InfraServer02"),
    "VM3": ("server3", "b7a48c13-f663-49d9-b37b-4fb3e817eb1f", "InfraServer03"),
}
# load_variation.sh activity per VM (UTC, no buffer): first script-signature burst
# after the script was created -> load_variation.log last-modified time.
SCRIPT = {
    "VM1": ("2026-08-08 20:11:57", "2026-08-16 06:01:13"),
    "VM2": ("2026-08-09 09:53:49", "2026-08-16 06:11:44"),
    "VM3": ("2026-08-09 09:07:15", "2026-08-16 06:11:24"),
}
BUF = pd.Timedelta(minutes=10)


def runs(flag, tol: int):
    """(start, end) index pairs of True runs, allowing up to `tol` False readings inside a run."""
    out, start, last, misses = [], None, None, 0
    for i, f in enumerate(flag):
        if f:
            if start is None:
                start = i
            last, misses = i, 0
        elif start is not None:
            misses += 1
            if misses > tol:
                out.append((start, last))
                start, misses = None, 0
    if start is not None:
        out.append((start, last))
    return out


def load_vm(server_id: str) -> pd.DataFrame:
    df = load_metrics_for_server(server_id)
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    return df


def training_range(server_id: str):
    with open(os.path.join(C.ARTIFACTS_DIR, server_id, "config.json")) as f:
        data = json.load(f)["data"]
    return pd.Timestamp(data["data_start"]), pd.Timestamp(data["data_end"])


def detect_all(df: pd.DataFrame) -> pd.DataFrame:
    """Calibrated stress-detection rule: one row per detected plateau."""
    gap = df["timestamp"].diff().dt.total_seconds().fillna(9999)
    seg = (gap > 30).cumsum()
    startup = df.groupby(seg).cumcount() < 3  # agent / VM start-up spikes
    base = (df.set_index("timestamp")["memUsage"].where(~startup.values)
            .rolling("40min", min_periods=6).quantile(0.05).values)
    mem_rise = (df["memUsage"] - base).fillna(0)
    cpu, disk = df["cpuUsage"], df["diskWriteRate"].fillna(0)
    flags = {
        "vm": (mem_rise >= 10) & cpu.between(40, 65) & ~startup,      # --vm 1: one core busy + memory step
        "combined": (mem_rise >= 15) & (cpu >= 90) & ~startup,       # --cpu 2 --vm 1 --vm-bytes 800M
        "hdd": (disk >= 50e6) & ~startup,                            # --hdd
        "cpu2": (cpu >= 90) & (mem_rise < 10) & ~startup,            # --cpu 2
        "cpu1": cpu.between(47, 56) & (mem_rise < 10) & (disk < 30e6) & ~startup,  # NOT usable: too common
    }
    min_len = {"vm": 6, "combined": 3, "hdd": 6, "cpu2": 6, "cpu1": 6}
    dip_tol = {"vm": 2, "combined": 1, "hdd": 2, "cpu2": 1, "cpu1": 1}
    rows = []
    for kind, flag in flags.items():
        for a, b in runs(flag.values, dip_tol[kind]):
            if seg.iat[a] != seg.iat[b] or b - a + 1 < min_len[kind]:
                continue
            rows.append({
                "kind": kind,
                "start": df["timestamp"].iat[a],
                "end": df["timestamp"].iat[b],
                "dur": (df["timestamp"].iat[b] - df["timestamp"].iat[a]).total_seconds() + 10,
                "memD": float(mem_rise.iloc[a:b + 1].median()),
            })
    return pd.DataFrame(rows).sort_values("start").reset_index(drop=True)


def logged_runs(path: str) -> list[dict]:
    """stress-ng commands from a grep -n of ~/.bash_history, in history order."""
    out = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            m = re.match(r"^(\d+):(stress-ng .*--timeout (\d+)s)", line.strip())
            if not m:
                continue
            cmd = m.group(2)
            if "--vm" in cmd and "--cpu" in cmd:
                kind = "combined"
            elif "--vm" in cmd:
                kind = "vm"
            elif "--hdd" in cmd:
                kind = "hdd"
            elif "--cpu 2" in cmd:
                kind = "cpu2"
            else:
                kind = "cpu1"
            out.append({"line": int(m.group(1)), "kind": kind, "dur": int(m.group(3)), "cmd": cmd})
    return out


def compatible(run: dict, plateau: dict) -> bool:
    if run["kind"] != plateau["kind"]:
        return False
    # 512 MB on a ~2 GB VM is a ~20-27 point step; load_variation bursts are 12-16.
    if run["kind"] == "vm" and plateau["memD"] < 18:
        return False
    return abs(plateau["dur"] - run["dur"]) <= max(30, 0.15 * run["dur"])


def lcs(logged: list[dict], plateaus: list[dict]) -> list[tuple[int, int]]:
    """Order-preserving maximum matching of logged runs to plateaus (no forced matches)."""
    n, m = len(logged), len(plateaus)
    dp = np.zeros((n + 1, m + 1), int)
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            take = dp[i + 1, j + 1] + 1 if compatible(logged[i], plateaus[j]) else 0
            dp[i, j] = max(dp[i + 1, j], dp[i, j + 1], take)
    i = j = 0
    pairs = []
    while i < n and j < m:
        if compatible(logged[i], plateaus[j]) and dp[i, j] == dp[i + 1, j + 1] + 1:
            pairs.append((i, j))
            i += 1
            j += 1
        elif dp[i + 1, j] >= dp[i, j + 1]:
            i += 1
        else:
            j += 1
    return pairs


def clean_rows(df: pd.DataFrame, windows, buffer=BUF) -> int:
    """Usable gap-free rows left after removing `windows` (+/- buffer), counted like preprocess.py."""
    ts = df["timestamp"]
    mask = pd.Series(False, index=df.index)
    for s, e in windows:
        mask |= (ts >= s - buffer) & (ts <= e + buffer)
    keep = df[~mask].reset_index(drop=True)
    feats, _ = select_features(df)
    segs = [s for s in split_into_segments(clean_and_transform(keep, feats)) if len(s) >= C.WINDOW_SIZE]
    return sum(len(s) for s in segs)


def main():
    for vm, (fname, sid, name) in VMS.items():
        t0, t1 = training_range(sid)
        df = load_vm(sid)
        plateaus = detect_all(df)
        s0, s1 = map(pd.Timestamp, SCRIPT[vm])
        in_script = (plateaus.start >= s0 - BUF) & (plateaus.end <= s1 + BUF)
        outside = plateaus[~in_script].reset_index(drop=True)
        logged = logged_runs(os.path.join(EVIDENCE_DIR, f"{fname}.txt"))
        pairs = dict(lcs(logged, outside.to_dict("records")))

        print(f"\n==================== {vm} {name} ({len(logged)} logged stress-ng runs) ====================")
        for i, r in enumerate(logged):
            if i in pairs:
                p = outside.iloc[pairs[i]]
                note = "  (cpu1 signature is too common: treat as coincidence)" if r["kind"] == "cpu1" else ""
                print(f"  L{r['line']:<4d} {r['kind']:8s} {r['dur']:5d}s -> MATCH "
                      f"{p.start:%Y-%m-%d %H:%M:%S} ~{p.dur:.0f}s (mem+{p.memD:.0f}){note}")
            else:
                print(f"  L{r['line']:<4d} {r['kind']:8s} {r['dur']:5d}s -> unmatched")
        print(f"  matched {len(pairs)}/{len(logged)}")

        hits = outside[(outside.start >= t0) & (outside.end <= t1)]
        print("  calibrated-rule hits in training range outside script window: "
              + ", ".join(f"{k}={int((hits.kind == k).sum())}" for k in ["vm", "combined", "hdd", "cpu2", "cpu1"]))
        for r in hits[hits.kind.isin(["vm", "combined", "hdd", "cpu2"])].itertuples():
            print(f"     {r.kind:8s} {r.start:%Y-%m-%d %H:%M:%S} ~{r.dur:5.0f}s mem+{r.memD:4.1f}")


if __name__ == "__main__":
    main()
