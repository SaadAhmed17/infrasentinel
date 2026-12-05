"""
Stage 1 reliability tests. No database or network needed: every test builds
synthetic metric data in memory.

Run from apps/ai-service with the venv active:
    python -m unittest discover -s tests -v
"""

import json
import os
import pickle
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import torch
from sklearn.preprocessing import MinMaxScaler

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import inference
import lstm_config as C
import preprocess as P
import train as T
from model import LSTMAutoencoder

START = pd.Timestamp("2026-12-01 00:00:00").to_pydatetime()  # naive UTC, like the database


def make_metrics(n: int, start: datetime = START, step: int = 10, seed: int = 0,
                 gaps: dict | None = None, drop_load: bool = False) -> pd.DataFrame:
    """Synthetic agent data: one row every `step` seconds. gaps={row_index: extra_seconds}."""
    rng = np.random.default_rng(seed)
    times, t = [], start
    for i in range(n):
        if gaps and i in gaps:
            t += timedelta(seconds=gaps[i])
        times.append(t)
        t += timedelta(seconds=step)
    df = pd.DataFrame({
        "cpuUsage": rng.uniform(0, 30, n),
        "memUsage": rng.uniform(40, 60, n),
        "diskUsage": np.full(n, 52.0),
        "networkIn": rng.exponential(100, n),
        "networkOut": rng.exponential(80, n),
        "diskReadRate": rng.exponential(1000, n),
        "diskWriteRate": rng.exponential(5000, n),
        "processCount": rng.integers(290, 310, n).astype(float),
        "loadAverage": rng.uniform(0, 1, n),
        "timestamp": times,
    })
    if drop_load:
        df["loadAverage"] = np.nan
    return df


class TempArtifactsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        inference._model_cache.clear()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestSegmentsAndSplit(unittest.TestCase):
    def test_gap_over_30s_starts_new_segment(self):
        df = make_metrics(100, gaps={40: 3600, 70: 25})  # 1h gap splits; 25s extra (35s total) also splits
        segs = P.split_into_segments(df)
        self.assertEqual([len(s) for s in segs], [40, 30, 30])

    def test_small_gap_does_not_split(self):
        df = make_metrics(100, gaps={50: 15})  # 25 s between readings: still contiguous
        self.assertEqual(len(P.split_into_segments(df)), 1)

    def test_no_window_crosses_a_gap(self):
        df = make_metrics(60, gaps={30: 3600})
        for seg in P.split_into_segments(df):
            gaps = pd.to_datetime(seg["timestamp"]).diff().dt.total_seconds().dropna()
            self.assertTrue((gaps <= C.MAX_GAP_SECONDS).all())

    def test_train_purge_val_do_not_overlap(self):
        seg = make_metrics(1000)
        train, val = P.split_segment(seg)
        self.assertEqual(len(val), 100)
        self.assertEqual(len(train), 1000 - 100 - C.PURGE_ROWS)
        self.assertLess(train["timestamp"].max(), val["timestamp"].min())
        gap_rows = val.index.min() - train.index.max() - 1
        self.assertEqual(gap_rows, C.PURGE_ROWS)

    def test_short_segment_goes_to_training_only(self):
        train, val = P.split_segment(make_metrics(90))
        self.assertEqual((len(train), len(val)), (90, 0))


class TestFeaturesAndPreparation(unittest.TestCase):
    def test_missing_load_average_keeps_rows_and_uses_8_features(self):
        df = make_metrics(6000, drop_load=True)
        prepared = P.prepare_server(df)
        self.assertNotIn("loadAverage", prepared["meta"]["features"])
        self.assertEqual(len(prepared["meta"]["features"]), 8)
        self.assertEqual(prepared["train_seq"].shape[2], 8)
        self.assertGreater(prepared["meta"]["train_windows"], 0)

    def test_old_behaviour_would_have_lost_every_row(self):
        df = make_metrics(100, drop_load=True)
        self.assertEqual(len(df.dropna(subset=C.FEATURE_COLUMNS)), 0)  # the bug we are fixing

    def test_missing_required_feature_is_rejected(self):
        df = make_metrics(6000)
        df["cpuUsage"] = np.nan
        with self.assertRaises(ValueError):
            P.prepare_server(df)

    def test_cold_start_is_reported_not_crashed(self):
        with self.assertRaises(P.InsufficientDataError):
            P.prepare_server(make_metrics(1))
        with self.assertRaises(P.InsufficientDataError):
            P.prepare_server(make_metrics(3863))  # below the 12-hour minimum

    def test_scaler_is_fitted_on_training_rows_only(self):
        df = make_metrics(6000)
        df.loc[5900:, "cpuUsage"] = 99.0  # extreme values only inside the validation tail
        prepared = P.prepare_server(df)
        cpu_idx = prepared["meta"]["features"].index("cpuUsage")
        self.assertLess(prepared["scaler"].data_max_[cpu_idx], 31.0)

    def test_validation_comes_from_every_long_segment(self):
        df = make_metrics(9000, gaps={3000: 7200, 6000: 7200})
        meta = P.prepare_server(df)["meta"]
        self.assertEqual(meta["segments_with_validation"], 3)


def ts_at(df: pd.DataFrame, i: int) -> pd.Timestamp:
    return pd.Timestamp(df["timestamp"].iat[i])


class TestExclusions(TempArtifactsTest):
    """Stage 2: stress-test periods from eval/exclusions.json never reach training."""

    def _write(self, ranges: list[dict]) -> str:
        path = os.path.join(self.tmp, "exclusions.json")
        with open(path, "w") as f:
            json.dump({"ranges": ranges}, f)
        return path

    def test_rows_inside_range_are_dropped_including_boundaries(self):
        df = make_metrics(100)
        kept, n = P.drop_excluded(df, [(ts_at(df, 40), ts_at(df, 49))])
        self.assertEqual(n, 10)
        self.assertEqual(len(kept), 90)
        self.assertFalse(kept["timestamp"].isin(df["timestamp"].iloc[40:50]).any())

    def test_short_removed_block_still_splits_the_segment(self):
        df = make_metrics(100)
        rng = [(ts_at(df, 50), ts_at(df, 50))]  # one reading: leaves only a 20 s gap
        kept, _ = P.drop_excluded(df, rng)
        self.assertEqual(len(P.split_into_segments(kept)), 1)  # time gap alone would not split
        self.assertEqual([len(s) for s in P.split_into_segments(kept, rng)], [50, 49])

    def test_no_segment_overlaps_or_spans_an_exclusion(self):
        df = make_metrics(3000, gaps={1500: 3600})
        ranges = [(ts_at(df, 300), ts_at(df, 420)), (ts_at(df, 1490), ts_at(df, 1510)),
                  (ts_at(df, 2995), ts_at(df, 2999) + pd.Timedelta(hours=1))]
        kept, _ = P.drop_excluded(df, ranges)
        for seg in P.split_into_segments(kept, ranges):
            first, last = pd.Timestamp(seg["timestamp"].min()), pd.Timestamp(seg["timestamp"].max())
            for s, e in ranges:
                # windows are contiguous slices of a segment, so this covers every window
                self.assertFalse(first <= e and last >= s, f"segment {first}-{last} touches {s}-{e}")

    def test_excluded_readings_never_reach_train_or_val_windows(self):
        df = make_metrics(8000)
        ranges = [(ts_at(df, 1000), ts_at(df, 1200)), (ts_at(df, 7950), ts_at(df, 7999))]
        for s, e in ranges:
            df.loc[(df["timestamp"] >= s) & (df["timestamp"] <= e), "cpuUsage"] = 99.0  # marker
        prepared = P.prepare_server(df, ranges)
        cpu = prepared["meta"]["features"].index("cpuUsage")
        self.assertLess(prepared["scaler"].data_max_[cpu], 31.0)
        limit = prepared["scaler"].transform([[31.0 if i == cpu else 0.0
                                               for i in range(len(prepared["meta"]["features"]))]])[0][cpu]
        for seq in (prepared["train_seq"], prepared["val_seq"]):
            self.assertLess(seq[:, :, cpu].max(), limit)
        self.assertEqual(prepared["meta"]["rows_excluded"], 201 + 50)

    def test_all_servers_and_future_retrain_ranges_apply(self):
        path = self._write([
            {"server_id": "a", "start": "2026-12-01T00:10:00", "end": "2026-12-01T00:20:00",
             "scope": "training_data"},
            {"server_id": "b", "start": "2026-12-01T01:00:00", "end": "2026-12-01T01:10:00",
             "scope": "training_data"},
            {"server_id": "all", "start": "2026-12-01T02:00:00", "end": "2026-12-01T02:30:00",
             "scope": "future_retrains"},
        ])
        ex = P.load_exclusions(path)
        a = P.ranges_for("a", ex)
        self.assertEqual(len(a), 2)
        self.assertIn((pd.Timestamp("2026-12-01T02:00:00"), pd.Timestamp("2026-12-01T02:30:00")), a)
        self.assertNotIn((pd.Timestamp("2026-12-01T01:00:00"), pd.Timestamp("2026-12-01T01:10:00")), a)
        self.assertEqual(len(P.ranges_for("unknown", ex)), 1)
        self.assertEqual(P.ranges_for("a", None), [])

    def test_invalid_range_is_rejected(self):
        bad = [
            {"server_id": "a", "start": "2026-12-01T01:00:00", "end": "2026-12-01T00:00:00",
             "scope": "training_data"},
            {"server_id": "a", "start": "2026-12-01T00:00:00", "end": "2026-12-01T01:00:00",
             "scope": "typo"},
            {"server_id": "a", "start": "2026-12-01T00:00:00+05:00", "end": "2026-12-01T01:00:00+05:00",
             "scope": "training_data"},
        ]
        for r in bad:
            with self.assertRaises(ValueError):
                P.load_exclusions(self._write([r]))

    def test_real_exclusions_file_loads(self):
        ex = P.load_exclusions()
        dec5 = (pd.Timestamp("2026-12-05T15:50:00"), pd.Timestamp("2026-12-05T19:20:00"))
        for sid in ("7a46cf07-104b-41c3-b7e0-9039a899c63f", "1015919d-0c86-43e5-944c-017522a1d4f8",
                    "b7a48c13-f663-49d9-b37b-4fb3e817eb1f"):
            ranges = P.ranges_for(sid, ex)
            self.assertIn(dec5, ranges)
            self.assertGreaterEqual(len(ranges), 3)  # script period + manual test(s) + Dec 5

    def test_run_all_applies_each_servers_own_ranges(self):
        data = {"a": make_metrics(6000), "b": make_metrics(6000)}
        ex = {"a": [(ts_at(data["a"], 100), ts_at(data["a"], 199))]}
        report = P.run_all(["a", "b"], data.__getitem__, self.tmp, exclusions=ex)
        self.assertEqual(report["a"]["rows_excluded"], 100)
        self.assertEqual(report["b"]["rows_excluded"], 0)
        with open(os.path.join(self.tmp, "a", "prepared", "meta.json")) as f:
            self.assertEqual(json.load(f)["rows_excluded"], 100)


class TestRunnerIsolation(TempArtifactsTest):
    def test_one_bad_server_does_not_stop_the_others(self):
        data = {"good": make_metrics(6000), "tiny": make_metrics(1), "broken": None}

        def loader(sid):
            if data[sid] is None:
                raise ConnectionError("simulated database failure")
            return data[sid]

        report = P.run_all(["broken", "tiny", "good"], loader, artifacts_dir=self.tmp)
        self.assertEqual(report["broken"]["status"], "failed")
        self.assertEqual(report["tiny"]["status"], "skipped_insufficient_data")
        self.assertEqual(report["good"]["status"], "prepared")
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, "preprocess_report.json")))


class TestTraining(TempArtifactsTest):
    def test_checkpoint_snapshot_is_independent_of_later_training(self):
        model = LSTMAutoencoder(9, C.WINDOW_SIZE, C.HIDDEN_SIZE)
        snap = T.snapshot_state(model)
        before = snap["output_layer.bias"].clone()
        with torch.no_grad():
            model.output_layer.bias.add_(1.0)
        self.assertTrue(torch.equal(before, snap["output_layer.bias"]))

    def test_threshold_formula_unchanged(self):
        # Same formula as the original train.py: P95 of validation error, no margin.
        errors = np.linspace(0, 1, 1001)
        self.assertAlmostEqual(T.compute_threshold(errors), np.percentile(errors, 95))

    def test_training_end_to_end_with_8_features(self):
        P.run_all(["win"], lambda _: make_metrics(5000, drop_load=True), artifacts_dir=self.tmp)
        cfg = T.train_one_server("win", artifacts_dir=self.tmp, epochs=2)
        self.assertEqual(cfg["num_features"], 8)
        self.assertNotIn("loadAverage", cfg["features"])
        for name in ("model.pt", "scaler.pkl", "config.json"):
            self.assertTrue(os.path.isfile(os.path.join(self.tmp, "win", name)))

    def test_config_records_rows_excluded(self):
        df = make_metrics(5000)
        ex = {"x": [(ts_at(df, 10), ts_at(df, 29))]}
        P.run_all(["x"], lambda _: df, artifacts_dir=self.tmp, exclusions=ex)
        cfg = T.train_one_server("x", artifacts_dir=self.tmp, epochs=1)
        self.assertEqual(cfg["data"]["rows_excluded"], 20)

    def test_same_seed_gives_same_threshold(self):
        P.run_all(["a"], lambda _: make_metrics(5000), artifacts_dir=self.tmp)
        t1 = T.train_one_server("a", artifacts_dir=self.tmp, epochs=2)["anomaly_threshold"]
        t2 = T.train_one_server("a", artifacts_dir=self.tmp, epochs=2)["anomaly_threshold"]
        self.assertEqual(t1, t2)


class TestInference(TempArtifactsTest):
    def _trained(self, sid="srv", n=5000, drop_load=False):
        P.run_all([sid], lambda _: make_metrics(n, drop_load=drop_load), artifacts_dir=self.tmp)
        T.train_one_server(sid, artifacts_dir=self.tmp, epochs=2)

    def _live(self, n=60, gaps=None, drop_load=False, end=None):
        end = end or pd.Timestamp("2026-12-05 12:00:00").to_pydatetime()
        return make_metrics(n, start=end - timedelta(seconds=10 * (n - 1)), seed=7, gaps=gaps, drop_load=drop_load)

    def _score(self, sid, df, now):
        calls = []

        def loader(s, limit):
            calls.append(limit)
            return df

        return inference.score_server(sid, loader=loader, now=now, artifacts_dir=self.tmp), calls

    def test_fresh_contiguous_data_is_scored_and_fetch_is_small(self):
        self._trained()
        live = self._live()
        result, calls = self._score("srv", live, live["timestamp"].iloc[-1] + timedelta(seconds=5))
        self.assertEqual(result["status"], "ok")
        self.assertIn("isAnomaly", result)
        self.assertEqual(calls, [C.INFERENCE_FETCH_ROWS])

    def test_stale_data_gives_no_verdict(self):
        self._trained()
        live = self._live()
        result, _ = self._score("srv", live, live["timestamp"].iloc[-1] + timedelta(days=2))
        self.assertEqual(result["status"], "stale")
        self.assertIn("error", result)  # NestJS treats this as "no score, no alert"
        self.assertNotIn("isAnomaly", result)

    def test_window_across_restart_is_not_scored(self):
        self._trained()
        live = self._live(n=60, gaps={50: 3600})  # only 10 readings since the restart
        result, _ = self._score("srv", live, live["timestamp"].iloc[-1] + timedelta(seconds=5))
        self.assertEqual(result["status"], "insufficient_data")

    def test_contiguous_tail_after_old_gap_is_scored(self):
        self._trained()
        live = self._live(n=60, gaps={20: 3600})  # 40 readings since restart: enough
        result, _ = self._score("srv", live, live["timestamp"].iloc[-1] + timedelta(seconds=5))
        self.assertEqual(result["status"], "ok")

    def test_no_model_keeps_error_field(self):
        result = inference.score_server("unknown", loader=lambda s, n: None, artifacts_dir=self.tmp)
        self.assertEqual(result["status"], "no_model")
        self.assertIn("error", result)

    def test_8_feature_server_scores(self):
        self._trained("win", drop_load=True)
        live = self._live(drop_load=True)
        result, _ = self._score("win", live, live["timestamp"].iloc[-1] + timedelta(seconds=5))
        self.assertEqual(result["status"], "ok")
        self.assertEqual(len(result["features"]), 8)

    def test_cache_reloads_after_retraining(self):
        self._trained()
        first = inference.load_server_artifacts("srv", self.tmp)
        cfg_path = os.path.join(self.tmp, "srv", "config.json")
        with open(cfg_path) as f:
            cfg = json.load(f)
        cfg["anomaly_threshold"] = 123.0
        with open(cfg_path, "w") as f:
            json.dump(cfg, f)
        os.utime(cfg_path, (os.path.getmtime(cfg_path) + 5,) * 2)
        second = inference.load_server_artifacts("srv", self.tmp)
        self.assertIsNot(first, second)
        self.assertEqual(second["config"]["anomaly_threshold"], 123.0)

    def test_golden_old_style_model_scores_exactly_as_before(self):
        """A model trained BEFORE this change (old config, DataFrame-fitted scaler) must give
        the identical score the old inference code gave."""
        sid = "legacy"
        sdir = os.path.join(self.tmp, sid)
        os.makedirs(sdir)
        torch.manual_seed(1)
        model = LSTMAutoencoder(9, 20, 32)
        torch.save(model.state_dict(), os.path.join(sdir, "model.pt"))
        hist = make_metrics(500, seed=3)
        for col in C.SKEWED_COLUMNS:
            hist[col] = np.log1p(hist[col])
        scaler = MinMaxScaler().fit(hist[C.FEATURE_COLUMNS])  # old code fitted on a DataFrame
        with open(os.path.join(sdir, "scaler.pkl"), "wb") as f:
            pickle.dump(scaler, f)
        with open(os.path.join(sdir, "config.json"), "w") as f:
            json.dump({"window_size": 20, "num_features": 9, "hidden_size": 32,
                       "anomaly_threshold": 0.02, "best_val_loss": 0.01}, f)

        live = self._live(n=20)
        result, _ = self._score(sid, live, live["timestamp"].iloc[-1] + timedelta(seconds=5))

        # The old inference.py computation, reproduced verbatim:
        old = live.copy()
        for col in C.SKEWED_COLUMNS:
            old[col] = np.log1p(old[col])
        seq = torch.tensor(scaler.transform(old[C.FEATURE_COLUMNS]), dtype=torch.float32).unsqueeze(0)
        model.eval()
        with torch.no_grad():
            old_error = torch.mean((model(seq) - seq) ** 2).item()

        self.assertEqual(result["status"], "ok")
        self.assertAlmostEqual(result["reconstructionError"], round(old_error, 6), places=6)


if __name__ == "__main__":
    unittest.main()
