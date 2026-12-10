"""
Stage 2 M3b scoring tests: synthetic timelines whose answers are worked out by hand.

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

import scoring as S

import lstm_config as C
import train as T

T0 = pd.Timestamp("2026-12-01 00:00:00")
SID = "srv-1"


def at(h=0, m=0, s=0) -> pd.Timestamp:
    return T0 + pd.Timedelta(hours=h, minutes=m, seconds=s)


def reading_points(times, errors) -> pd.DataFrame:
    """Score points like evaluate.reading_scores: each holds until the next reading, at most 30 s."""
    t = pd.Series(pd.to_datetime(list(times)))
    nxt = t.shift(-1)
    cap = t + pd.Timedelta(seconds=30)
    return pd.DataFrame({"timestamp": t, "error": list(errors), "valid_until": nxt.where(nxt < cap, cap)})


def check_points(times, errors) -> pd.DataFrame:
    """Score points like evaluate.live_checks: each holds until the next 30 s check."""
    t = pd.Series(pd.to_datetime(list(times)))
    return pd.DataFrame({"timestamp": t, "error": list(errors), "valid_until": t + pd.Timedelta(seconds=30)})


def label(id_, kind, start, end, fault_type=None, intensity=None, status="completed", **extra):
    row = {"id": id_, "server_id": SID, "server_name": "InfraServer01", "kind": kind, "fault_type": fault_type,
           "intensity": intensity, "status": status, "dry_run": False,
           "start_api_utc": start.isoformat(), "end_api_utc": end.isoformat()}
    row.update(extra)
    return row


class TestBuildingBlocks(unittest.TestCase):
    def test_same_gap_rule_as_the_model(self):
        self.assertEqual(S.MAX_GAP_SECONDS, C.MAX_GAP_SECONDS)

    def test_no_data_periods(self):
        rows = [at(0, 0, 10), at(0, 0, 20), at(0, 0, 50), at(0, 2, 0)]
        gaps = S.no_data_periods(rows, at(0), at(0, 3))
        # 10 s before the first row and 30 s exactly are still covered; 70 s and the
        # 60 s after the last row are not
        self.assertEqual(gaps, [(at(0, 0, 50), at(0, 2)), (at(0, 2), at(0, 3))])
        self.assertEqual(S.no_data_periods([], at(0), at(1)), [(at(0), at(1))])

    def test_alarm_needs_k_in_a_row_without_a_gap(self):
        t = [at(0, 0, 10 * i) for i in range(6)] + [at(0, 1, 40), at(0, 1, 50)]  # 50 s gap before 01:40
        err = [1, 1, 1, 0, 1, 1, 1, 1]
        df = reading_points(t, err)
        self.assertEqual(S.alarm_times(df, 0.5, 1), [x for x, e in zip(t, err) if e])
        self.assertEqual(S.alarm_times(df, 0.5, 3), [at(0, 0, 20)])  # run 4-5 is broken by the gap
        self.assertEqual(S.alarm_times(df, 0.5, 2), [at(0, 0, 10), at(0, 0, 20), at(0, 0, 50), at(0, 1, 50)])
        self.assertEqual(S.alarm_times(reading_points([at()], [0.5]), 0.5, 1), [])  # above, not equal

    def test_k_counts_consecutive_30s_checks(self):
        # checks at :00 :30 1:00 1:30, then 2:30 (the 2:00 check got no score), 3:00
        t = [at(0, 0, 0), at(0, 0, 30), at(0, 1, 0), at(0, 1, 30), at(0, 2, 30), at(0, 3, 0)]
        df = check_points(t, [0, 1, 1, 1, 1, 1])
        self.assertEqual(S.alarm_times(df, 0.5, 2), [at(0, 1, 0), at(0, 1, 30), at(0, 3, 0)])
        self.assertEqual(S.alarm_times(df, 0.5, 3), [at(0, 1, 30)])
        self.assertEqual(S.scorable_time(df), [(at(0), at(0, 2)), (at(0, 2, 30), at(0, 3, 30))])

    def test_episodes_split_after_more_than_5_minutes(self):
        eps = S.episodes([at(0, 0), at(0, 5), at(0, 10, 1), at(0, 10, 11)])
        self.assertEqual(eps, [(at(0, 0), at(0, 5), 2), (at(0, 10, 1), at(0, 10, 11), 2)])

    def test_wilson_known_values(self):
        w = S.wilson(8, 10)
        self.assertAlmostEqual(w["low"], 0.4902, places=4)
        self.assertAlmostEqual(w["high"], 0.9433, places=4)
        self.assertEqual(S.wilson(0, 5)["low"], 0.0)
        self.assertAlmostEqual(S.wilson(5, 5)["high"], 1.0)
        self.assertIsNone(S.wilson(0, 0))

    def test_poisson_known_values(self):
        z = S.poisson_rate(0, 1.0)
        self.assertEqual(z["low"], 0.0)
        self.assertAlmostEqual(z["high"], 3.6889, places=4)
        two = S.poisson_rate(2, 2.0)  # 2 alarms in 2 days
        self.assertAlmostEqual(two["value"], 1.0)
        self.assertAlmostEqual(two["low"], 0.2422 / 2, places=4)
        self.assertAlmostEqual(two["high"], 7.2247 / 2, places=4)
        self.assertIsNone(S.poisson_rate(1, 0.0))

    def test_threshold_formula_matches_training(self):
        errors = np.random.default_rng(0).gamma(2.0, 0.003, 5000)
        self.assertEqual(S.threshold_for(errors, C.THRESHOLD_PERCENTILE, C.THRESHOLD_MARGIN),
                         T.compute_threshold(errors))
        self.assertEqual(S.threshold_for(errors, 99, 1.5), float(np.percentile(errors, 99) * 1.5))

    def test_interval_arithmetic(self):
        base = [(at(0), at(2))]
        self.assertEqual(S.subtract(base, [(at(0, 30), at(1)), (at(1, 30), at(3))]),
                         [(at(0), at(0, 30)), (at(1), at(1, 30))])
        self.assertEqual(S.seconds([(at(0), at(1)), (at(0, 30), at(1, 30))]), 5400)


class TestEvaluateSetting(unittest.TestCase):
    """One server, 10 h. Every 10 s a reading, except no data from 5:00 to 5:05.

    F1 cpu/high    1:00-1:05  high errors 1:02:00-1:03:00 (7 readings) -> detected
    F2 memory/low  2:00-2:05  nothing -> missed
    F3 disk/high   4:58-5:01  window reaches the no-data gap -> unscorable
    F4 network/low 3:00-3:02  stopped_early -> skipped
    F5 cpu/low     6:00-6:05  unlabelled load 6:04-6:06 -> unscorable
    b-old benign   1:30-1:31  superseded by b-new -> its window is normal time
    b-new benign   1:40-1:44  one high reading at 1:41 -> benign alarm (also a false alarm)
    normal         6:50-10:00, minus unlabelled load 7:00-7:03 + 10 min cooldown
    other alarms:  1:10 (F1 cooldown, ignored), 7:01 (unlabelled load, ignored),
                   8:10 + 8:14 (one alert = one false alarm), 8:25 (another)
    Every reading is scored (score points = readings), so scorable time = data time.
    """

    def setUp(self):
        self.times = [t for t in pd.date_range(at(0), at(10), freq="10s") if not (at(5) < t < at(5, 5))]
        high = set(pd.date_range(at(1, 2), at(1, 3), freq="10s"))
        high |= {at(1, 10), at(1, 41), at(7, 1), at(8, 10), at(8, 14), at(8, 25)}
        self.scores = reading_points(self.times, [1.0 if t in high else 0.001 for t in self.times])
        self.labels = [
            label("F1", "fault", at(1), at(1, 5), "cpu", "high"),
            label("F2", "fault", at(2), at(2, 5), "memory", "low"),
            label("F3", "fault", at(4, 58), at(5, 1), "disk", "high"),
            label("F4", "fault", at(3), at(3, 2), "network", "low", status="stopped_early"),
            label("F5", "fault", at(6), at(6, 5), "cpu", "low"),
            label("b-old", "benign_busy", at(1, 30), at(1, 31), "benign_copy"),
            label("b-new", "benign_busy", at(1, 40), at(1, 44), "benign_copy", supersedes="b-old"),
            label("N", "normal", at(6, 50), at(10)),
        ]
        self.unlabelled = [{"server_id": SID, "start_api_utc": at(6, 4).isoformat(), "end_api_utc": at(6, 6).isoformat()},
                           {"server_id": SID, "start_api_utc": at(7).isoformat(), "end_api_utc": at(7, 3).isoformat()}]

    def drop_scores(self, start, end):
        """Readings still arrive (so no no-data period) but get no score, like a warm-up."""
        self.scores = self.scores[(self.scores["timestamp"] < start) | (self.scores["timestamp"] >= end)]

    def run_k(self, k):
        return S.evaluate_setting(self.labels, self.unlabelled, {SID: self.times},
                                  {SID: self.scores}, {SID: 0.5}, k, {SID: (at(0), at(10))})

    NORMAL_S = (3 * 3600 + 10 * 60) - 13 * 60 + 260 + 440

    def test_k1_known_answers(self):
        r = self.run_k(1)
        ev = {e["id"]: e for e in r["events"]}
        self.assertEqual({i: e["status"] for i, e in ev.items()},
                         {"F1": "complete", "F2": "complete", "F3": "unscorable", "F4": "skipped",
                          "F5": "unscorable", "b-old": "superseded", "b-new": "complete"})
        self.assertIn("no data", ev["F3"]["reason"])
        self.assertIn("unlabelled", ev["F5"]["reason"])
        self.assertEqual((ev["F1"]["detected"], ev["F1"]["delay_s"], ev["F1"]["alarms"]), (True, 120.0, 7))
        self.assertEqual((ev["F2"]["detected"], ev["F2"]["delay_s"]), (False, None))
        self.assertEqual((r["recall"]["value"], r["recall"]["n"]), (0.5, 2))
        self.assertEqual(r["recall_by_type"]["cpu"]["value"], 1.0)
        self.assertEqual(r["recall_by_type"]["memory"]["value"], 0.0)
        self.assertEqual(r["recall_by_intensity"]["high"]["n"], 1)
        self.assertEqual(r["median_delay_s"], 120.0)
        self.assertEqual(r["benign"], {"events": 1, "alarmed": 1})
        self.assertEqual(r["counts"], {"complete": 3, "unscorable": 2, "skipped": 1, "superseded": 1})
        fa = r["false_alarms"]
        # 1:41 (benign) + 8:10/8:14 + 8:25 -> 3 alerts (false alarms) from 4 alarms
        self.assertEqual((fa["alerts"], fa["alarms"]), (3, 4))
        # normal time: 6:50-10:00 minus 7:00-7:13, plus b-old 1:30-1:34:20 and b-new 1:40-1:47:20
        self.assertAlmostEqual(fa["normal_hours"], self.NORMAL_S / 3600)
        self.assertAlmostEqual(fa["per_server_day"]["value"], 3 / (self.NORMAL_S / 86400))
        self.assertEqual(fa["servers"][SID]["raised_at"],
                         [at(1, 41).isoformat(), at(8, 10).isoformat(), at(8, 25).isoformat()])

    def test_k3_needs_three_readings_in_a_row(self):
        r = self.run_k(3)
        ev = {e["id"]: e for e in r["events"]}
        self.assertEqual((ev["F1"]["delay_s"], ev["F1"]["alarms"]), (140.0, 5))
        self.assertEqual(r["false_alarms"]["alerts"], 0)  # every other alarm is a single reading
        self.assertEqual(r["benign"], {"events": 1, "alarmed": 0})

    def test_warm_up_without_scores_is_not_covered_time(self):
        self.drop_scores(at(9), at(9, 4))  # readings 9:00:00-9:03:50 have no score
        fa = self.run_k(1)["false_alarms"]
        self.assertAlmostEqual(fa["normal_hours"], (self.NORMAL_S - 240) / 3600)

    def test_event_without_any_score_is_unscorable(self):
        self.drop_scores(at(1, 59), at(2, 9))  # all of F2's window [2:00, 2:08:20]
        ev = {e["id"]: e for e in self.run_k(1)["events"]}
        self.assertEqual((ev["F2"]["status"], ev["F2"]["reason"]), ("unscorable", "no score in [start, end + 200 s]"))
        self.setUp()
        self.drop_scores(at(2), at(2, 8))  # scores left at 2:08:00-2:08:20 are enough
        self.assertEqual({e["id"]: e for e in self.run_k(1)["events"]}["F2"]["status"], "complete")

    def test_alert_open_from_a_fault_is_not_raised_again_in_normal_time(self):
        """Fault 0:10-0:15 (cooldown to 0:25), normal 0:25-1:00. Alarms every 4 min from
        0:12 to 0:28 are one alert raised during the fault: no false alarm, but the 0:28
        alarm is still counted as a raw alarm in normal time. 0:40 raises a new alert."""
        times = list(pd.date_range(at(0), at(1), freq="30s"))
        high = {at(0, 12), at(0, 16), at(0, 20), at(0, 24), at(0, 28), at(0, 40)}
        scores = check_points(times, [1.0 if t in high else 0.0 for t in times])
        labels = [label("F", "fault", at(0, 10), at(0, 15), "cpu", "high"), label("N", "normal", at(0, 25), at(1))]
        r = S.evaluate_setting(labels, [], {SID: times}, {SID: scores}, {SID: 0.5}, 1, {SID: (at(0), at(1))})
        fa = r["false_alarms"]
        self.assertEqual((fa["alerts"], fa["alarms"]), (1, 2))
        self.assertEqual(fa["servers"][SID]["raised_at"], [at(0, 40).isoformat()])
        self.assertAlmostEqual(fa["normal_hours"], 35 / 60)

    def test_alert_already_open_at_the_fault_start(self):
        """An alarm in the 5 min before a fault keeps the simulated alert open when it starts:
        recall is also counted without such faults. 300 s before counts, 310 s does not; an
        alarm exactly at the start is a detection, not 'before'."""
        r = self.run_k(1)
        ev = {e["id"]: e for e in r["events"]}
        self.assertEqual((ev["F1"]["alert_open_at_start"], ev["F2"]["alert_open_at_start"]), (False, False))
        self.assertIsNone(ev["F3"]["alert_open_at_start"])  # unscorable
        self.assertEqual(r["recall_alert_not_open"]["value"], r["recall"]["value"])
        self.assertEqual(r["alert_open_at_start"], {"faults": 0, "detected": 0})

        self.scores.loc[self.scores["timestamp"] == at(0, 55), "error"] = 1.0  # 300 s before F1
        self.scores.loc[self.scores["timestamp"] == at(1, 59, 50), "error"] = 1.0  # 10 s before F2
        r = self.run_k(1)
        ev = {e["id"]: e for e in r["events"]}
        self.assertEqual((ev["F1"]["alert_open_at_start"], ev["F1"]["detected"]), (True, True))
        self.assertEqual((ev["F2"]["alert_open_at_start"], ev["F2"]["detected"]), (True, False))
        self.assertEqual((r["recall"]["value"], r["recall_alert_not_open"]["value"]), (0.5, 0.0))
        self.assertEqual((r["high_recall_alert_not_open"]["value"], r["high_recall_alert_not_open"]["n"]), (0.0, 1))
        self.assertEqual(r["alert_open_at_start"], {"faults": 2, "detected": 1})

        self.setUp()
        self.scores.loc[self.scores["timestamp"] == at(0, 54, 50), "error"] = 1.0  # 310 s before F1
        self.scores.loc[self.scores["timestamp"] == at(2), "error"] = 1.0  # exactly at F2's start
        ev = {e["id"]: e for e in self.run_k(1)["events"]}
        self.assertEqual(ev["F1"]["alert_open_at_start"], False)
        self.assertEqual((ev["F2"]["alert_open_at_start"], ev["F2"]["detected"]), (False, True))

    def test_window_end_is_inclusive_and_bounded(self):
        # a high reading exactly at end + 200 s still detects F2; one at + 210 s would not
        self.scores.loc[self.scores["timestamp"] == at(2, 5, 200), "error"] = 1.0
        self.assertTrue({e["id"]: e for e in self.run_k(1)["events"]}["F2"]["detected"])
        self.scores.loc[self.scores["timestamp"] == at(2, 5, 200), "error"] = 0.001
        self.scores.loc[self.scores["timestamp"] == at(2, 5, 210), "error"] = 1.0
        self.assertFalse({e["id"]: e for e in self.run_k(1)["events"]}["F2"]["detected"])

    def test_event_outside_the_range_is_unscorable(self):
        r = S.evaluate_setting(self.labels, self.unlabelled, {SID: list(self.scores["timestamp"])},
                               {SID: self.scores}, {SID: 0.5}, 1, {SID: (at(1, 30), at(10))})
        self.assertEqual({e["id"]: e for e in r["events"]}["F1"]["reason"], "window outside the evaluated range")

    def test_dry_run_rows_are_ignored(self):
        self.labels.append(label("D", "fault", at(9), at(9, 1), "cpu", "low", dry_run=True))
        self.assertNotIn("D", {e["id"] for e in self.run_k(1)["events"]})


class TestDecision2(unittest.TestCase):
    @staticmethod
    def cell(k, p, m, recall, fa, delay=60.0, high=0.9):
        return {"k": k, "percentile": p, "margin": m, "result": {
            "recall": {"value": recall}, "median_delay_s": delay,
            "recall_by_intensity": {"high": {"value": high}},
            "false_alarms": {"per_server_day": {"value": fa}}}}

    def test_pick_highest_recall_within_the_false_alarm_limit(self):
        cells = [self.cell(1, 95, 1.0, 0.95, 3.0),   # best recall but too many false alarms
                 self.cell(2, 95, 1.0, 0.80, 0.9),
                 self.cell(1, 99, 1.0, 0.80, 0.5),   # same recall, fewer false alarms -> wins
                 self.cell(3, 99, 2.0, 0.60, 0.0)]
        self.assertEqual((S.pick_candidate(cells)["k"], S.pick_candidate(cells)["percentile"]), (1, 99))
        self.assertIsNone(S.pick_candidate([self.cell(1, 95, 1.0, 0.9, 1.5)]))

    def test_lock_criteria(self):
        self.assertTrue(S.check_criteria(self.cell(1, 95, 1.0, 0.9, 1.0, 180.0, 0.8)["result"])["all"])
        c = S.check_criteria(self.cell(1, 95, 1.0, 0.9, 1.01, 181.0, 0.79)["result"])
        self.assertEqual(c, {"high_recall": False, "false_alarms": False, "median_delay": False, "all": False})


if __name__ == "__main__":
    unittest.main()
