"""
Stage 2 M4a tests: the per-feature z-score baseline, on synthetic data only (no
database, no real artifacts).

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
from sklearn.preprocessing import MinMaxScaler

AI_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, AI_DIR)
sys.path.insert(0, os.path.join(AI_DIR, "eval"))
sys.path.insert(0, os.path.join(AI_DIR, "tests"))

import baseline_zscore as Z
import scoring as S
from test_lstm_pipeline import make_metrics

import lstm_config as C
import preprocess as P

SID = "00000000-0000-0000-0000-00000000000a"


def windows_of(*parts):
    return np.concatenate([P.create_sequences(p) for p in parts])


class TestRowsFromWindows(unittest.TestCase):
    def test_rebuilds_every_row_and_counts_segments(self):
        rng = np.random.default_rng(0)
        parts = [rng.random((n, 3)).astype(np.float32) for n in (30, C.WINDOW_SIZE, 25)]
        rows, n_parts = Z.rows_from_windows(windows_of(*parts))
        np.testing.assert_array_equal(rows, np.concatenate(parts).astype(np.float64))
        self.assertEqual(n_parts, 3)
        self.assertEqual(len(rows) - sum(len(p) - C.WINDOW_SIZE + 1 for p in parts), 19 * 3)

    def test_a_missing_window_shows_up_as_an_extra_segment(self):
        part = np.random.default_rng(1).random((40, 2)).astype(np.float32)
        w = P.create_sequences(part)
        rows, n_parts = Z.rows_from_windows(np.delete(w, 10, axis=0))
        self.assertEqual(n_parts, 2)
        self.assertNotEqual(len(rows), len(part))

    def test_no_windows(self):
        rows, n_parts = Z.rows_from_windows(np.empty((0, C.WINDOW_SIZE, 4), np.float32))
        self.assertEqual((rows.shape, n_parts), ((0, 4), 0))


class TestFitAndScore(unittest.TestCase):
    """Two features, scaled by hand: cpuUsage 0..10 (scale_ 0.1), processCount 10..30 (scale_ 0.05)."""

    def setUp(self):
        self.scaler = MinMaxScaler().fit(np.array([[0.0, 10.0], [10.0, 30.0]]))
        train = np.array([[0.2, 0.5], [0.4, 0.5], [0.6, 0.5], [0.8, 0.5]])  # processCount constant
        self.stats = Z.fit(train, self.scaler, ["cpuUsage", "processCount"])

    def test_mean_and_std(self):
        np.testing.assert_allclose(self.stats["mean"], [0.5, 0.5])
        np.testing.assert_allclose(self.stats["std"], [np.sqrt(0.05), 0.0])
        np.testing.assert_allclose(self.stats["std_native"], [np.sqrt(0.05) / 0.1, 0.0])
        np.testing.assert_allclose(self.stats["std_used"]["floor"], [np.sqrt(0.05), Z.DIVIDE_FLOOR])
        # min_std: cpu 1.0 pp = 0.1 scaled, below its real std; processCount 5 processes = 0.25 scaled
        np.testing.assert_allclose(self.stats["std_used"]["min_std"], [np.sqrt(0.05), 0.25])

    def test_score_is_the_worst_feature(self):
        for variant in Z.VARIANTS:
            self.assertAlmostEqual(Z.reading_scores(self.stats, variant, np.array([[0.9, 0.5]]))[0],
                                   0.4 / np.sqrt(0.05))

    def test_constant_feature_floor_versus_min_std(self):
        row = np.array([[0.5, 0.51]])  # cpu at its mean, processCount 0.2 processes above
        self.assertAlmostEqual(Z.reading_scores(self.stats, "floor", row)[0], 0.01 / Z.DIVIDE_FLOOR, delta=1)
        self.assertAlmostEqual(Z.reading_scores(self.stats, "min_std", row)[0], 0.01 / 0.25)

    def test_window_score_uses_only_the_newest_reading(self):
        window = np.tile([0.5, 0.5], (C.WINDOW_SIZE, 1))
        window[-1] = [0.9, 0.5]
        other = window.copy()
        other[:-1] = [0.0, 0.9]
        for variant in Z.VARIANTS:
            self.assertEqual(Z.window_score(self.stats, variant, window), Z.window_score(self.stats, variant, other))
            self.assertAlmostEqual(Z.window_score(self.stats, variant, window), 0.4 / np.sqrt(0.05))

    def test_calibration_uses_the_newest_reading_of_each_validation_window(self):
        val = np.random.default_rng(2).random((50, C.WINDOW_SIZE, 2))
        scores = Z.validation_scores(self.stats, "floor", val)
        np.testing.assert_allclose(scores, [Z.window_score(self.stats, "floor", w) for w in val])
        self.assertEqual(S.threshold_for(scores, 95, 1.25), float(np.percentile(scores, 95) * 1.25))

    def test_unknown_feature_count_is_refused(self):
        with self.assertRaises(Z.ZScoreError):
            Z.fit(np.zeros((3, 3)), self.scaler, ["cpuUsage", "processCount"])


class TestSameAsLogUnits(unittest.TestCase):
    def test_scaled_z_equals_z_after_the_log_step(self):
        df = make_metrics(500, seed=3)
        df["diskUsage"] = np.random.default_rng(4).uniform(40, 60, len(df))
        logged = P.clean_and_transform(df)[C.FEATURE_COLUMNS].to_numpy()
        scaler = MinMaxScaler().fit(logged[:400])
        stats = Z.fit(scaler.transform(logged[:400]), scaler, list(C.FEATURE_COLUMNS))
        test = logged[400:]
        z_log = (np.abs(test - logged[:400].mean(axis=0)) / logged[:400].std(axis=0)).max(axis=1)
        for variant in Z.VARIANTS:  # every real std here is above MIN_STD, so both agree
            np.testing.assert_allclose(Z.reading_scores(stats, variant, scaler.transform(test)), z_log, rtol=1e-9)
        np.testing.assert_allclose(stats["std_native"], logged[:400].std(axis=0), rtol=1e-9)


class TestLoadZscore(unittest.TestCase):
    """A prepared folder made by preprocess.py itself, two segments."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.df = make_metrics(6000, gaps={3000: 7200}, seed=5)
        self.prepared = P.prepare_server(self.df)
        P.save_prepared(SID, self.prepared, self.tmp)
        self.sdir = os.path.join(self.tmp, SID)
        shutil.copyfile(os.path.join(self.sdir, "prepared", "scaler.pkl"), os.path.join(self.sdir, "scaler.pkl"))
        self.art = {"features": self.prepared["meta"]["features"], "scaler": self.prepared["scaler"]}

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _training_rows(self):
        """The training rows, recomputed the way prepare_server selects them."""
        features = self.art["features"]
        clean = P.clean_and_transform(self.df, features)
        parts = [P.split_segment(s)[0] for s in P.split_into_segments(clean) if len(s) >= C.WINDOW_SIZE]
        return self.art["scaler"].transform(pd.concat(parts)[features].to_numpy())

    def test_stats_come_from_exactly_the_training_rows(self):
        out = Z.load_zscore(self.art, self.sdir)
        rows = self._training_rows()
        self.assertEqual(out["train_rows"], len(rows))
        self.assertEqual(out["train_rows"], self.prepared["meta"]["train_rows"])
        np.testing.assert_allclose(out["stats"]["mean"], rows.mean(axis=0), atol=1e-6)
        np.testing.assert_allclose(out["stats"]["std"], rows.std(axis=0), atol=1e-6)
        self.assertEqual(out["val_windows"], self.prepared["meta"]["val_windows"])
        for variant in Z.VARIANTS:
            np.testing.assert_allclose(out["val_scores"][variant], Z.validation_scores(
                out["stats"], variant, self.prepared["val_seq"]))

    def test_disk_constant_in_training_alarms_only_without_a_minimum_std(self):
        out = Z.load_zscore(self.art, self.sdir)
        row = self.df.iloc[[100]].copy()
        row["diskUsage"] = 53.0  # one point above the constant 52 % of training
        values = self.art["scaler"].transform(P.clean_and_transform(row)[self.art["features"]].to_numpy())
        self.assertGreater(Z.reading_scores(out["stats"], "floor", values)[0], 1e9)
        self.assertLess(Z.reading_scores(out["stats"], "min_std", values)[0], 10)

    def _rewrite_meta(self, **changes):
        path = os.path.join(self.sdir, "prepared", "meta.json")
        with open(path) as f:
            meta = json.load(f)
        meta.update(changes)
        with open(path, "w") as f:
            json.dump(meta, f)

    def test_refuses_a_row_count_that_does_not_match_meta(self):
        self._rewrite_meta(train_rows=self.prepared["meta"]["train_rows"] + 1)
        with self.assertRaisesRegex(Z.ZScoreError, "train_rows"):
            Z.load_zscore(self.art, self.sdir)

    def test_refuses_a_segment_count_that_does_not_match_meta(self):
        self._rewrite_meta(segments_used=self.prepared["meta"]["segments_used"] + 1)
        with self.assertRaisesRegex(Z.ZScoreError, "train_segments"):
            Z.load_zscore(self.art, self.sdir)

    def test_refuses_other_features(self):
        self._rewrite_meta(features=list(reversed(self.art["features"])))
        with self.assertRaisesRegex(Z.ZScoreError, "features"):
            Z.load_zscore(self.art, self.sdir)

    def test_refuses_a_live_scaler_that_differs_from_the_prepared_one(self):
        other = MinMaxScaler().fit(np.random.default_rng(6).random((10, len(self.art["features"]))))
        with self.assertRaisesRegex(Z.ZScoreError, "scaler"):
            Z.load_zscore({**self.art, "scaler": other}, self.sdir)

    def test_refuses_training_rows_the_scaler_was_not_fitted_on(self):
        path = os.path.join(self.sdir, "prepared", "train_sequences.npy")
        np.save(path, np.load(path) * 0.5)
        with self.assertRaisesRegex(Z.ZScoreError, "span"):
            Z.load_zscore(self.art, self.sdir)

    def test_reads_but_never_changes_the_model_folder(self):
        def snapshot():
            out = {}
            for root, _, files in os.walk(self.sdir):
                for name in files:
                    with open(os.path.join(root, name), "rb") as f:
                        out[os.path.relpath(os.path.join(root, name), self.sdir)] = f.read()
            return out
        before = snapshot()
        Z.load_zscore(self.art, self.sdir)
        self.assertEqual(snapshot(), before)


class TestMinStdTable(unittest.TestCase):
    def test_every_feature_has_a_minimum_std(self):
        self.assertEqual(set(Z.MIN_STD), set(C.FEATURE_COLUMNS))
        self.assertTrue(all(v > 0 for v in Z.MIN_STD.values()))


if __name__ == "__main__":
    unittest.main()
