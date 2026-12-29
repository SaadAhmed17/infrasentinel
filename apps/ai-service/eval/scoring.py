"""
Stage 2 evaluation scoring (milestone M3b): turns replayed reconstruction errors and
the labels into event recall, detection delay and false alarms, with 95 % intervals.

Pure functions only: no database, no model, no files. Times are naive UTC (API time),
the clock shared by labels and Metric.timestamp.

Rules (DEVELOPMENT_PLAN.md "M3 requirements", decided 2026-12-08/09/10):
- No-data: any gap > MAX_GAP_SECONDS between consecutive Metric rows, plus the time
  before the first and after the last row of the evaluation range. Neither normal nor
  fault; never counted as covered time (rules 1, 2).
- Unlabelled load (eval/labels/*unlabelled_load*.json) is treated like no-data, plus
  the same 10 min cooldown a labelled fault gets (rule 4).
- Scores: a list of score points (timestamp, error, valid_until). The main result uses
  the live rule engine's 30 s checks (a check's score holds until the next check); the
  secondary table uses every reading (held until the next reading, at most 30 s).
  Both come from eval/evaluate.py (live_checks, reading_scores).
- Scorable time = the union of [timestamp, valid_until) over the score points. Only
  scorable time is covered time, so the warm-up after a gap (before 20 readings
  exist) never counts (owner decision 2026-12-10).
- Alarm: a score point above the threshold that ends k score points in a row above it.
  "In a row" means each point arrives while the previous one still holds (no missed
  check or reading in between). Live alerts use error > threshold, so this does too.
- Fault event: detected if at least one alarm falls in [start, end + 200 s].
  Unscorable (left out of recall, listed with the reason) if any part of that window is
  no-data or unlabelled load (rule 3), or if the window holds no score point at all.
  Only label status "completed" is scored; any other status is listed as skipped.
  Validity never depends on the metrics (rule 6).
- Normal time = labelled normal periods + benign windows [start, end + 200 s]
  (decision 1b; superseded benign events too, rule 8), minus fault windows and their
  10 min cooldown, minus no-data and unlabelled load, intersected with scorable time.
- Alerts simulate the live duplicate suppression: the rule engine raises no new alert
  while one is OPEN for the server. Live alerts stay OPEN until someone resolves the
  incident, which data cannot replay, so an alert is assumed resolved after more than
  5 min without an alarm. False alarm = an alert raised in normal time. The raw count
  of alarms in normal time is reported next to it.
- Alert already open at the fault start (added after the first dev run, owner decision
  2026-12-10): a fault whose detector had an alarm in the EPISODE_GAP_S before its start
  begins while the simulated alert is still open. It raises no new alert (duplicate
  suppression), and a "detection" of it is not caused by the fault. Recall is also
  reported counting only detections of faults without such an open alert. This is
  reported for every detector; it is not a lock criterion.
- Benign events not superseded are also reported one by one (did they alarm?).
- Intervals: Wilson 95 % for recall; exact Poisson (Garwood) 95 % for false alarms
  per server-day of covered normal time.
"""

import math
from bisect import bisect_left, bisect_right
from collections import defaultdict
from itertools import pairwise

import numpy as np
import pandas as pd
from scipy.stats import chi2

MAX_GAP_SECONDS = 30          # same as lstm_config.MAX_GAP_SECONDS (checked by a test)
AFTER_S = 200                 # detection window tail after a fault ends (rule 3)
COOLDOWN_S = 600              # protocol cooldown after a fault (and unlabelled load)
EPISODE_GAP_S = 300           # an alert is resolved after more than 5 min without an alarm
Z95 = 1.959963984540054

# Decision 2 (DEVELOPMENT_PLAN.md): grid and lock criteria
GRID_PERCENTILES = (95, 99)
GRID_MARGINS = (1.0, 1.25, 1.5, 2.0)
GRID_K = (1, 2, 3)
MAX_FALSE_ALARMS_PER_DAY = 1.0
MIN_HIGH_RECALL = 0.80
MAX_MEDIAN_DELAY_S = 180.0

Interval = tuple[pd.Timestamp, pd.Timestamp]


# ---------------------------------------------------------------------------
# Intervals of time
# ---------------------------------------------------------------------------
def ts(value) -> pd.Timestamp:
    t = pd.Timestamp(value)
    if t.tzinfo is not None:
        raise ValueError(f"expected naive UTC, got {value!r}")
    return t


def merge(intervals: list[Interval]) -> list[Interval]:
    out: list[list[pd.Timestamp]] = []
    for s, e in sorted(i for i in intervals if i[1] > i[0]):
        if out and s <= out[-1][1]:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return [(s, e) for s, e in out]


def subtract(base: list[Interval], cut: list[Interval]) -> list[Interval]:
    cut = merge(cut)
    out = []
    for s, e in merge(base):
        pieces = [(s, e)]
        for cs, ce in cut:
            nxt = []
            for ps, pe in pieces:
                if ce <= ps or cs >= pe:
                    nxt.append((ps, pe))
                    continue
                if cs > ps:
                    nxt.append((ps, cs))
                if ce < pe:
                    nxt.append((ce, pe))
            pieces = nxt
        out.extend(pieces)
    return out


def intersect(a: list[Interval], b: list[Interval]) -> list[Interval]:
    a, b = merge(a), merge(b)
    out, i, j = [], 0, 0
    while i < len(a) and j < len(b):
        s, e = max(a[i][0], b[j][0]), min(a[i][1], b[j][1])
        if s < e:
            out.append((s, e))
        if a[i][1] < b[j][1]:
            i += 1
        else:
            j += 1
    return out


def overlaps(a: Interval, intervals: list[Interval]) -> bool:
    return any(s < a[1] and a[0] < e for s, e in intervals)


def seconds(intervals: list[Interval]) -> float:
    return sum((e - s).total_seconds() for s, e in merge(intervals))


def inside(t: pd.Timestamp, intervals: list[Interval]) -> bool:
    return any(s <= t <= e for s, e in intervals)


def within(sorted_times: list, start: pd.Timestamp, end: pd.Timestamp) -> list:
    """The times in [start, end] from an already sorted list."""
    return sorted_times[bisect_left(sorted_times, start):bisect_right(sorted_times, end)]


# ---------------------------------------------------------------------------
# Building blocks
# ---------------------------------------------------------------------------
def no_data_periods(row_times, range_start, range_end, max_gap: float = MAX_GAP_SECONDS) -> list[Interval]:
    """Gaps > max_gap between consecutive Metric rows inside [range_start, range_end],
    plus the stretch before the first and after the last row."""
    rs, re_ = ts(range_start), ts(range_end)
    t = sorted(ts(x) for x in row_times if rs <= ts(x) <= re_)
    if not t:
        return [(rs, re_)]
    out = []
    if (t[0] - rs).total_seconds() > max_gap:
        out.append((rs, t[0]))
    out += [(a, b) for a, b in pairwise(t) if (b - a).total_seconds() > max_gap]
    if (re_ - t[-1]).total_seconds() > max_gap:
        out.append((t[-1], re_))
    return out


def scorable_time(scores: pd.DataFrame) -> list[Interval]:
    """Union of [timestamp, valid_until) over the score points."""
    return merge([(ts(t), ts(u)) for t, u in zip(scores["timestamp"], scores["valid_until"])])


def alarm_times(scores: pd.DataFrame, threshold: float, k: int) -> list:
    """Timestamps of alarms: error > threshold on k score points in a row. A point is
    "in a row" with the one before if it arrives while that one still holds."""
    out, run, prev_until = [], 0, None
    for t, err, until in zip(scores["timestamp"], scores["error"], scores["valid_until"]):
        t = ts(t)
        if prev_until is not None and t > prev_until:
            run = 0
        run = run + 1 if err > threshold else 0
        if run >= k:
            out.append(t)
        prev_until = ts(until)
    return out


def episodes(times: list, gap_s: float = EPISODE_GAP_S) -> list[tuple]:
    """Simulated alerts: (raised at, last alarm, alarms). An alert stays open while alarms
    keep coming and is resolved after more than gap_s without one."""
    out = []
    for t in sorted(times):
        if out and (t - out[-1][1]).total_seconds() <= gap_s:
            out[-1] = (out[-1][0], t, out[-1][2] + 1)
        else:
            out.append((t, t, 1))
    return out


def wilson(successes: int, n: int, z: float = Z95):
    """Wilson score interval for a proportion; None when n == 0."""
    if n == 0:
        return None
    p = successes / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return {"value": p, "low": max(0.0, centre - half), "high": min(1.0, centre + half), "n": n}


def poisson_rate(count: int, exposure_days: float, conf: float = 0.95):
    """Exact (Garwood) interval for count / exposure; None without exposure."""
    if exposure_days <= 0:
        return None
    a = 1 - conf
    low = 0.0 if count == 0 else chi2.ppf(a / 2, 2 * count) / 2
    high = chi2.ppf(1 - a / 2, 2 * count + 2) / 2
    return {"value": count / exposure_days, "low": low / exposure_days, "high": high / exposure_days,
            "count": count, "days": exposure_days}


# ---------------------------------------------------------------------------
# One setting (threshold per server + k) on one split
# ---------------------------------------------------------------------------
def label_events(labels: list[dict]) -> list[dict]:
    rows = [r for r in labels if not r.get("dry_run")]
    superseded = {r["supersedes"] for r in rows if r.get("supersedes")}
    events = []
    for r in rows:
        e = {"id": r["id"], "server_id": r["server_id"], "server_name": r["server_name"], "kind": r["kind"],
             "fault_type": r.get("fault_type"), "intensity": r.get("intensity"), "status": r["status"],
             "start": ts(r["start_api_utc"]), "end": ts(r["end_api_utc"]),
             "superseded": r["id"] in superseded}
        events.append(e)
    return events


def evaluate_setting(labels: list[dict], unlabelled: list[dict], row_times: dict, scores: dict,
                     thresholds: dict, k: int, ranges: dict) -> dict:
    """Score one setting.

    row_times: server_id -> all Metric row timestamps (for no-data periods)
    scores:    server_id -> DataFrame[timestamp, error, valid_until] (live checks or readings)
    thresholds: server_id -> threshold; ranges: server_id -> (start, end) evaluated
    """
    events = label_events(labels)
    after, cool = pd.Timedelta(seconds=AFTER_S), pd.Timedelta(seconds=COOLDOWN_S)
    gap = pd.Timedelta(seconds=EPISODE_GAP_S)
    empty = pd.DataFrame(columns=["timestamp", "error", "valid_until"])
    per_server: dict = defaultdict(dict)
    for sid, (rs, re_) in ranges.items():
        rs, re_ = ts(rs), ts(re_)
        sc = scores.get(sid, empty).sort_values("timestamp", kind="stable")
        nodata = no_data_periods(row_times.get(sid, []), rs, re_)
        unl = [(ts(p["start_api_utc"]), ts(p["end_api_utc"])) for p in unlabelled if p["server_id"] == sid]
        mine = [e for e in events if e["server_id"] == sid]
        faults = [e for e in mine if e["kind"] == "fault"]
        excluded = nodata + [(s, e + cool) for s, e in unl] + [(f["start"], f["end"] + cool) for f in faults]
        normal = [(e["start"], e["end"]) for e in mine if e["kind"] == "normal"]
        normal += [(e["start"], e["end"] + after) for e in mine if e["kind"] == "benign_busy"]
        normal = [(max(s, rs), min(e, re_)) for s, e in normal]
        per_server[sid] = {"nodata": nodata, "unlabelled": unl,
                           "normal": intersect(subtract(normal, excluded), scorable_time(sc)),
                           "points": sorted(ts(t) for t in sc["timestamp"]),
                           "alarms": alarm_times(sc, thresholds[sid], k),
                           "range": (rs, re_)}

    rows = []
    for e in events:
        if e["kind"] == "normal" or e["server_id"] not in per_server:
            continue
        srv = per_server[e["server_id"]]
        win = (e["start"], e["end"] + after)
        row = {k_: e[k_] for k_ in ("id", "server_name", "kind", "fault_type", "intensity")}
        row.update(start=e["start"].isoformat(), end=e["end"].isoformat(), detected=None, delay_s=None,
                   alarms=0, alert_open_at_start=None)
        if e["superseded"]:
            row.update(status="superseded", reason="replaced by a later benign event; its time counts as normal")
        elif e["status"] != "completed":
            row.update(status="skipped", reason=f"label status {e['status']}")
        elif win[0] < srv["range"][0] or win[1] > srv["range"][1]:
            row.update(status="unscorable", reason="window outside the evaluated range")
        elif overlaps(win, srv["nodata"]):
            row.update(status="unscorable", reason="no data in [start, end + 200 s]")
        elif overlaps(win, srv["unlabelled"]):
            row.update(status="unscorable", reason="unlabelled load in [start, end + 200 s]")
        elif not within(srv["points"], *win):
            row.update(status="unscorable", reason="no score in [start, end + 200 s]")
        else:
            hits = within(srv["alarms"], *win)
            before = [t for t in within(srv["alarms"], e["start"] - gap, e["start"]) if t < e["start"]]
            row.update(status="complete", reason="", detected=bool(hits), alarms=len(hits),
                       delay_s=(hits[0] - e["start"]).total_seconds() if hits else None,
                       alert_open_at_start=bool(before))
        rows.append(row)

    faults = [r for r in rows if r["kind"] == "fault" and r["status"] == "complete"]
    benign = [r for r in rows if r["kind"] == "benign_busy" and r["status"] == "complete"]

    def recall(group):
        return wilson(sum(r["detected"] for r in group), len(group))

    def recall_not_open(group):
        return wilson(sum(r["detected"] and not r["alert_open_at_start"] for r in group), len(group))

    def by(key):
        groups = defaultdict(list)
        for r in faults:
            groups[r[key]].append(r)
        return {g: recall(v) for g, v in sorted(groups.items())}

    delays = [r["delay_s"] for r in faults if r["detected"]]
    false_alarms, total_alerts, total_alarms, total_days = {}, 0, 0, 0.0
    for sid, srv in sorted(per_server.items()):
        # alerts over the whole timeline, so an alert already open (e.g. from a fault) is not raised again
        alerts = [a for a in episodes(srv["alarms"]) if inside(a[0], srv["normal"])]
        in_normal = [t for t in srv["alarms"] if inside(t, srv["normal"])]
        days = seconds(srv["normal"]) / 86400
        false_alarms[sid] = {"alerts": len(alerts), "alarms": len(in_normal),
                             "normal_hours": days * 24, "per_day": poisson_rate(len(alerts), days),
                             "raised_at": [a[0].isoformat() for a in alerts]}
        total_alerts, total_alarms, total_days = total_alerts + len(alerts), total_alarms + len(in_normal), total_days + days

    return {
        "k": k, "thresholds": dict(thresholds),
        "events": rows,
        "recall": recall(faults),
        "recall_by_type": by("fault_type"), "recall_by_intensity": by("intensity"), "recall_by_server": by("server_name"),
        "recall_alert_not_open": recall_not_open(faults),
        "high_recall_alert_not_open": recall_not_open([r for r in faults if r["intensity"] == "high"]),
        "alert_open_at_start": {"faults": sum(r["alert_open_at_start"] for r in faults),
                                "detected": sum(r["detected"] and r["alert_open_at_start"] for r in faults)},
        "median_delay_s": float(np.median(delays)) if delays else None,
        "benign": {"events": len(benign), "alarmed": sum(r["detected"] for r in benign)},
        "false_alarms": {"servers": false_alarms, "alerts": total_alerts, "alarms": total_alarms,
                         "normal_hours": total_days * 24, "per_server_day": poisson_rate(total_alerts, total_days)},
        "counts": {s: sum(r["status"] == s for r in rows)
                   for s in ("complete", "unscorable", "skipped", "superseded")},
    }


# ---------------------------------------------------------------------------
# Grid and decision 2
# ---------------------------------------------------------------------------
def threshold_for(validation_errors: np.ndarray, percentile: float, margin: float) -> float:
    """Same formula as train.compute_threshold, for any grid cell."""
    return float(np.percentile(validation_errors, percentile) * margin)


def check_criteria(result: dict) -> dict:
    """Decision 2 lock criteria on point estimates."""
    high = result["recall_by_intensity"].get("high")
    fa = result["false_alarms"]["per_server_day"]
    delay = result["median_delay_s"]
    checks = {
        "high_recall": bool(high and high["value"] >= MIN_HIGH_RECALL),
        "false_alarms": bool(fa and fa["value"] <= MAX_FALSE_ALARMS_PER_DAY),
        "median_delay": bool(delay is not None and delay <= MAX_MEDIAN_DELAY_S),
    }
    checks["all"] = all(checks.values())
    return checks


def pick_candidate(cells: list[dict]):
    """Decision 2: highest event recall among cells with <= 1 false alarm per server-day.
    Ties: fewer false alarms, then shorter median delay, then smaller k, percentile and
    margin. Only a candidate: the final value needs owner approval."""
    ok = [c for c in cells if c["result"]["false_alarms"]["per_server_day"]
          and c["result"]["false_alarms"]["per_server_day"]["value"] <= MAX_FALSE_ALARMS_PER_DAY
          and c["result"]["recall"]]
    if not ok:
        return None

    def key(c):
        r = c["result"]
        delay = r["median_delay_s"] if r["median_delay_s"] is not None else math.inf
        return (-r["recall"]["value"], r["false_alarms"]["per_server_day"]["value"], delay,
                c["k"], c["percentile"], c["margin"])
    return min(ok, key=key)
