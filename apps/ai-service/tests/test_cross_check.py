"""
Stage 2 M5 tests: the real-alert cross-check of the static-rule simulator, on
hand-made timelines and a synthetic snapshot only (no database).

Run from apps/ai-service with the venv active:
    python -m unittest discover -s tests -v
"""

import json
import os
import shutil
import sys
import tempfile
import unittest

import numpy as np
import pandas as pd

AI_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, AI_DIR)
sys.path.insert(0, os.path.join(AI_DIR, "eval"))
sys.path.insert(0, os.path.join(AI_DIR, "tests"))

import cross_check as X
import evaluate as E
import inject_faults as F
from test_lstm_pipeline import make_metrics

T0 = pd.Timestamp("2026-12-01 00:00:00")
CPU = {"name": "High CPU", "metricField": "CPU_USAGE", "operator": "GREATER_THAN", "threshold": 80.0,
       "durationSeconds": 100, "cross_check": True}
MEM = {"name": "High memory", "metricField": "MEM_USAGE", "operator": "GREATER_THAN", "threshold": 90.0,
       "durationSeconds": 60, "cross_check": True}
LOAD = {"name": "High load", "metricField": "LOAD_AVERAGE", "operator": "GREATER_THAN", "threshold": 4.0,
        "durationSeconds": 60, "cross_check": False}
VM1, VM2 = F.DEFAULT_SERVERS["InfraServer01"], F.DEFAULT_SERVERS["InfraServer02"]


def sec(s) -> pd.Timestamp:
    return T0 + pd.Timedelta(seconds=s)


def cpu_rows(n=150) -> pd.DataFrame:
    """A reading every 12 s from T0; CPU 90 % from 600 s to 1200 s, 50 % otherwise.
    CPU > 80 % for 100 s first fires at the 690 s check (the 588 s reading has just left
    the window [590, 690]) and last fires at 1200 s."""
    t = np.arange(n) * 12
    return pd.DataFrame({"timestamp": [sec(s) for s in t], "cpuUsage": np.where((t >= 600) & (t <= 1200), 90.0, 50.0)})


def alert(created_s, status="OPEN", resolved_s=None, threshold=80.0, rule="High CPU", server=VM1, id_=None):
    return {"id": id_ or f"a{created_s}", "rule": rule, "server_id": server, "created": sec(created_s).isoformat(),
            "status": status, "incident_id": "i1", "resolved": None if resolved_s is None else sec(resolved_s).isoformat(),
            "incident_status": "RESOLVED" if status == "RESOLVED" else "OPEN",
            "details": {"value": 90.0, "threshold": threshold, "metricField": "CPU_USAGE"}}


class TestCompareRule(unittest.TestCase):
    def compare(self, alerts):
        return X.compare_rule(cpu_rows(), CPU, alerts, T0, sec(1790))

    def test_the_firing_period_is_the_one_worked_out_by_hand(self):
        res = self.compare([])
        self.assertEqual(res["firing_starts"], 1)
        self.assertEqual(res["firing_checks"], (1200 - 690) // 30 + 1)
        self.assertEqual(res["no_alert"][0]["firing_start"], sec(690).isoformat())
        self.assertEqual(res["checks"], 1790 // 30)

    def test_alert_at_the_firing_start_matches_both_ways(self):
        res = self.compare([alert(690.4)])
        self.assertEqual((res["real_alerts"], res["explained"], res["not_simulated"]), (1, 1, []))
        self.assertEqual((res["raised"], res["suppressed"], res["no_alert"]), (1, 0, []))

    def test_alert_one_check_late_still_counts_as_raised(self):
        res = self.compare([alert(720.3)])
        self.assertEqual((res["explained"], res["raised"], res["no_alert"]), (1, 1, []))

    def test_alert_two_checks_late_is_not_the_alert_of_this_firing_start(self):
        res = self.compare([alert(750.3)])
        self.assertEqual((res["explained"], res["raised"], len(res["no_alert"])), (1, 0, 1))

    def test_alert_one_check_early_counts_as_raised(self):
        res = self.compare([alert(660.2)])  # live saw the 660 s check fire; the simulation fires from 690 s
        self.assertEqual((res["raised"], res["no_alert"]), (1, []))
        self.assertEqual(len(res["not_simulated"]), 1)  # ...but check A still reports it for a look

    def test_live_may_see_rows_that_arrived_after_the_check(self):
        # created at 689 s: at the 660 s check the rule does not fire yet, at 689 s it does
        res = self.compare([alert(689.0)])
        self.assertEqual((res["explained"], res["not_simulated"]), (1, []))

    def test_firing_start_without_any_alert_is_a_mismatch(self):
        res = self.compare([])
        self.assertEqual((res["raised"], res["suppressed"], len(res["no_alert"])), (0, 0, 1))
        readings = res["no_alert"][0]["readings"]
        self.assertEqual(readings[0], [sec(600).isoformat(timespec="milliseconds"), 90.0])  # the window [590, 690]

    def test_an_alert_still_open_from_before_suppresses(self):
        res = self.compare([alert(-1000)])  # created before the range, still OPEN today
        self.assertEqual((res["real_alerts"], res["suppressed"], res["no_alert"]), (0, 1, []))

    def test_an_alert_resolved_after_the_firing_start_suppresses(self):
        res = self.compare([alert(-1000, status="RESOLVED", resolved_s=900)])
        self.assertEqual((res["suppressed"], res["no_alert"]), (1, []))

    def test_an_alert_resolved_before_the_firing_start_does_not(self):
        res = self.compare([alert(-1000, status="RESOLVED", resolved_s=300)])
        self.assertEqual((res["suppressed"], len(res["no_alert"])), (0, 1))

    def test_a_real_alert_the_simulation_does_not_explain(self):
        res = self.compare([alert(300.2), alert(690.4)])
        self.assertEqual((res["real_alerts"], res["explained"]), (2, 1))
        m = res["not_simulated"][0]
        self.assertEqual((m["check"], m["fires_at_check"], m["fires_at_created"]), (sec(300).isoformat(), False, False))
        self.assertTrue(all(v == 50.0 for _, v in m["readings"]))

    def test_an_alert_raised_with_another_threshold_is_not_explained(self):
        res = self.compare([alert(690.4, threshold=1.0)])
        self.assertEqual((res["explained"], len(res["not_simulated"])), (0, 1))
        self.assertEqual(res["not_simulated"][0]["alert_threshold"], 1.0)

    def test_alerts_outside_the_range_are_not_checked_in_a(self):
        res = X.compare_rule(cpu_rows(), CPU, [alert(690.4)], sec(700), sec(1790))
        self.assertEqual(res["real_alerts"], 0)

    def test_open_until(self):
        self.assertIsNone(X.open_until(alert(0)))
        self.assertEqual(X.open_until(alert(0, status="RESOLVED", resolved_s=60)), sec(60))

    def test_check_ticks_are_on_the_half_minute_after_the_start(self):
        ticks = X.check_ticks(sec(12.5), sec(91))
        self.assertEqual(list(ticks), [sec(30), sec(60), sec(90)])


class TestRun(unittest.TestCase):
    """End to end on a synthetic snapshot: two servers, a CPU fault on VM1 with a real
    alert and a memory fault on VM2 whose alert is missing."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.artifacts = os.path.join(self.tmp, "artifacts")
        for sid in (VM1, VM2):
            os.makedirs(os.path.join(self.artifacts, sid))
            with open(os.path.join(self.artifacts, sid, "config.json"), "w") as f:
                json.dump({"data": {"data_end": T0.isoformat(sep=" ")}}, f)
        frames = []
        for sid, col, value in ((VM1, "cpuUsage", 95.0), (VM2, "memUsage", 97.0)):
            df = make_metrics(400, start=(T0 - pd.Timedelta(minutes=20)).to_pydatetime(), seed=1)
            df.loc[(df["timestamp"] >= sec(1200)) & (df["timestamp"] <= sec(1800)), col] = value
            df["serverId"] = sid
            frames.append(df)
        self.snapshot = os.path.join(self.tmp, "snapshots", "dev-20261201T010000.csv")
        E.save_snapshot(pd.concat(frames, ignore_index=True), self.snapshot, T0 - pd.Timedelta(minutes=21),
                        sec(3600), metric_rules=[CPU, MEM, LOAD])
        self.rules = os.path.join(self.tmp, "static_rules.json")
        with open(self.rules, "w") as f:
            json.dump({"rules": [CPU, MEM, LOAD]}, f)
        self.results = os.path.join(self.tmp, "results")
        self.calls = []

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def fetch(self, alerts):
        def fake(sids, rule_names, start, end):
            self.calls.append((sids, rule_names, start, end))
            return alerts
        return fake

    def run_check(self, alerts):
        return X.run(self.snapshot, artifacts_dir=self.artifacts, rules_path=self.rules, results_dir=self.results,
                     fetch=self.fetch(alerts))

    def db_row(self, created_s, rule, server):
        threshold = {"High CPU": CPU, "High memory": MEM}[rule]["threshold"]
        a = alert(created_s, rule=rule, server=server, threshold=threshold)
        return {**a, "created": sec(created_s).to_pydatetime(), "details": json.dumps(a["details"])}

    def test_finds_the_missing_alert_and_reproduces(self):
        # readings every 10 s, breach from 1200 s: CPU > 80 % for 100 s first fires once the
        # 1190 s reading has left its window (1290 s check); memory > 90 % for 60 s at 1260 s
        out, status, r = self.run_check([self.db_row(1290.4, "High CPU", VM1)])
        self.assertEqual(status, "written")
        self.assertEqual(self.calls, [(sorted([VM1, VM2]), ["High CPU", "High memory"], T0.to_pydatetime(),
                                       sec(3600).to_pydatetime())])
        self.assertEqual((r["rules"], r["excluded_rules"]), (["High CPU", "High memory"], ["High load"]))
        self.assertEqual(r["verdict"], "mismatches")
        self.assertEqual(r["real_alerts_not_simulated"], [])
        self.assertEqual([(m["rule"], m["server"], m["firing_start"]) for m in r["firing_starts_without_alert"]],
                         [("High memory", "InfraServer02", sec(1260).isoformat())])
        self.assertEqual(r["per_rule"]["High CPU"]["InfraServer01"]["raised"], 1)
        self.assertEqual(r["per_rule"]["High CPU"]["InfraServer02"]["firing_starts"], 0)
        with open(os.path.join(out, "cross_check.md"), encoding="utf-8") as f:
            md = f.read()
        self.assertIn("Verdict: **mismatches**", md)
        self.assertIn("- High memory, InfraServer02, " + sec(1260).isoformat(), md)
        # the alerts were read once and kept next to the snapshot; a rerun reuses them
        self.assertTrue(os.path.isfile(X.alerts_path(self.snapshot)))
        self.assertEqual(self.run_check([])[1], "reproduced")
        self.assertEqual(len(self.calls), 1)

    def test_match_when_every_firing_start_has_its_alert(self):
        _, _, r = self.run_check([self.db_row(1290.4, "High CPU", VM1), self.db_row(1260.2, "High memory", VM2)])
        self.assertEqual(r["verdict"], "match")
        self.assertEqual(r["totals"]["real_alerts"], 2)
        self.assertEqual(r["totals"]["explained"], 2)

    def test_changed_alert_file_is_refused(self):
        self.run_check([self.db_row(1290.4, "High CPU", VM1)])
        path = X.alerts_path(self.snapshot)
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        doc["rows"] = []
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        with self.assertRaisesRegex(X.CrossCheckError, "different content"):
            self.run_check([])

    def test_refuses_a_snapshot_with_other_rules(self):
        with open(self.rules, "w") as f:
            json.dump({"rules": [CPU, {**MEM, "threshold": 95.0}, LOAD]}, f)
        with self.assertRaisesRegex(X.CrossCheckError, "rules differ"):
            self.run_check([])
        self.assertEqual(self.calls, [])

    # The CLI checks the frozen models before the snapshot, so this needs the git-ignored local
    # copy in eval/frozen_models (absent in CI and fresh checkouts).
    @unittest.skipUnless(os.path.isdir(E.FROZEN_MODELS_DIR),
                         "needs the git-ignored eval/frozen_models copy")
    def test_cli_refusal_exit_code(self):
        os.remove(self.snapshot + ".json")
        with open(self.snapshot + ".json", "w") as f:
            json.dump({"csv_sha256": "0" * 64}, f)
        self.assertEqual(X.main(["--snapshot", self.snapshot]), 2)


if __name__ == "__main__":
    unittest.main()
