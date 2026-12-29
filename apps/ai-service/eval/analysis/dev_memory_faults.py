"""Read-only: memory level during memory faults vs the training memory range, per VM."""
import json
import os
import sys
from pathlib import Path

AI = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, AI)
sys.path.insert(0, os.path.join(AI, "eval"))
import evaluate as E
import numpy as np
import pandas as pd
import scoring as S
from baseline_zscore import rows_from_windows

import lstm_config as C

df, _ = E.load_snapshot(os.path.join(AI, "eval", "snapshots", "dev-20261210T070000.csv"))
report = json.loads(Path(os.path.join(AI, "eval", "results", "dev-dev-20261210T070000", "report.json")).read_text(encoding="utf-8"))
sids = sorted(report["models"])
models = E.load_models(E.FROZEN_MODELS_DIR, sids)
labels, _, _ = E._read_labels(C.LABELS_DIR, "dev")
j = list(C.FEATURE_COLUMNS).index("memUsage")
for sid in sids:
    m = models[sid]
    tr, _ = rows_from_windows(np.load(os.path.join(m["dir"], "prepared", "train_sequences.npy")))
    mem = m["art"]["scaler"].inverse_transform(tr)[:, j]
    st = m["zscore"]["stats"]
    mean_n = m["art"]["scaler"].inverse_transform(st["mean"][None, :])[0, j]
    std_n = st["std_native"][j]
    q = np.percentile(mem, [5, 50, 95])
    print(f"{m['name']}: training mem P5 {q[0]:.1f} P50 {q[1]:.1f} P95 {q[2]:.1f} max {mem.max():.1f}; "
          f"z mean {mean_n:.1f} std {std_n:.1f}")
    sdf = df[df.serverId == sid]
    for e in S.label_events(labels):
        if e["server_id"] != sid or e["kind"] != "fault" or e["fault_type"] not in ("memory", "memory_ramp"):
            continue
        before = sdf[(sdf.timestamp >= e["start"] - pd.Timedelta(minutes=3)) & (sdf.timestamp < e["start"])].memUsage
        during = sdf[(sdf.timestamp >= e["start"]) & (sdf.timestamp <= e["end"])].memUsage
        peak = during.max()
        print(f"   {e['id']} {e['fault_type']:11s} {e['intensity']:4s} mem {before.median():5.1f} -> {peak:5.1f} "
              f"(+{peak - before.median():4.1f} pts); peak at training P{np.mean(mem <= peak) * 100:.0f}; "
              f"z before {abs(before.median() - mean_n) / std_n:.2f}, z at peak {abs(peak - mean_n) / std_n:.2f}")
