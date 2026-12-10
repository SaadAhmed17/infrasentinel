"""Read-only: for each detected fault, was the detector's score already over its threshold in the
3 minutes before the fault started (then the 'detection' is not caused by the fault)."""
import json
import os
import sys
from collections import Counter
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
sids = sorted(report["models"])
models = E.load_models(E.FROZEN_MODELS_DIR, sids)
labels, _, _ = E._read_labels(C.LABELS_DIR, "dev")
det = {"LSTM live P95x1 k1": report["main"]["details"]["P95 x1 k=1"],
       "LSTM cand P99x1.5 k1": report["main"]["details"]["P99 x1.5 k=1"],
       "z cand P95x1 k3": report["baselines"]["zscore"]["variants"]["floor"]["main"]["details"]["P95 x1 k=3"]}
rep = {sid: E.replay_server(models[sid]["art"], E._sorted(df[df.serverId == sid]), score_after=models[sid]["t0"])
       for sid in sids}
for name, d in det.items():
    found = {e["id"]: e for e in d["events"]}
    total, pre, genuine = 0, Counter(), Counter()
    tot_type = Counter()
    for e in S.label_events(labels):
        if e["kind"] != "fault" or found[e["id"]]["status"] != "complete":
            continue
        tot_type[e["fault_type"]] += 1
        if not found[e["id"]]["detected"]:
            continue
        sid, t = e["server_id"], d["thresholds"][e["server_id"]]
        if name.startswith("z"):
            m = models[sid]
            sdf = E._sorted(df[df.serverId == sid])
            seg = sdf[(sdf.timestamp >= e["start"] - pd.Timedelta(minutes=3)) & (sdf.timestamp < e["start"])]
            seg = seg.dropna(subset=FEATS)
            st = m["zscore"]["stats"]
            s = (np.abs(inference.model_input(m["art"], seg) - st["mean"]) / st["std_used"]["floor"]).max(axis=1)
        else:
            r = rep[sid]
            s = r[(r.timestamp >= e["start"] - pd.Timedelta(minutes=3)) & (r.timestamp < e["start"])]["error"].to_numpy()
        total += 1
        if len(s) and np.mean(s > t) >= 0.5:
            pre[e["fault_type"]] += 1
        else:
            genuine[e["fault_type"]] += 1
    print(f"{name}: {total} detected; already over threshold before the fault: {sum(pre.values())} {dict(pre)}")
    print(f"   detections not explained by the pre-fault state: {sum(genuine.values())}/36 "
          + ", ".join(f"{k} {genuine[k]}/{tot_type[k]}" for k in sorted(tot_type)))
