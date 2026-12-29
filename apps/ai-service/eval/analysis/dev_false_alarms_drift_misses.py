"""Read-only diagnosis of the dev evaluation (saved snapshot, labels, frozen models).
Nothing is written to the repo, the database or artifacts/."""
import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

AI = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, AI)
sys.path.insert(0, os.path.join(AI, "eval"))
import evaluate as E
import numpy as np
import pandas as pd
import scoring as S
import torch
from baseline_zscore import rows_from_windows

import inference
import lstm_config as C

SNAP = os.path.join(AI, "eval", "snapshots", "dev-20261210T070000.csv")
REPORT = os.path.join(AI, "eval", "results", "dev-dev-20261210T070000", "report.json")
FEATS = list(C.FEATURE_COLUMNS)
SHORT = {"cpuUsage": "cpu", "memUsage": "mem", "diskUsage": "disk%", "networkIn": "netIn", "networkOut": "netOut",
         "diskReadRate": "dRead", "diskWriteRate": "dWrite", "processCount": "procs", "loadAverage": "load"}

df, meta = E.load_snapshot(SNAP)
end = pd.Timestamp(meta["end_inclusive"])
report = json.loads(Path(REPORT).read_text(encoding="utf-8"))
sids = sorted(report["models"])
models = E.load_models(E.FROZEN_MODELS_DIR, sids)
labels, _, _ = E._read_labels(C.LABELS_DIR, "dev")
names = {sid: models[sid]["name"].replace("InfraServer0", "VM") for sid in sids}
events = S.label_events(labels)
LIVE, CAND = "P95 x1 k=1", "P99 x1.5 k=1"


def fe_of(art, windows):
    out = []
    with torch.no_grad():
        for i in range(0, len(windows), 512):
            x = torch.tensor(np.stack(windows[i:i + 512]), dtype=torch.float32)
            out.append(((art["model"](x) - x) ** 2).mean(dim=1).numpy())
    return np.concatenate(out)


per = {}
for sid in sids:
    m = models[sid]
    art = m["art"]
    sdf = E._sorted(df[df["serverId"] == sid])
    valid = sdf[FEATS].notna().all(axis=1).to_numpy()
    ends = E.scorable_ends(sdf["timestamp"], valid, C.WINDOW_SIZE)
    rows = sdf.loc[valid].reset_index(drop=True)
    stamps = inference._to_naive_utc(rows["timestamp"])
    ends = ends[(stamps.iloc[ends] > m["t0"]).to_numpy()]
    values = inference.model_input(art, rows)
    fe = fe_of(art, [values[j - C.WINDOW_SIZE + 1:j + 1] for j in ends])
    replay = E.replay_server(art, sdf, score_after=m["t0"])
    assert len(replay) == len(fe)
    assert np.allclose(fe.mean(axis=1), replay["error"].to_numpy(), rtol=1e-4, atol=1e-8)
    checks = E.live_checks(art, sdf, replay, m["t0"], end)
    per[sid] = {"sdf": sdf, "replay": replay, "fe": fe, "checks": checks, "values": values, "ends": ends,
                "times": pd.to_datetime(replay["timestamp"]).to_numpy()}
print("per-feature errors reproduce the replay error on every window: OK")


def win_idx(sid, t):
    return int(np.searchsorted(per[sid]["times"], np.datetime64(pd.Timestamp(t)), side="right") - 1)


def inside(t, spans):
    return any(a <= t <= b for a, b in spans)


after = pd.Timedelta(seconds=S.AFTER_S)
benign, faults, normal_day = defaultdict(list), defaultdict(list), defaultdict(list)
for e in events:
    if e["kind"] == "benign_busy":
        benign[e["server_id"]].append((e["start"], e["end"] + after, e["id"]))
    elif e["kind"] == "fault":
        faults[e["server_id"]].append(e)
    elif e["kind"] == "normal":
        normal_day[e["server_id"]].append((e["start"], e["end"]))


def update_window(t):  # observed Ubuntu apt-daily bursts, about 00:55-02:05 UTC
    return 55 <= t.hour * 60 + t.minute <= 125


# ---------------------------------------------------------------- Q1
print("=" * 110)
print("Q1. LSTM false alarms at the live setting P95 x1 k=1")
live = report["main"]["details"][LIVE]
by_cause, by_hour, dom = Counter(), Counter(), Counter()
for sid in sids:
    p, thr = per[sid], live["thresholds"][sid]
    eps = S.episodes(S.alarm_times(p["checks"], thr, 1))
    fa = live["false_alarms"]["servers"][sid]
    print(f"\n{names[sid]}: {fa['alerts']} alerts over {fa['normal_hours']:.1f} normal h, threshold {thr:.5f}")
    for r in (pd.Timestamp(x) for x in fa["raised_at"]):
        first, last, n = next(e for e in eps if e[0] == r)
        c = p["checks"]
        al = c[(c["timestamp"] >= first) & (c["timestamp"] <= last) & (c["error"] > thr)]
        idx = [win_idx(sid, t) for t in al["timestamp"]]
        f = p["fe"][idx].mean(axis=0)
        share = f / f.sum()
        top = np.argsort(share)[::-1][:2]
        b = [x[2] for x in benign[sid] if x[0] <= r <= x[1]]
        cause = f"benign {b[0]}" if b else ("update window" if update_window(r) else "ordinary")
        by_cause["benign task" if b else cause] += 1
        by_hour[(r.hour + 5) % 24] += 1
        dom[SHORT[FEATS[top[0]]]] += 1
        sdf = p["sdf"]
        seg = sdf[(sdf["timestamp"] >= first - pd.Timedelta(seconds=240)) & (sdf["timestamp"] <= last)]
        raw = (f"cpu {seg.cpuUsage.max():.0f}% load {seg.loadAverage.max():.2f} procs {seg.processCount.max():.0f} "
               f"dWrite {seg.diskWriteRate.max() / 1e6:.1f}MB/s dRead {seg.diskReadRate.max() / 1e6:.1f}MB/s "
               f"netIn {seg.networkIn.max() / 1e3:.0f}kB/s")
        print(f"  {r:%m-%d %H:%M:%S} UTC ({(r.hour + 5) % 24:02d}h PKT) {cause:22s} {n:2d} alarms, "
              f"peak {al['error'].max() / thr:4.1f}x thr | {SHORT[FEATS[top[0]]]} {share[top[0]]:.0%}, "
              f"{SHORT[FEATS[top[1]]]} {share[top[1]]:.0%} | {raw}")
print("\nby cause:", dict(by_cause))
print("by hour (PKT):", dict(sorted(by_hour.items())))
print("dominant feature:", dict(dom))

print("\nOrdinary normal time (24 h normal-label window, benign windows removed):")
print("median error / median validation error, total and per feature (>1 = worse than validation)")
for sid in sids:
    m, p = models[sid], per[sid]
    t = pd.to_datetime(p["replay"]["timestamp"])
    bspans = [(a, b) for a, b, _ in benign[sid]]
    mask = np.array([inside(x, normal_day[sid]) and not inside(x, bspans) for x in t])
    val = np.load(os.path.join(m["dir"], "prepared", "val_sequences.npy"))
    vfe = fe_of(m["art"], list(val))
    ratio = np.median(p["fe"][mask], axis=0) / np.median(vfe, axis=0)
    tot = np.median(p["replay"]["error"][mask]) / np.median(m["val_errors"])
    thr = live["thresholds"][sid]
    over = np.mean(p["replay"]["error"][mask] > thr) * 100
    print(f"  {names[sid]}: total {tot:.2f}; windows above live thr {over:.1f}% (validation 5.0%) | "
          + ", ".join(f"{SHORT[f]} {r:.2f}" for f, r in zip(FEATS, ratio)))

# ---------------------------------------------------------------- Q2
print("=" * 110)
print("Q2. Drift: ordinary dev normal time vs the training rows, per VM (native units; byte rates in kB/s)")


def native(sid, scaled):
    raw = models[sid]["art"]["scaler"].inverse_transform(scaled)
    for j, f in enumerate(FEATS):
        if f in C.SKEWED_COLUMNS:
            raw[:, j] = np.expm1(raw[:, j])
    return raw


def unit(f, x):
    return x / 1e3 if f in C.SKEWED_COLUMNS else x


zrep = report["baselines"]["zscore"]["variants"]["floor"]["main"]["details"]
for sid in sids:
    m = models[sid]
    cfg = m["art"]["config"]
    tr_scaled, _ = rows_from_windows(np.load(os.path.join(m["dir"], "prepared", "train_sequences.npy")))
    tr = native(sid, tr_scaled)
    sdf = per[sid]["sdf"]
    ts_ = sdf["timestamp"]
    mask = np.zeros(len(sdf), dtype=bool)
    for a, b in normal_day[sid]:
        mask |= ((ts_ >= a) & (ts_ <= b)).to_numpy()
    for a, b, _ in benign[sid]:
        mask &= ~((ts_ >= a) & (ts_ <= b)).to_numpy()
    dev = sdf.loc[mask].dropna(subset=FEATS)
    dv = inference.model_input(m["art"], dev)
    st = m["zscore"]["stats"]
    z = np.abs(dv - st["mean"]) / st["std_used"]["floor"]
    print(f"\n{names[sid]}: training data {json.dumps(cfg['data'])[:300]}")
    print(f"  training rows {len(tr)}; dev normal readings {len(dev)}")
    print(f"  {'feature':7s} {'train P5':>9s} {'train P50':>9s} {'train P95':>9s} {'train max':>9s} | {'dev P5':>8s} "
          f"{'dev P50':>8s} {'dev P95':>8s} | {'dev P50 at':>10s} {'dev outside':>11s} | {'median |z|':>10s}")
    zthr = np.percentile(m["zscore"]["val_scores"]["floor"], 95)
    for j, f in enumerate(FEATS):
        q = np.percentile(tr[:, j], [5, 50, 95])
        d = np.percentile(dev[f], [5, 50, 95])
        pct = np.mean(tr[:, j] <= d[1]) * 100
        outside = np.mean((dv[:, j] < -0.001) | (dv[:, j] > 1.001)) * 100
        print(f"  {SHORT[f]:7s} {unit(f, q[0]):9.3g} {unit(f, q[1]):9.3g} {unit(f, q[2]):9.3g} "
              f"{unit(f, tr[:, j].max()):9.3g} | {unit(f, d[0]):8.3g} {unit(f, d[1]):8.3g} {unit(f, d[2]):8.3g} | "
              f"{'train P' + format(pct, '.0f'):>10s} {outside:10.1f}% | {np.median(z[:, j]):10.2f}")
    print(f"  z-score P95 threshold {zthr:.2f}; dev normal readings with max|z| above it: "
          f"{np.mean(z.max(axis=1) > zthr) * 100:.1f}% (validation: 5%)")
    which = Counter(SHORT[FEATS[i]] for i in np.argmax(z[z.max(axis=1) > zthr], axis=1))
    print(f"  feature with the largest |z| on those readings: {dict(which.most_common())}")
    for key in (LIVE, "P95 x1 k=3"):
        cnt = Counter()
        for r in zrep[key]["false_alarms"]["servers"][sid]["raised_at"]:
            w = per[sid]["values"][per[sid]["ends"][win_idx(sid, pd.Timestamp(r))]]
            cnt[SHORT[FEATS[int(np.argmax(np.abs(w - st["mean"]) / st["std_used"]["floor"]))]]] += 1
        print(f"  z-score false alerts at {key}: {sum(cnt.values())} -> top feature {dict(cnt)}")

# ---------------------------------------------------------------- Q3
print("=" * 110)
print(f"Q3. Faults and the LSTM at its candidate {CAND} (and live {LIVE}, z-score candidate P95 x1 k=3)")
cand = {e["id"]: e for e in report["main"]["details"][CAND]["events"]}
lv = {e["id"]: e for e in live["events"]}
zc = {e["id"]: e for e in zrep["P95 x1 k=3"]["events"]}
out = []
for sid in sids:
    p = per[sid]
    tc, tl = report["main"]["details"][CAND]["thresholds"][sid], live["thresholds"][sid]
    c = p["checks"]
    for e in faults[sid]:
        if cand[e["id"]]["status"] != "complete":
            continue
        sel = c[(c["timestamp"] >= e["start"]) & (c["timestamp"] <= e["end"] + after)]
        i = int(np.argmax(sel["error"].to_numpy()))
        f = p["fe"][win_idx(sid, sel["timestamp"].iloc[i])]
        out.append((e["fault_type"], e["intensity"], names[sid], e["id"], (e["end"] - e["start"]).total_seconds(),
                    sel["error"].iloc[i] / tc, sel["error"].iloc[i] / tl, cand[e["id"]]["detected"],
                    lv[e["id"]]["detected"], zc[e["id"]]["detected"], SHORT[FEATS[int(np.argmax(f))]],
                    f.max() / f.sum()))
out.sort()
print(f"  {'type':12s} {'int':5s} {'VM':4s} {'event':12s} {'dur s':>6s} {'peak/cand':>9s} {'peak/live':>9s} "
      f"{'cand':>5s} {'live':>5s} {'z':>4s}  top feature at peak")
yn = ["no", "yes"]
for r in out:
    print(f"  {r[0]:12s} {r[1]:5s} {r[2]:4s} {r[3]:12s} {r[4]:6.0f} {r[5]:9.2f} {r[6]:9.2f} {yn[r[7]]:>5s} "
          f"{yn[r[8]]:>5s} {yn[r[9]]:>4s}  {r[10]} ({r[11]:.0%})")
miss = [r for r in out if not r[7]]
print(f"\n  candidate misses {len(miss)} of {len(out)}; by type {dict(Counter(r[0] for r in miss))}; "
      f"by intensity {dict(Counter(r[1] for r in miss))}")
for t in sorted({r[0] for r in out}):
    g = [r for r in out if r[0] == t]
    print(f"  {t:12s} n={len(g):2d} cand {sum(r[7] for r in g):2d}  live {sum(r[8] for r in g):2d}  "
          f"z {sum(r[9] for r in g):2d}  median dur {np.median([r[4] for r in g]):4.0f} s  "
          f"median peak/cand {np.median([r[5] for r in g]):.2f}")
print(f"  durations: missed median {np.median([r[4] for r in miss]):.0f} s (min {min(r[4] for r in miss):.0f}), "
      f"caught median {np.median([r[4] for r in out if r[7]]):.0f} s; window = 20 readings ~ 240 s")
