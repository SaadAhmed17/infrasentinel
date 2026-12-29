"""Read-only: for memory faults the z-score candidate (P95 x1 k=3) detected, which feature drove the alarm."""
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

import inference
import lstm_config as C

FEATS = list(C.FEATURE_COLUMNS)
df, meta = E.load_snapshot(os.path.join(AI, "eval", "snapshots", "dev-20261210T070000.csv"))
report = json.loads(Path(os.path.join(AI, "eval", "results", "dev-dev-20261210T070000", "report.json")).read_text(encoding="utf-8"))
det = report["baselines"]["zscore"]["variants"]["floor"]["main"]["details"]["P95 x1 k=3"]
thr = det["thresholds"]
got = {e["id"] for e in det["events"] if e["detected"]}
sids = sorted(report["models"])
models = E.load_models(E.FROZEN_MODELS_DIR, sids)
labels, _, _ = E._read_labels(C.LABELS_DIR, "dev")
for e in S.label_events(labels):
    if e["kind"] != "fault" or e["id"] not in got or e["fault_type"] not in ("memory", "memory_ramp", "cpu", "disk"):
        continue
    m = models[e["server_id"]]
    st = m["zscore"]["stats"]
    sdf = E._sorted(df[df.serverId == e["server_id"]])
    seg = sdf[(sdf.timestamp >= e["start"] - pd.Timedelta(minutes=3))
              & (sdf.timestamp <= e["end"] + pd.Timedelta(seconds=200))].dropna(subset=FEATS)
    z = np.abs(inference.model_input(m["art"], seg) - st["mean"]) / st["std_used"]["floor"]
    t = thr[e["server_id"]]
    over = z.max(axis=1) > t
    before = (seg.timestamp < e["start"]).to_numpy()
    top = [FEATS[i] for i in np.argmax(z[over & ~before], axis=1)]
    print(f"{e['id']} {e['fault_type']:11s} {e['intensity']:4s} {m['name']}: readings over z thr before start "
          f"{over[before].sum()}/{before.sum()}, during/after {over[~before].sum()}/{(~before).sum()}; "
          f"top features while over: {dict(pd.Series(top).value_counts())}")
