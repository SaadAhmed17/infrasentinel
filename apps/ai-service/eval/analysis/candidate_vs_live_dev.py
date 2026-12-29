"""
Sanity check, NOT an unbiased evaluation: the current live models (= the frozen,
evaluated models in eval/frozen_models/) against a retrained candidate in
artifacts_candidate/, on the same dev snapshot, scored with the same harness pieces
(replay, live 30 s checks, eval/scoring.py) from the frozen models' T0.

Why it is biased in the candidate's favour: the candidate was trained on data from
2026-12-07 on, including the dev normal day and the benign windows (owner decision
2026-12-11, live model only). Its false-alarm numbers on dev are therefore measured on
its own training data, and its thresholds come from validation windows inside the dev
period. Fault windows (+10 min buffers) were excluded from its training, so recall is
less affected, but the faults ran on the same days.

Read-only: reads the snapshot, labels and both model folders; writes nothing.
Run from apps/ai-service:  python eval/analysis/candidate_vs_live_dev.py
"""

import os
import sys
from collections import Counter

AI = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, AI)
sys.path.insert(0, os.path.join(AI, "eval"))
import evaluate as E
import pandas as pd
import scoring as S

import lstm_config as C

SNAP = os.path.join(AI, "eval", "snapshots", "dev-20261210T070000.csv")
CANDIDATE_DIR = os.path.join(AI, "artifacts_candidate")
SETTINGS = [(95, 1.0, 1), (95, 1.0, 2), (95, 1.25, 1), (95, 1.5, 1), (99, 1.0, 1), (99, 1.25, 1), (99, 1.5, 1),
            (99, 2.0, 1)]


def pct(w):
    return "-" if not w else f"{100 * w['value']:5.1f}% ({round(w['value'] * w['n'])}/{w['n']})"


def update_window(t):  # observed Ubuntu apt-daily bursts, about 00:55-02:05 UTC
    return 55 <= t.hour * 60 + t.minute <= 125


def main():
    df, meta = E.load_snapshot(SNAP)
    end = pd.Timestamp(meta["end_inclusive"])
    frozen = E.load_models(E.FROZEN_MODELS_DIR, [s for s in sorted(os.listdir(E.FROZEN_MODELS_DIR))
                                                  if s in meta["servers"]])
    candidate = E.load_models(CANDIDATE_DIR, list(frozen))
    labels, unlabelled, _ = E._read_labels(C.LABELS_DIR, "dev")
    events = S.label_events(labels)
    benign = {}
    for e in events:
        if e["kind"] == "benign_busy":
            benign.setdefault(e["server_id"], []).append((e["start"], e["end"] + pd.Timedelta(seconds=S.AFTER_S)))
    t0 = {sid: m["t0"] for sid, m in frozen.items()}  # same scored period for both models
    row_times = {sid: list(df[df["serverId"] == sid]["timestamp"]) for sid in frozen}
    ranges = {sid: (t0[sid], end) for sid in frozen}

    for name, models in (("LIVE (frozen, trained to 2026-12-05)", frozen), ("CANDIDATE", candidate)):
        print("=" * 110)
        cfgs = {sid: m["art"]["config"] for sid, m in models.items()}
        print(f"{name}: " + "; ".join(
            f"{m['name']} best epoch {cfgs[s]['best_epoch']}/{cfgs[s]['epochs_run']}, "
            f"data {cfgs[s]['data']['data_start'][:16]} -> {cfgs[s]['data']['data_end'][:16]}, "
            f"{cfgs[s]['data']['train_windows']} train windows" for s, m in models.items()))
        checks = {}
        for sid, m in models.items():
            sdf = df[df["serverId"] == sid]
            replay = E.replay_server(m["art"], sdf, score_after=t0[sid])
            checks[sid] = E.live_checks(m["art"], sdf, replay, t0[sid], end)[["timestamp", "error", "valid_until"]]
        cells = []
        for p, mg, k in [(p, mg, k) for p in S.GRID_PERCENTILES for mg in S.GRID_MARGINS for k in S.GRID_K]:
            thr = {sid: S.threshold_for(m["val_errors"], p, mg) for sid, m in models.items()}
            res = S.evaluate_setting(labels, unlabelled, row_times, checks, thr, k, ranges)
            cells.append({"percentile": p, "margin": mg, "k": k, "result": res})
        pick = S.pick_candidate(cells)
        print(f"  decision-2 pick on dev (biased for the candidate): "
              f"{E.setting_key(pick['percentile'], pick['margin'], pick['k']) if pick else 'none'}")
        print(f"  {'setting':14s} {'recall':>14s} {'not open':>14s} {'high':>14s} {'FA/day':>6s} {'alerts':>6s} "
              f"{'delay':>5s} {'benign alarmed':>14s}  recall by type")
        for c in cells:
            if (c["percentile"], c["margin"], c["k"]) not in SETTINGS and c is not pick:
                continue
            r = c["result"]
            fa = r["false_alarms"]
            types = ", ".join(f"{t} {round(w['value'] * w['n'])}/{w['n']}" for t, w in r["recall_by_type"].items())
            print(f"  {E.setting_key(c['percentile'], c['margin'], c['k']):14s} {pct(r['recall']):>14s} "
                  f"{pct(r['recall_alert_not_open']):>14s} {pct(r['recall_by_intensity'].get('high')):>14s} "
                  f"{fa['per_server_day']['value']:6.2f} {fa['alerts']:6d} {r['median_delay_s'] or 0:5.0f} "
                  f"{r['benign']['alarmed']:>6d} of {r['benign']['events']:<5d}  {types}")
        for key in ((95, 1.0, 1), (99, 1.5, 1)):
            c = next(x for x in cells if (x["percentile"], x["margin"], x["k"]) == key)
            causes = Counter()
            for sid, f in c["result"]["false_alarms"]["servers"].items():
                for t in map(pd.Timestamp, f["raised_at"]):
                    causes["benign task" if S.inside(t, benign.get(sid, [])) else
                           "update window" if update_window(t) else "ordinary quiet time"] += 1
            print(f"  false alarms at {E.setting_key(*key)} by cause: {dict(causes) or 'none'}")


if __name__ == "__main__":
    main()
