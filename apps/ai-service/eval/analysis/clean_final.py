"""
Clean-training-data analysis, part 2 (read-only).

For each VM:
- how much of the timestamped load_variation.sh run the calibrated rule finds,
  and how much the earlier "strict" rule (cpu>=80 | procs>=340 | disk>=100 MB/s) overlaps;
- usable training hours left after exclusion list A (eval/exclusions.json) and
  after A + B (A plus every other calibrated-rule hit, +/-10 min). B was rejected.

Run from apps/ai-service with the venv active:
    python eval/analysis/clean_final.py
"""

import json
import os

import pandas as pd
from final_analysis import (
    AI_DIR,
    VMS,
    clean_rows,
    detect_all,
    load_vm,
    runs,
    training_range,
)

EXCLUSIONS = os.path.join(AI_DIR, "eval", "exclusions.json")
# The one load_variation.sh run with timestamps: first log line -> log last write (UTC).
LOG_WINDOW = {
    "VM1": ("2026-08-15 18:24:41", "2026-08-16 06:01:13"),
    "VM2": ("2026-08-15 18:24:13", "2026-08-16 06:11:44"),
    "VM3": ("2026-08-15 18:12:50", "2026-08-16 06:11:24"),
}
NO_BUFFER = pd.Timedelta(0)


def list_a(server_id: str) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """Training-data ranges from exclusions.json for one server (buffer already included)."""
    with open(EXCLUSIONS) as f:
        ranges = json.load(f)["ranges"]
    return [(pd.Timestamp(r["start"]), pd.Timestamp(r["end"])) for r in ranges
            if r["scope"] == "training_data" and r["server_id"] in (server_id, "all")]


def main():
    for vm, (_, sid, name) in VMS.items():
        df = load_vm(sid)
        t0, t1 = training_range(sid)
        train = df[(df.timestamp >= t0) & (df.timestamp <= t1)].reset_index(drop=True)
        plateaus = detect_all(df)

        lw0, lw1 = map(pd.Timestamp, LOG_WINDOW[vm])
        in_log = plateaus[(plateaus.start >= lw0) & (plateaus.end <= lw1)
                          & plateaus.kind.isin(["vm", "hdd", "combined", "cpu2"])]
        strict = (df.cpuUsage >= 80) | (df.processCount >= 340) | (df.diskWriteRate.fillna(0) >= 1e8)
        strict_runs = [(df.timestamp.iat[a], df.timestamp.iat[b])
                       for a, b in runs(strict.values, 0) if b - a + 1 >= 6]
        caught = sum(any(a <= r.end and b >= r.start for a, b in strict_runs) for r in in_log.itertuples())
        print(f"\n== {vm} {name}: logged script run: calibrated rule finds {len(in_log)} bursts "
              f"{in_log.kind.value_counts().to_dict()}; old strict rule overlaps {caught}/{len(in_log)}")

        a_ranges = list_a(sid)
        hits = plateaus[(plateaus.start >= t0) & (plateaus.end <= t1)
                        & plateaus.kind.isin(["vm", "combined", "hdd", "cpu2"])]
        b_hits = [(r.start, r.end) for r in hits.itertuples()
                  if not any(s <= r.start and r.end <= e for s, e in a_ranges)]

        base = clean_rows(train, [], NO_BUFFER)
        a_rows = clean_rows(train, a_ranges, NO_BUFFER)
        mask_a = pd.Series(False, index=train.index)
        for s, e in a_ranges:
            mask_a |= (train.timestamp >= s) & (train.timestamp <= e)
        ab_rows = clean_rows(train[~mask_a].reset_index(drop=True), b_hits)
        print(f"   usable rows as trained: {base} ({base / 360:.1f} h)")
        print(f"   A) exclusions.json list A:           {a_rows} rows = {a_rows / 360:.1f} h  >=4320? {a_rows >= 4320}")
        print(f"   A+B) plus other rule hits (+/-10 m): {ab_rows} rows = {ab_rows / 360:.1f} h  >=4320? {ab_rows >= 4320}")


if __name__ == "__main__":
    main()
