"""
Stage 2 M3 evaluation tests. No database: synthetic metrics and a small untrained
model written to a temporary artifacts folder.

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
from datetime import timedelta

import numpy as np
import pandas as pd
import torch
from sklearn.preprocessing import MinMaxScaler

AI_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, AI_DIR)
sys.path.insert(0, os.path.join(AI_DIR, "eval"))
sys.path.insert(0, os.path.join(AI_DIR, "tests"))

import evaluate as E
from test_lstm_pipeline import make_metrics

import inference
import lstm_config as C
from model import LSTMAutoencoder


def write_model(artifacts_dir: str, sid: str, features: list[str], old_style: bool = False, seed: int = 1):
    """A small untrained model + scaler + config, laid out like a trained server."""
    sdir = os.path.join(artifacts_dir, sid)
    os.makedirs(sdir)
    torch.manual_seed(seed)
    model = LSTMAutoencoder(len(features), C.WINDOW_SIZE, C.HIDDEN_SIZE)
    torch.save(model.state_dict(), os.path.join(sdir, "model.pt"))
    hist = make_metrics(500, seed=3)
    for col in C.SKEWED_COLUMNS:
        hist[col] = np.log1p(hist[col])
    scaler = MinMaxScaler().fit(hist[features] if old_style else hist[features].to_numpy())
    with open(os.path.join(sdir, "scaler.pkl"), "wb") as f:
        pickle.dump(scaler, f)
    cfg = {"window_size": C.WINDOW_SIZE, "num_features": len(features), "hidden_size": C.HIDDEN_SIZE,
           "anomaly_threshold": 0.02}
    if not old_style:
        cfg.update(features=features, skewed_features=[c for c in C.SKEWED_COLUMNS if c in features])
    with open(os.path.join(sdir, "config.json"), "w") as f:
        json.dump(cfg, f)


def series_with_holes(n: int = 400, seed: int = 11) -> pd.DataFrame:
    """Readings every 10 s with gaps over and under 30 s and rows missing a feature."""
    df = make_metrics(n, seed=seed, gaps={40: 25, 90: 45, 150: 600, 151: 5, 260: 31, 330: 20})
    rng = np.random.default_rng(seed)
    for i in rng.choice(np.arange(n), size=25, replace=False):
        df.loc[i, rng.choice(C.FEATURE_COLUMNS)] = np.nan
    df.loc[200:215, "networkIn"] = np.nan  # a run of bad rows: windows must reach back past them
    df["serverId"] = "srv"
    return df


class EvalTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        inference._model_cache.clear()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestReplayMatchesLive(EvalTest):
    def _live_at(self, df, i, features):
        """What live scoring would fetch and pick if it ran just as row i arrived."""
        fetched = df.iloc[max(0, i - C.INFERENCE_FETCH_ROWS + 1):i + 1].reset_index(drop=True)
        return fetched, inference.latest_contiguous_window(fetched, features, C.WINDOW_SIZE)

    def _replay_and_live_rows(self, df, **kw):
        valid = df[C.FEATURE_COLUMNS].notna().all(axis=1).to_numpy()
        pos = np.flatnonzero(valid)
        replay = {int(pos[j]) for j in E.scorable_ends(df["timestamp"], valid, **kw)}
        live = set()
        for i in pos:
            _, win = self._live_at(df, i, C.FEATURE_COLUMNS)
            if win is not None and win["timestamp"].iloc[-1] == df["timestamp"].iloc[i]:
                live.add(int(i))
        return replay, live, valid

    def test_scorable_rows_match_the_live_window_rule_row_by_row(self):
        replay, live, valid = self._replay_and_live_rows(series_with_holes())
        self.assertEqual(replay, live)
        self.assertGreater(len(live), 150)          # most rows are scorable...
        self.assertLess(len(live), int(valid.sum()))  # ...but the gaps and bad rows cost some

    def test_live_fetch_limit_is_respected(self):
        """Readings every 2 s where 3 of 4 rows miss a feature: the valid rows are 8 s apart
        (no gap), but the newest 60 rows hold only 15 of them, so live never scores."""
        df = make_metrics(200, step=2, seed=4)
        df.loc[df.index % 4 != 0, "cpuUsage"] = np.nan
        replay, live, _ = self._replay_and_live_rows(df)
        self.assertEqual(replay, live)
        self.assertEqual(live, set())
        wider, _, _ = self._replay_and_live_rows(df, fetch_rows=200)
        self.assertTrue(wider)  # without the limit these rows would be scored

    def _check_exact(self, old_style: bool, features: list[str]):
        write_model(self.tmp, "srv", features, old_style=old_style)
        art = inference.load_server_artifacts("srv", self.tmp)
        df = series_with_holes()
        if "loadAverage" not in features:
            df["loadAverage"] = np.nan  # a Windows-style server never sends it
        out = E.replay_server(art, df)
        self.assertGreater(len(out), 150)
        scored = dict(zip(out["timestamp"], out["error"]))
        for i in range(len(df)):
            fetched, win = self._live_at(df, i, features)
            result = inference.score_server("srv", loader=lambda s, n, f=fetched: f,
                                            now=df["timestamp"].iloc[i], artifacts_dir=self.tmp)
            ts = df["timestamp"].iloc[i]
            if ts in scored:
                # bit-for-bit the error live scoring computes for the same window
                self.assertEqual(scored[ts], inference.window_error(art, inference.model_input(art, win)))
                self.assertEqual(result["status"], "ok")
                self.assertEqual(result["reconstructionError"], round(scored[ts], 6))
            elif df.loc[i, features].notna().all():
                self.assertEqual(result["status"], "insufficient_data")

    def test_replay_scores_equal_live_scores_new_style_model(self):
        self._check_exact(old_style=False, features=list(C.FEATURE_COLUMNS))

    def test_replay_scores_equal_live_scores_old_style_model(self):
        self._check_exact(old_style=True, features=list(C.FEATURE_COLUMNS))

    def test_replay_scores_equal_live_scores_8_feature_model(self):
        self._check_exact(old_style=False, features=[c for c in C.FEATURE_COLUMNS if c != "loadAverage"])

    def test_model_input_is_row_by_row(self):
        write_model(self.tmp, "srv", list(C.FEATURE_COLUMNS))
        art = inference.load_server_artifacts("srv", self.tmp)
        df = make_metrics(200, seed=5)
        whole = inference.model_input(art, df)
        np.testing.assert_array_equal(whole[57:77], inference.model_input(art, df.iloc[57:77]))

    def test_score_after_uses_earlier_rows_only_as_context(self):
        write_model(self.tmp, "srv", list(C.FEATURE_COLUMNS))
        art = inference.load_server_artifacts("srv", self.tmp)
        df = make_metrics(100, seed=2)
        full = E.replay_server(art, df)
        cut = df["timestamp"].iloc[50]
        part = E.replay_server(art, df, score_after=cut)
        self.assertEqual(part["timestamp"].min(), df["timestamp"].iloc[51])  # first window reaches back
        pd.testing.assert_frame_equal(part.reset_index(drop=True),
                                      full[full["timestamp"] > cut].reset_index(drop=True))

    def _check_live_checks(self, df, start, end, min_ok):
        write_model(self.tmp, "srv", list(C.FEATURE_COLUMNS))
        art = inference.load_server_artifacts("srv", self.tmp)
        checks = E.live_checks(art, df, E.replay_server(art, df), start, end)
        got = dict(zip(checks["timestamp"], checks["error"]))
        ticks = pd.date_range(start, end, freq="30s")
        statuses = []
        for tick in ticks:
            seen = df[df["timestamp"] <= tick].tail(C.INFERENCE_FETCH_ROWS).reset_index(drop=True)
            result = inference.score_server("srv", loader=lambda s, n, f=seen: f, now=tick.to_pydatetime(),
                                            artifacts_dir=self.tmp)
            statuses.append(result["status"])
            if result["status"] == "ok":
                self.assertIn(tick, got, f"live scored the {tick} check, live_checks did not")
                self.assertEqual(result["reconstructionError"], round(got[tick], 6))
            else:
                self.assertNotIn(tick, got, f"live gave {result['status']} at {tick}")
        self.assertEqual(len(got), statuses.count("ok"))
        self.assertGreaterEqual(statuses.count("ok"), min_ok)
        self.assertTrue((checks["valid_until"] - checks["timestamp"] == pd.Timedelta(seconds=30)).all())
        return statuses

    def test_live_checks_match_score_server_check_by_check(self):
        df = series_with_holes()
        last = df["timestamp"].iloc[-1]
        statuses = self._check_live_checks(df, df["timestamp"].iloc[0], last + timedelta(minutes=3), 50)
        # the series covers every case: scored, too few readings yet, and stale at the end
        self.assertEqual(set(statuses), {"ok", "insufficient_data", "stale"})

    def test_live_checks_respect_the_fetch_limit(self):
        df = make_metrics(200, step=2, seed=4)
        df.loc[df.index % 4 != 0, "cpuUsage"] = np.nan  # see test_live_fetch_limit_is_respected
        self._check_live_checks(df, df["timestamp"].iloc[0], df["timestamp"].iloc[-1], 0)

    def test_live_check_after_bad_rows_respects_the_fetch_limit(self):
        """40 good readings 10 s apart, then 45 rows 1 s apart that miss a feature. At the
        7:00 check the newest 60 rows still hold the last good window; at 7:30 they no
        longer do (only 15 good rows left), so live has no score although the data is fresh."""
        good = make_metrics(40, seed=6)
        bad = make_metrics(45, start=good["timestamp"].iloc[-1] + timedelta(seconds=1), step=1, seed=7)
        bad["memUsage"] = np.nan
        df = pd.concat([good, bad], ignore_index=True)
        statuses = self._check_live_checks(df, df["timestamp"].iloc[0], pd.Timestamp(df["timestamp"].iloc[0])
                                           + timedelta(minutes=7, seconds=30), 1)
        self.assertEqual(statuses[-2:], ["ok", "insufficient_data"])

    def test_reading_scores_hold_until_the_next_reading(self):
        write_model(self.tmp, "srv", list(C.FEATURE_COLUMNS))
        art = inference.load_server_artifacts("srv", self.tmp)
        df = series_with_holes()
        rs = E.reading_scores(df, E.replay_server(art, df))
        times = df["timestamp"].sort_values().reset_index(drop=True)
        for t, until in zip(rs["timestamp"], rs["valid_until"]):
            i = int(times.searchsorted(t, side="right"))
            nxt = times.iloc[i] if i < len(times) else None
            cap = t + pd.Timedelta(seconds=30)
            self.assertEqual(until, min(nxt, cap) if nxt is not None else cap)
        self.assertTrue((rs["valid_until"] - rs["timestamp"] == pd.Timedelta(seconds=30)).any())  # before a gap
        self.assertTrue((rs["valid_until"] - rs["timestamp"] == pd.Timedelta(seconds=10)).any())

    def test_too_little_data_gives_no_scores(self):
        write_model(self.tmp, "srv", list(C.FEATURE_COLUMNS))
        art = inference.load_server_artifacts("srv", self.tmp)
        out = E.replay_server(art, make_metrics(C.WINDOW_SIZE - 1))
        self.assertEqual(len(out), 0)
        self.assertEqual(list(out.columns), ["timestamp", "error", "first_row", "end_row"])
        out = E.replay_server(art, make_metrics(C.WINDOW_SIZE - 1), scorers={"z": len})
        self.assertEqual(list(out.columns), ["timestamp", "error", "z", "first_row", "end_row"])

    def test_baseline_scores_use_the_same_windows_and_checks(self):
        """A baseline scorer sees exactly the scaled window the LSTM scores, and live_checks
        and reading_scores carry its score on exactly the same checks and readings."""
        write_model(self.tmp, "srv", list(C.FEATURE_COLUMNS))
        art = inference.load_server_artifacts("srv", self.tmp)
        df = series_with_holes()
        plain = E.replay_server(art, df)
        scorers = {"newest_cpu": lambda w: float(w[-1, 0]), "error_again": lambda w: inference.window_error(art, w)}
        both = E.replay_server(art, df, scorers=scorers)
        pd.testing.assert_frame_equal(both[list(plain.columns)], plain)
        np.testing.assert_array_equal(both["error_again"], both["error"])
        values = inference.model_input(art, df.dropna(subset=C.FEATURE_COLUMNS).reset_index(drop=True))
        sorted_df = df.sort_values("timestamp", kind="stable").reset_index(drop=True)
        valid = np.flatnonzero(sorted_df[C.FEATURE_COLUMNS].notna().all(axis=1).to_numpy())
        for end_row, got in zip(both["end_row"], both["newest_cpu"]):
            self.assertEqual(got, values[int(np.searchsorted(valid, end_row)), 0])

        start, end = df["timestamp"].iloc[0], df["timestamp"].iloc[-1] + timedelta(minutes=3)
        plain_checks = E.live_checks(art, df, plain, start, end)
        checks = E.live_checks(art, df, both, start, end)
        self.assertEqual(list(checks.columns), ["timestamp", "error", "newest_cpu", "error_again", "valid_until"])
        pd.testing.assert_frame_equal(checks[list(plain_checks.columns)], plain_checks)
        np.testing.assert_array_equal(checks["error_again"], checks["error"])
        readings = E.reading_scores(df, both)
        pd.testing.assert_frame_equal(readings[["timestamp", "error", "valid_until"]], E.reading_scores(df, plain))
        np.testing.assert_array_equal(readings["newest_cpu"], both["newest_cpu"])


class TestSnapshot(EvalTest):
    def _frame(self):
        a = series_with_holes(seed=1)
        b = make_metrics(120, seed=2, drop_load=True)
        b["serverId"] = "other"
        df = pd.concat([b, a], ignore_index=True)
        df.loc[3, "cpuUsage"] = 0.1 + 0.2  # a float that only survives an exact round trip
        df["timestamp"] = df["timestamp"] + pd.to_timedelta(np.arange(len(df)) % 1000, unit="ms")
        return df

    def test_round_trip_is_exact(self):
        df = self._frame()
        path = os.path.join(self.tmp, "snap", "dev.csv")
        start, end = df["timestamp"].min() - timedelta(seconds=1), df["timestamp"].max()
        meta = E.save_snapshot(df, path, start, end)
        back, meta2 = E.load_snapshot(path)
        self.assertEqual(meta, meta2)
        self.assertEqual(meta["rows"], len(df))
        self.assertEqual(meta["servers"]["other"]["rows"], 120)
        expected = E._normalise(df)
        pd.testing.assert_frame_equal(back, expected, check_exact=True)
        self.assertEqual(back.loc[back["serverId"] == "other", "cpuUsage"].iloc[3], 0.1 + 0.2)

    def test_replay_from_snapshot_equals_replay_from_memory(self):
        write_model(self.tmp, "srv", list(C.FEATURE_COLUMNS))
        art = inference.load_server_artifacts("srv", self.tmp)
        df = self._frame()
        path = os.path.join(self.tmp, "dev.csv")
        E.save_snapshot(df, path, df["timestamp"].min(), df["timestamp"].max())
        back, _ = E.load_snapshot(path)
        mem = E.replay_server(art, df[df["serverId"] == "srv"])
        snap = E.replay_server(art, back[back["serverId"] == "srv"])
        pd.testing.assert_frame_equal(mem, snap, check_exact=True)

    def test_changed_file_is_refused(self):
        df = self._frame()
        path = os.path.join(self.tmp, "dev.csv")
        E.save_snapshot(df, path, df["timestamp"].min(), df["timestamp"].max())
        with open(path, "a", encoding="utf-8") as f:
            f.write("srv,2026-12-01T00:00:00.000000,1,1,1,1,1,1,1,1,1\n")
        with self.assertRaises(E.SnapshotError):
            E.load_snapshot(path)

    def test_never_overwrites(self):
        df = self._frame()
        path = os.path.join(self.tmp, "dev.csv")
        E.save_snapshot(df, path, df["timestamp"].min(), df["timestamp"].max())
        with self.assertRaises(E.SnapshotError):
            E.save_snapshot(df, path, df["timestamp"].min(), df["timestamp"].max())


if __name__ == "__main__":
    unittest.main()
