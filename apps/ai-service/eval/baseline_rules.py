"""
Static-rule baseline for the Stage 2 evaluation (milestone M4, decision 9).

What the existing METRIC_THRESHOLD rules would have raised, simulated the way the live
rule engine evaluates them (apps/api/src/rules/rule-engine.service.ts,
evaluateMetricRule, run every 30 s). For one rule, one server, one check at time t:

- the readings are the Metric rows with t - durationSeconds <= timestamp (inclusive,
  Prisma `gte`); like eval/evaluate.live_checks, rows stamped after t are not seen yet;
- no reading in that window: skipped (no alert);
- any reading with a null in the rule's field: skipped (no alert);
- otherwise the rule fires only if EVERY reading breaches: value > threshold for
  GREATER_THAN, value < threshold for LESS_THAN (strict);
- the server's ONLINE status is not checked (the live code does not check it either).

The approved rule set is one detector per server: a check alarms when any rule fires
(decision 1 of M4). Its score is 1.0 when some rule fires and 0.0 otherwise, so it goes
through eval/scoring.py unchanged with threshold RULE_THRESHOLD and k = RULE_K; the
live duplicate suppression and the 5-minute alert close are the scoring code's
simulated alerts, as for the LSTM. The checks scored are the LSTM's own checks
(decision 4 of M4), so all detectors share events and covered time.

Pure functions: nothing here reads the database or writes anything.
"""

import numpy as np
import pandas as pd

# rule-engine.service.ts fieldMap
FIELD_MAP = {
    "CPU_USAGE": "cpuUsage",
    "MEM_USAGE": "memUsage",
    "DISK_USAGE": "diskUsage",
    "NETWORK_IN": "networkIn",
    "NETWORK_OUT": "networkOut",
    "DISK_READ_RATE": "diskReadRate",
    "DISK_WRITE_RATE": "diskWriteRate",
    "PROCESS_COUNT": "processCount",
    "LOAD_AVERAGE": "loadAverage",
}
OPERATORS = ("GREATER_THAN", "LESS_THAN")
RULE_KEYS = ("name", "metricField", "operator", "threshold", "durationSeconds")
RULE_THRESHOLD = 0.5  # score 1.0 (a rule fired) is above it, 0.0 is not
RULE_K = 1            # durationSeconds already asks for a lasting breach


class RuleError(Exception):
    pass


def validate_rules(rules: list[dict]) -> list[dict]:
    """Refuse incomplete or unknown rules (the live engine would silently skip them)."""
    out, names = [], set()
    for r in rules:
        missing = [k for k in RULE_KEYS if r.get(k) is None]
        if missing:
            raise RuleError(f"rule {r.get('name')!r}: missing {missing}")
        if r["metricField"] not in FIELD_MAP:
            raise RuleError(f"rule {r['name']!r}: unknown metricField {r['metricField']!r}")
        if r["operator"] not in OPERATORS:
            raise RuleError(f"rule {r['name']!r}: unknown operator {r['operator']!r}")
        if int(r["durationSeconds"]) <= 0:
            raise RuleError(f"rule {r['name']!r}: durationSeconds must be positive")
        if r["name"] in names:
            raise RuleError(f"rule {r['name']!r} appears twice")
        names.add(r["name"])
        out.append({"name": r["name"], "metricField": r["metricField"], "operator": r["operator"],
                    "threshold": float(r["threshold"]), "durationSeconds": int(r["durationSeconds"])})
    if not out:
        raise RuleError("no rules")
    return out


def rule_fires(df: pd.DataFrame, rule: dict, at) -> np.ndarray:
    """For each check time in `at`: does this rule fire on this server's rows?

    df: one server's rows (timestamp + feature columns, NaN = null). Uses prefix sums,
    so each check costs O(1) after sorting."""
    df = df.sort_values("timestamp", kind="stable")
    times = pd.to_datetime(df["timestamp"]).to_numpy(dtype="datetime64[ns]")
    values = pd.to_numeric(df[FIELD_MAP[rule["metricField"]]], errors="coerce").to_numpy(dtype=float)
    null = np.isnan(values)
    with np.errstate(invalid="ignore"):
        breach = values > rule["threshold"] if rule["operator"] == "GREATER_THAN" else values < rule["threshold"]
    breach &= ~null
    nulls = np.concatenate([[0], np.cumsum(null)])
    breaches = np.concatenate([[0], np.cumsum(breach)])
    ticks = pd.to_datetime(pd.Series(at)).to_numpy(dtype="datetime64[ns]")
    lo = np.searchsorted(times, ticks - np.timedelta64(rule["durationSeconds"], "s"), side="left")  # gte
    hi = np.searchsorted(times, ticks, side="right")                                                # <= t
    count = hi - lo
    return (count > 0) & (nulls[hi] - nulls[lo] == 0) & (breaches[hi] - breaches[lo] == count)


def rule_scores(df: pd.DataFrame, rules: list[dict], checks: pd.DataFrame) -> pd.DataFrame:
    """Score the rule set on given checks (the LSTM's live checks or readings).

    checks: DataFrame[timestamp, valid_until, ...]. Returns timestamp, error (1.0 when
    any rule fires, else 0.0), valid_until, and one boolean column per rule name."""
    rules = validate_rules(rules)
    out = pd.DataFrame({"timestamp": pd.to_datetime(checks["timestamp"]).to_numpy(),
                        "valid_until": pd.to_datetime(checks["valid_until"]).to_numpy()})
    fired = np.zeros(len(out), dtype=bool)
    for rule in rules:
        hit = rule_fires(df, rule, out["timestamp"]) if len(out) else np.zeros(0, dtype=bool)
        out[rule["name"]] = hit
        fired |= hit
    out.insert(1, "error", fired.astype(float))
    return out
