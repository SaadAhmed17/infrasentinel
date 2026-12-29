"""
Stage 2 M4b tests: the static-rule baseline (METRIC_THRESHOLD rules as the live rule
engine evaluates them), on hand-made timelines only (no database).

Run from apps/ai-service with the venv active:
    python -m unittest discover -s tests -v
"""

import os
import sys
import unittest

import numpy as np
import pandas as pd

AI_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, AI_DIR)
sys.path.insert(0, os.path.join(AI_DIR, "eval"))

import baseline_rules as B
import scoring as S

import lstm_config as C

T0 = pd.Timestamp("2026-12-01 00:00:00")
CPU80 = {"name": "High CPU", "metricField": "CPU_USAGE", "operator": "GREATER_THAN",
         "threshold": 80.0, "durationSeconds": 60}
MEM_LOW = {"name": "Low memory", "metricField": "MEM_USAGE", "operator": "LESS_THAN",
           "threshold": 10.0, "durationSeconds": 60}


def sec(s) -> pd.Timestamp:
    return T0 + pd.Timedelta(seconds=s)


def rows(n=40, step=12, **cols) -> pd.DataFrame:
    """A reading every `step` s from T0; every feature 50.0 unless given as {feature: values}."""
    df = pd.DataFrame({"timestamp": [sec(i * step) for i in range(n)]})
    for f in C.FEATURE_COLUMNS:
        df[f] = 50.0
    for f, v in cols.items():
        df[f] = np.asarray(v, dtype=float)
    return df


def fires(df, rule, *at):
    return list(B.rule_fires(df, rule, [sec(s) for s in at]))


def reference(df, rule, tick) -> bool:
    """rule-engine.service.ts evaluateMetricRule, line by line, for one server and tick."""
    recent = df[(df["timestamp"] >= tick - pd.Timedelta(seconds=rule["durationSeconds"]))
                & (df["timestamp"] <= tick)]
    if len(recent) == 0:
        return False
    values = recent[B.FIELD_MAP[rule["metricField"]]]
    if values.isna().any():
        return False
    if rule["operator"] == "GREATER_THAN":
        return bool((values > rule["threshold"]).all())
    return bool((values < rule["threshold"]).all())


class TestOneRule(unittest.TestCase):
    def test_fires_only_when_every_reading_in_the_window_breaches(self):
        df = rows(cpuUsage=[50.0] * 10 + [90.0] * 30)  # 50 % up to 108 s, 90 % from 120 s
        # window [t-60, t]: up to t = 168 s the 50 % reading at 108 s is inside -> no;
        # from t = 169 s the oldest reading inside is the one at 120 s -> fires
        self.assertEqual(fires(df, CPU80, 150, 168, 169, 300), [False, False, True, True])

    def test_window_start_is_inclusive(self):
        df = rows(cpuUsage=[50.0] + [90.0] * 39)  # only the reading at 0 s is low
        self.assertEqual(fires(df, CPU80, 60), [False])        # 0 s is inside [0, 60]
        df["timestamp"] = df["timestamp"] - pd.Timedelta(milliseconds=1)
        self.assertEqual(fires(df, CPU80, 60), [True])         # now just outside

    def test_readings_after_the_check_are_not_seen(self):
        df = rows(cpuUsage=[90.0] * 6 + [10.0] * 34)  # high until 60 s, low from 72 s
        self.assertEqual(fires(df, CPU80, 60, 71, 72), [True, True, False])

    def test_breach_is_strict(self):
        self.assertEqual(fires(rows(cpuUsage=[80.0] * 40), CPU80, 120), [False])
        self.assertEqual(fires(rows(cpuUsage=[80.01] * 40), CPU80, 120), [True])

    def test_less_than(self):
        mem = [5.0] * 20 + [10.0] * 20
        self.assertEqual(fires(rows(memUsage=mem), MEM_LOW, 120, 240, 300), [True, False, False])

    def test_a_null_in_the_rules_field_skips_the_rule(self):
        cpu = [90.0] * 40
        cpu[10] = np.nan                          # reading at 120 s
        df = rows(cpuUsage=cpu)
        self.assertEqual(fires(df, CPU80, 119, 120, 180, 181), [True, False, False, True])

    def test_a_null_in_another_field_does_not_matter(self):
        load = [np.nan] * 40
        self.assertEqual(fires(rows(cpuUsage=[90.0] * 40, loadAverage=load), CPU80, 120), [True])

    def test_no_reading_in_the_window_means_no_alert(self):
        df = rows(n=10, cpuUsage=[90.0] * 10)    # agent stops after 108 s
        self.assertEqual(fires(df, CPU80, 108, 168, 169, 600), [True, True, False, False])

    def test_one_breaching_reading_is_enough_when_it_is_the_only_one(self):
        df = rows(n=2, step=100, cpuUsage=[50.0, 90.0])  # readings at 0 s and 100 s
        # at 100 s the window [40, 100] holds only the 90 % reading: the live code fires
        self.assertEqual(fires(df, CPU80, 60, 100, 130), [False, True, True])

    def test_before_any_reading(self):
        self.assertEqual(fires(rows(cpuUsage=[90.0] * 40), CPU80, -30), [False])

    def test_unsorted_rows(self):
        df = rows(cpuUsage=[50.0] * 10 + [90.0] * 30)
        self.assertEqual(fires(df.iloc[::-1], CPU80, 168, 169), [False, True])

    def test_matches_the_live_logic_on_random_data(self):
        rng = np.random.default_rng(0)
        n = 600
        gaps = rng.choice([10, 12, 13, 45, 200], size=n, p=[0.4, 0.4, 0.1, 0.07, 0.03])
        df = pd.DataFrame({"timestamp": T0 + pd.to_timedelta(np.cumsum(gaps), unit="s")})
        for f in C.FEATURE_COLUMNS:
            df[f] = rng.uniform(0, 100, n)
        df.loc[rng.random(n) < 0.03, "cpuUsage"] = np.nan
        df.loc[300:420, "cpuUsage"] = 95.0
        df.loc[100:160, "memUsage"] = 3.0
        ticks = pd.date_range(T0, df["timestamp"].iloc[-1] + pd.Timedelta(minutes=5), freq="30s")
        for rule in (CPU80, MEM_LOW, {**CPU80, "name": "c", "durationSeconds": 100, "threshold": 20.0}):
            got = B.rule_fires(df, rule, ticks)
            want = [reference(df, rule, t) for t in ticks]
            self.assertEqual(list(got), want)
            self.assertTrue(any(want))  # the random data really exercises firing


class TestRuleSet(unittest.TestCase):
    def checks(self, times):
        t = pd.to_datetime([sec(s) for s in times])
        return pd.DataFrame({"timestamp": t, "error": 0.5, "valid_until": t + pd.Timedelta(seconds=30)})

    def test_any_rule_firing_is_an_alarm(self):
        df = rows(n=60, cpuUsage=[90.0] * 20 + [50.0] * 40, memUsage=[50.0] * 30 + [5.0] * 30)
        out = B.rule_scores(df, [CPU80, MEM_LOW], self.checks([120, 300, 480, 600]))
        self.assertEqual(list(out.columns), ["timestamp", "error", "valid_until", "High CPU", "Low memory"])
        self.assertEqual(list(out["High CPU"]), [True, False, False, False])
        self.assertEqual(list(out["Low memory"]), [False, False, True, True])
        self.assertEqual(list(out["error"]), [1.0, 0.0, 1.0, 1.0])

    def test_scores_exactly_the_given_checks(self):
        df = rows(cpuUsage=[90.0] * 40)
        chk = self.checks([90, 120, 330])
        out = B.rule_scores(df, [CPU80], chk)
        np.testing.assert_array_equal(out["timestamp"].to_numpy(), chk["timestamp"].to_numpy())
        np.testing.assert_array_equal(out["valid_until"].to_numpy(), chk["valid_until"].to_numpy())

    def test_no_checks(self):
        out = B.rule_scores(rows(), [CPU80], self.checks([]))
        self.assertEqual(len(out), 0)

    def test_goes_through_the_scoring_code_as_one_alert_per_lasting_breach(self):
        # CPU high from 120 s to 600 s, then again from 1200 s: two simulated alerts
        n = 150
        t = np.arange(n) * 12
        cpu = np.where(((t >= 120) & (t <= 600)) | (t >= 1200), 90.0, 50.0)
        df = rows(n=n, cpuUsage=cpu)
        out = B.rule_scores(df, [CPU80], self.checks(range(0, 1800, 30)))
        alarms = S.alarm_times(out, B.RULE_THRESHOLD, B.RULE_K)
        self.assertEqual(alarms[0], sec(180))                # first check with 60 s of breach
        self.assertEqual(alarms[-1], sec(1770))
        self.assertEqual([e[0] for e in S.episodes(alarms)], [sec(180), sec(1260)])


class TestValidateRules(unittest.TestCase):
    def test_keeps_only_the_rule_fields(self):
        got = B.validate_rules([{**CPU80, "id": "x", "severity": "HIGH", "threshold": 80}])
        self.assertEqual(got, [{**CPU80, "threshold": 80.0}])

    def test_refusals(self):
        bad = [
            [],
            [{**CPU80, "threshold": None}],
            [{k: v for k, v in CPU80.items() if k != "durationSeconds"}],
            [{**CPU80, "metricField": "GPU_USAGE"}],
            [{**CPU80, "operator": "EQUALS"}],
            [{**CPU80, "durationSeconds": 0}],
            [CPU80, CPU80],
        ]
        for rules in bad:
            with self.subTest(rules=rules), self.assertRaises(B.RuleError):
                B.validate_rules(rules)

    def test_field_map_covers_every_feature(self):
        self.assertEqual(sorted(B.FIELD_MAP.values()), sorted(C.FEATURE_COLUMNS))


if __name__ == "__main__":
    unittest.main()
