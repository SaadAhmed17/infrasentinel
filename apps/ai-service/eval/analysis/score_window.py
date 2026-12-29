"""
Score a short real time window with the live (frozen) models and the candidate, check by
check, e.g. to see how each reacts to normal admin work (SSH login, typing commands).
Sanity check only, not an evaluation.

Reads the window's Metric rows once (SELECT only, read-only session) plus 20 minutes
before it for context; writes nothing.

Run from apps/ai-service:
    python eval/analysis/score_window.py --start 2026-12-11T09:00:00 --end 2026-12-11T09:20:00
(times are naive UTC, the API clock that stamps Metric rows)
"""

import argparse
import os
import sys

AI = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, AI)
sys.path.insert(0, os.path.join(AI, "eval"))
import evaluate as E
import pandas as pd
import scoring as S

CANDIDATE_DIR = os.path.join(AI, "artifacts_candidate")
# P95 x1 = live model as it runs today; P99 x1.25 = the threshold proposed for the candidate
SETTINGS = ((95, 1.0), (99, 1.0), (99, 1.25), (99, 1.5))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    args = ap.parse_args(argv)
    start, end = pd.Timestamp(args.start), pd.Timestamp(args.end)
    sids = sorted(s for s in os.listdir(E.FROZEN_MODELS_DIR) if os.path.isdir(os.path.join(E.FROZEN_MODELS_DIR, s)))
    df = E._normalise(E.fetch_metrics(sids, (start - E.SNAPSHOT_CONTEXT).to_pydatetime(), end.to_pydatetime()))
    for name, models in (("LIVE", E.load_models(E.FROZEN_MODELS_DIR, sids)),
                         ("CANDIDATE", E.load_models(CANDIDATE_DIR, sids))):
        print(f"\n{name}")
        for sid, m in models.items():
            sdf = df[df["serverId"] == sid]
            if sdf.empty:
                print(f"  {m['name']}: no data in the window")
                continue
            replay = E.replay_server(m["art"], sdf, score_after=start)
            checks = E.live_checks(m["art"], sdf, replay, start, end)
            print(f"  {m['name']}: {len(checks)} scored checks")
            if not len(checks):
                continue
            for p, mg in SETTINGS:
                thr = S.threshold_for(m["val_errors"], p, mg)
                alarms = S.alarm_times(checks, thr, 1)
                print(f"    P{p} x{mg:g}: {len(alarms)} checks alarm, {len(S.episodes(alarms))} alert(s), "
                      f"peak {checks['error'].max() / thr:.2f}x thr")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
