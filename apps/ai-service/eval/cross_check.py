"""
Real-alert cross-check of the static-rule simulator (Stage 2 M5, owner-approved).

Before any LSTM result is looked at, this checks that eval/baseline_rules.py fires when
the live rule engine really fired. It compares the simulated METRIC_THRESHOLD rules
with the real Alert rows the API created during the evaluation period, for the
approved rules marked cross_check in eval/static_rules.json (CPU, memory, disk,
process count > 360; the load rule changed during the dev period, so it is left out).

Simulation: every rule-engine check (every 30 s at :00 and :30) in (T0, end] per
server, with baseline_rules.rule_fires on the snapshot rows.

Check A (main): every real alert must be explained by the simulation. An alert created
at c is explained when its rule fires on its server at the check before c (c rounded
down to :00/:30) or at c itself (live reads the rows when the query runs, a moment
after the check, so either view is accepted).

Check B: every time the simulation starts firing (a "firing start"), the live engine
should have raised an alert, unless one for the same rule and server was still OPEN
(rule-engine.service.ts suppresses duplicates while status = OPEN):
  raised      a real alert was created by the same check or the one before or after
              it (created in [start - 30 s, start + 60 s): live reads its rows a moment
              after a check, so it can fire one check earlier or later);
  suppressed  an earlier real alert of the same rule and server was still open;
  unexplained otherwise.
An alert is open from its creation until its incident is resolved: resolving sets
Incident.resolvedAt and the alerts' status to RESOLVED; nothing in the API sets
ACKNOWLEDGED. Reopening an incident sets its alerts back to OPEN and clears
resolvedAt, so only the latest close is known: an alert that is OPEN today counts as
open since its creation.

The alert rows are read once (SELECT only, read-only session) into
eval/snapshots/<snapshot>-alerts.json and reused by every rerun; the result records
the hashes of every input. Nothing here writes to the database.

Usage (from apps/ai-service, venv active):
    python eval/cross_check.py --snapshot eval/snapshots/dev-20261210T070000.csv
"""

import argparse
import json
import os
import sys
from datetime import datetime, timezone

import numpy as np
import pandas as pd

EVAL_DIR = os.path.dirname(os.path.abspath(__file__))
AI_DIR = os.path.dirname(EVAL_DIR)
sys.path.insert(0, AI_DIR)
sys.path.insert(0, EVAL_DIR)

import baseline_rules as B
import evaluate as E
import inject_faults

import inference

CHECK_S = E.RULE_ENGINE_EVERY_S
CODE_FILES = ("eval/cross_check.py", "eval/baseline_rules.py", "eval/evaluate.py")


class CrossCheckError(Exception):
    pass


# ---------------------------------------------------------------------------
# Real alerts: read once, kept next to the snapshot
# ---------------------------------------------------------------------------
def fetch_alerts(server_ids: list[str], rule_names: list[str], start: datetime, end: datetime) -> list[dict]:
    """Read-only SELECT of the alerts of these METRIC_THRESHOLD rules on these servers
    that were created up to `end` and could have been open after `start`."""
    from data_pipeline import get_connection

    conn = get_connection()
    try:
        conn.set_session(readonly=True)
        with conn.cursor() as cur:
            cur.execute('SELECT DISTINCT "organizationId" FROM "Server" WHERE id = ANY(%s)', (list(server_ids),))
            orgs = [r[0] for r in cur.fetchall()]
            if len(orgs) != 1:
                raise CrossCheckError(f"the servers belong to {len(orgs)} organizations, expected 1")
            cur.execute(
                'SELECT a.id, r.name, a."serverId", a."createdAt", a.status::text, a."incidentId", '
                'i."resolvedAt", i.status::text, a.details::text '
                'FROM "Alert" a JOIN "Rule" r ON r.id = a."ruleId" LEFT JOIN "Incident" i ON i.id = a."incidentId" '
                'WHERE r."organizationId" = %s AND r."ruleType" = %s AND r.name = ANY(%s) '
                'AND a."serverId" = ANY(%s) AND a."createdAt" <= %s '
                'AND (a."createdAt" > %s OR a.status = %s OR i."resolvedAt" > %s) '
                'ORDER BY a."createdAt", a.id',
                (orgs[0], "METRIC_THRESHOLD", list(rule_names), list(server_ids), end, start, "OPEN", start))
            rows = cur.fetchall()
    finally:
        conn.close()
    keys = ("id", "rule", "server_id", "created", "status", "incident_id", "resolved", "incident_status", "details")
    return [dict(zip(keys, r)) for r in rows]


def _iso(value):
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return None
    return pd.Timestamp(inference._to_naive_utc(pd.Series([value])).iloc[0]).isoformat(timespec="milliseconds")


def normalise_alerts(rows: list[dict]) -> list[dict]:
    out = []
    for r in rows:
        details = r.get("details")
        if isinstance(details, str):
            details = json.loads(details)
        out.append({"id": r["id"], "rule": r["rule"], "server_id": r["server_id"], "created": _iso(r["created"]),
                    "status": r["status"], "incident_id": r.get("incident_id"), "resolved": _iso(r.get("resolved")),
                    "incident_status": r.get("incident_status"), "details": details})
    return sorted(out, key=lambda a: (a["created"], a["id"]))


def alerts_path(snapshot_path: str) -> str:
    return os.path.splitext(snapshot_path)[0] + "-alerts.json"


def load_or_fetch_alerts(snapshot_path: str, server_ids, rule_names, start, end, fetch=fetch_alerts) -> str:
    """The first run reads the alerts once and saves them; later runs reuse the file."""
    path = alerts_path(snapshot_path)
    if not os.path.exists(path):
        rows = normalise_alerts(fetch(sorted(server_ids), sorted(rule_names), start, end))
        doc = {"created_utc": datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds"),
               "rules": sorted(rule_names), "servers": sorted(server_ids),
               "created_up_to": pd.Timestamp(end).isoformat(), "open_after": pd.Timestamp(start).isoformat(),
               "rows": rows}
        with open(path, "x", encoding="utf-8", newline="\n") as f:
            json.dump(doc, f, indent=1, sort_keys=True)
            f.write("\n")
    return path


# ---------------------------------------------------------------------------
# The comparison (pure)
# ---------------------------------------------------------------------------
def check_ticks(start, end, every_s: int = CHECK_S) -> pd.DatetimeIndex:
    """Rule-engine checks in (start, end]."""
    step = pd.Timedelta(seconds=every_s)
    first = pd.Timestamp(start).floor(step) + step
    return pd.date_range(first, pd.Timestamp(end), freq=step)


def open_until(alert: dict):
    """When the alert stopped blocking new ones: None = still open (status OPEN)."""
    if alert["status"] == "OPEN":
        return None
    return pd.Timestamp(alert["resolved"]) if alert["resolved"] else pd.Timestamp.min


def _window(df: pd.DataFrame, rule: dict, start, end) -> list:
    field = B.FIELD_MAP[rule["metricField"]]
    sel = df[(df["timestamp"] >= pd.Timestamp(start) - pd.Timedelta(seconds=rule["durationSeconds"]))
             & (df["timestamp"] <= pd.Timestamp(end))]
    return [[t.isoformat(timespec="milliseconds"), None if pd.isna(v) else float(v)]
            for t, v in zip(sel["timestamp"], sel[field])]


def compare_rule(df: pd.DataFrame, rule: dict, alerts: list[dict], start, end) -> dict:
    """One rule on one server over (start, end]. alerts: that rule's real alerts on
    that server (any creation time; only those created in range are checked in A)."""
    df = df.sort_values("timestamp", kind="stable").reset_index(drop=True)
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    step = pd.Timedelta(seconds=CHECK_S)
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    alerts = sorted(alerts, key=lambda a: a["created"])
    created = [pd.Timestamp(a["created"]) for a in alerts]

    # Check A: each real alert created in range
    not_simulated, explained = [], 0
    for a, c in zip(alerts, created):
        if not (start < c <= end):
            continue
        tick = c.floor(step)
        at_tick, at_c = (bool(x) for x in B.rule_fires(df, rule, [tick, c]))
        threshold = (a.get("details") or {}).get("threshold")
        if (at_tick or at_c) and (threshold is None or float(threshold) == rule["threshold"]):
            explained += 1
            continue
        not_simulated.append({"alert_id": a["id"], "created": a["created"], "check": tick.isoformat(),
                              "fires_at_check": at_tick, "fires_at_created": at_c,
                              "alert_threshold": threshold, "alert_value": (a.get("details") or {}).get("value"),
                              "readings": _window(df, rule, tick, c)})

    # Check B: each firing start of the simulation
    ticks = check_ticks(start, end)
    fires = B.rule_fires(df, rule, ticks) if len(ticks) else np.zeros(0, dtype=bool)
    starts = [ticks[i] for i in range(len(ticks)) if fires[i] and (i == 0 or not fires[i - 1])]
    raised = suppressed = 0
    no_alert = []
    for t in starts:
        if any(t - step <= c < t + 2 * step for c in created):
            raised += 1
            continue
        blocking = [a for a, c in zip(alerts, created) if c < t - step
                    and (open_until(a) is None or open_until(a) > t)]
        if blocking:
            suppressed += 1
            continue
        no_alert.append({"firing_start": t.isoformat(), "readings": _window(df, rule, t, t)})
    return {"real_alerts": sum(start < c <= end for c in created), "explained": explained,
            "not_simulated": not_simulated, "checks": len(ticks), "firing_checks": int(np.sum(fires)),
            "firing_starts": len(starts), "raised": raised, "suppressed": suppressed, "no_alert": no_alert}


def cross_check(df: pd.DataFrame, rules: list[dict], alerts: list[dict], ranges: dict, names: dict) -> dict:
    """All cross-check rules x servers. ranges: server_id -> (start, end)."""
    per, mismatches_a, mismatches_b = {}, [], []
    totals = dict.fromkeys(("real_alerts", "explained", "firing_starts", "raised", "suppressed"), 0)
    for rule in rules:
        for sid in sorted(ranges, key=lambda s: names.get(s, s)):
            mine = [a for a in alerts if a["rule"] == rule["name"] and a["server_id"] == sid]
            res = compare_rule(df[df["serverId"] == sid][["timestamp", B.FIELD_MAP[rule["metricField"]]]].copy(),
                               rule, mine, *ranges[sid])
            name = names.get(sid, sid[:8])
            per.setdefault(rule["name"], {})[name] = {k: v for k, v in res.items()
                                                      if k not in ("not_simulated", "no_alert")}
            per[rule["name"]][name].update(not_simulated=len(res["not_simulated"]), no_alert=len(res["no_alert"]))
            mismatches_a += [{"rule": rule["name"], "server": name, **m} for m in res["not_simulated"]]
            mismatches_b += [{"rule": rule["name"], "server": name, **m} for m in res["no_alert"]]
            for k in totals:
                totals[k] += res[k]
    totals.update(not_simulated=len(mismatches_a), no_alert=len(mismatches_b))
    return {"per_rule": per, "totals": totals, "real_alerts_not_simulated": mismatches_a,
            "firing_starts_without_alert": mismatches_b,
            "verdict": "match" if not (mismatches_a or mismatches_b) else "mismatches"}


NOTES = [
    "Checks every 30 s at :00 and :30 of the API clock in (T0, end] per server, as the live engine runs.",
    ("Check A: a real alert is explained when its rule fires on its server at the check before its creation "
     "time or at the creation time itself (live reads the rows a moment after the check), and the threshold "
     "stored in the alert equals the approved one."),
    ("Check B: a simulated firing start is 'raised' when a real alert was created by the same check or the "
     "one before or after it (in [start - 30 s, start + 60 s)), 'suppressed' when an earlier alert of the same rule and server was still open (status OPEN today, "
     "or resolved after the firing start), otherwise it is a mismatch."),
    ("Alert open times are approximate: the database keeps only an incident's latest resolve time, and "
     "reopening an incident sets its alerts back to OPEN."),
    ("The live engine only ran while the API ran; metrics are stored by the API, so periods with metric rows "
     "are periods in which the rule engine was running."),
]


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------
def render_markdown(r: dict) -> str:
    inp = r["inputs"]
    out = ["# Real-alert cross-check of the static-rule simulator", "",
           f"Verdict: **{r['verdict']}**", "", "| Input | File | sha256 |", "|---|---|---|",
           f"| Metric snapshot | {inp['snapshot']['file']} | `{inp['snapshot']['sha256']}` |",
           f"| Real alerts | {inp['alerts']['file']} | `{inp['alerts']['sha256']}` |",
           f"| Approved static rules | {inp['static_rules']['file']} | `{inp['static_rules']['sha256']}` |", "",
           f"Rules checked: {', '.join(r['rules'])}. Left out: {', '.join(r['excluded_rules']) or 'none'}.", "",
           ("| Rule | VM | Real alerts | Explained (A) | Not simulated (A) | Firing starts | Raised (B) | "
            "Suppressed (B) | No alert (B) |"),
           "|---|---|---|---|---|---|---|---|---|"]
    for rule, servers in r["per_rule"].items():
        for name, s in servers.items():
            out.append(f"| {rule} | {name} | {s['real_alerts']} | {s['explained']} | {s['not_simulated']} | "
                       f"{s['firing_starts']} | {s['raised']} | {s['suppressed']} | {s['no_alert']} |")
    t = r["totals"]
    out.append(f"| **Total** | | {t['real_alerts']} | {t['explained']} | {t['not_simulated']} | "
               f"{t['firing_starts']} | {t['raised']} | {t['suppressed']} | {t['no_alert']} |")
    for title, key, when in (("Real alerts the simulation does not explain (A)", "real_alerts_not_simulated",
                              "created"),
                             ("Simulated firing starts without a real alert (B)", "firing_starts_without_alert",
                              "firing_start")):
        out += ["", f"## {title}", ""]
        if not r[key]:
            out.append("None.")
        for m in r[key]:
            vals = ", ".join(f"{ts[11:19]} {'null' if v is None else f'{v:g}'}" for ts, v in m["readings"])
            out.append(f"- {m['rule']}, {m['server']}, {m[when]}: readings [{vals}]")
    out += ["", "## Notes", ""] + [f"- {n}" for n in r["notes"]]
    return "\n".join(out) + "\n"


def run(snapshot_path: str, *, artifacts_dir: str = E.FROZEN_MODELS_DIR, rules_path: str = E.STATIC_RULES_FILE,
        results_dir: str = E.RESULTS_DIR, fetch=fetch_alerts) -> tuple[str, str, dict]:
    E._check_if_frozen(artifacts_dir)
    df, snap_meta = E.load_snapshot(snapshot_path)
    rules, rules_info = E.load_static_rules(rules_path)
    diff = E.rule_differences(snap_meta.get("metric_rules") or [], rules)
    if diff:
        raise CrossCheckError("the snapshot's rules differ from the approved list: " + "; ".join(diff))
    checked = [r for r in rules if r.get("cross_check") is True]
    excluded = [r["name"] for r in rules if r.get("cross_check") is not True]
    if not checked:
        raise CrossCheckError("no approved rule is marked cross_check")
    end = pd.Timestamp(snap_meta["end_inclusive"])
    ranges = {}
    for sid in sorted(snap_meta["servers"]):
        cfg = os.path.join(artifacts_dir, sid, "config.json")
        if os.path.isfile(cfg):
            with open(cfg, encoding="utf-8") as f:
                ranges[sid] = (pd.Timestamp(json.load(f)["data"]["data_end"]), end)
    if not ranges:
        raise CrossCheckError("no server in the snapshot has a frozen model (T0)")
    start = min(s for s, _ in ranges.values())
    apath = load_or_fetch_alerts(snapshot_path, ranges, [r["name"] for r in checked], start.to_pydatetime(),
                                 end.to_pydatetime(), fetch=fetch)
    with open(apath, encoding="utf-8") as f:
        alerts = json.load(f)["rows"]
    names = {sid: name for name, sid in inject_faults.DEFAULT_SERVERS.items()}
    result = cross_check(df, checked, alerts, ranges, names)
    report = {"schema": 1,
              "inputs": {"snapshot": {"file": os.path.basename(snapshot_path), "sha256": snap_meta["csv_sha256"]},
                         "alerts": {"file": os.path.basename(apath), "sha256": E.sha256_file(apath),
                                    "rows": len(alerts)},
                         "static_rules": rules_info,
                         "code": {f: E.sha256_file(os.path.join(AI_DIR, f)) for f in CODE_FILES}},
              "rules": [r["name"] for r in checked], "excluded_rules": excluded,
              "ranges": {names.get(s, s): [a.isoformat(), b.isoformat()] for s, (a, b) in ranges.items()},
              **result, "notes": NOTES}
    text = json.dumps(report, sort_keys=True, indent=1, allow_nan=False) + "\n"
    stem = os.path.splitext(os.path.basename(snapshot_path))[0]
    out = os.path.join(results_dir, f"{stem}-alert-check")
    path = os.path.join(out, "cross_check.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            if f.read() != text:
                raise CrossCheckError(f"{path} exists with different content: inputs or code changed")
        return out, "reproduced", report
    os.makedirs(out, exist_ok=True)
    for name, body in (("cross_check.json", text), ("cross_check.md", render_markdown(report))):
        with open(os.path.join(out, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(body)
    return out, "written", report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Compare the static-rule simulation with the real alerts")
    ap.add_argument("--snapshot", required=True)
    args = ap.parse_args(argv)
    try:
        out, status, report = run(args.snapshot)
    except (CrossCheckError, E.SnapshotError, B.RuleError) as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return 2
    t = report["totals"]
    print(f"{status}: {out}\nverdict {report['verdict']}: {t['real_alerts']} real alerts, {t['explained']} explained, "
          f"{t['firing_starts']} simulated firing starts ({t['raised']} raised, {t['suppressed']} suppressed, "
          f"{t['no_alert']} without an alert)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
