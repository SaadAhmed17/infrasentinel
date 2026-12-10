"""
Stage 2 M3c tests: the full evaluation run on synthetic data (no database, no real
artifacts). Two servers with small untrained models whose stored thresholds are made
the way train.py makes them, a snapshot with two obvious faults, and labels that pass
inject_faults validate.

Run from apps/ai-service with the venv active:
    python -m unittest discover -s tests -v
"""

import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import timedelta

import numpy as np
import pandas as pd
import torch

AI_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, AI_DIR)
sys.path.insert(0, os.path.join(AI_DIR, "eval"))
sys.path.insert(0, os.path.join(AI_DIR, "tests"))

import evaluate as E
import inject_faults as F
from test_evaluate import write_model
from test_lstm_pipeline import make_metrics

import inference
import lstm_config as C

T0 = pd.Timestamp("2026-12-01 00:00:00")
SERVERS = {name: F.DEFAULT_SERVERS[name] for name in ("InfraServer01", "InfraServer02")}


def at(h=0, m=0) -> pd.Timestamp:
    return T0 + pd.Timedelta(hours=h, minutes=m)


def make_frozen_model(artifacts_dir: str, sid: str, seed: int):
    """Model + scaler, then prepared/val_sequences.npy and a config whose threshold is the
    P95 of their errors, computed as train.py does."""
    write_model(artifacts_dir, sid, list(C.FEATURE_COLUMNS), seed=seed)
    inference._model_cache.clear()
    art = inference.load_server_artifacts(sid, artifacts_dir)
    values = inference.model_input(art, make_metrics(400, seed=seed + 10))
    val = np.stack([values[i:i + C.WINDOW_SIZE] for i in range(len(values) - C.WINDOW_SIZE + 1)]).astype(np.float32)
    sdir = os.path.join(artifacts_dir, sid)
    os.makedirs(os.path.join(sdir, "prepared"))
    np.save(os.path.join(sdir, "prepared", "val_sequences.npy"), val)
    tensor = torch.tensor(val)
    with torch.no_grad():
        errors = ((art["model"](tensor) - tensor) ** 2).numpy().mean(axis=(1, 2))
    cfg_path = os.path.join(sdir, "config.json")
    with open(cfg_path) as f:
        cfg = json.load(f)
    cfg["anomaly_threshold"] = float(np.percentile(errors, 95) * 1.0)
    cfg["data"] = {"data_end": T0.isoformat(sep=" "), "val_windows": len(val)}
    with open(cfg_path, "w") as f:
        json.dump(cfg, f)
    inference._model_cache.clear()


def server_rows(sid: str, seed: int, fault_at: pd.Timestamp) -> pd.DataFrame:
    """T0 - 20 min to T0 + 8 h, a reading every 10 s, with one obvious 5 min fault."""
    n = int((8 * 3600 + 20 * 60) / 10) + 1
    df = make_metrics(n, start=(T0 - timedelta(minutes=20)).to_pydatetime(), seed=seed)
    hit = (df["timestamp"] >= fault_at) & (df["timestamp"] <= fault_at + timedelta(minutes=5))
    df.loc[hit, ["cpuUsage", "memUsage"]] = [100.0, 99.0]
    df.loc[hit, "networkOut"] = 1e9
    df["serverId"] = sid
    return df


def label(name, id_, kind, start, end, fault_type=None, intensity=None) -> dict:
    return {"schema": 1, "id": id_, "split": "dev", "server_id": SERVERS[name], "server_name": name, "kind": kind,
            "fault_type": fault_type, "intensity": intensity, "status": "completed", "dry_run": False,
            "start_vm_utc": start.isoformat(), "start_offset_s": 0.0, "start_offset_err_s": 0.001,
            "start_api_utc": start.isoformat(), "end_vm_utc": end.isoformat(), "end_offset_s": 0.0,
            "end_offset_err_s": 0.001, "end_api_utc": end.isoformat()}


def labels() -> list[dict]:
    rows = []
    for name, off in (("InfraServer01", 0), ("InfraServer02", 30)):
        rows += [label(name, f"{name}-cpu", "fault", at(1, off), at(1, off + 5), "cpu", "high"),
                 label(name, f"{name}-mem", "fault", at(2, off), at(2, off + 5), "memory", "low"),
                 label(name, f"{name}-benign", "benign_busy", at(3, off), at(3, off + 4), "benign_copy"),
                 label(name, f"{name}-normal", "normal", at(4, 30), at(8))]
    return rows


class RunTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = tempfile.mkdtemp()
        cls.artifacts = os.path.join(cls.base, "artifacts")
        for i, sid in enumerate(SERVERS.values()):
            make_frozen_model(cls.artifacts, sid, seed=i + 1)
        df = pd.concat([server_rows(SERVERS["InfraServer01"], 1, at(1)),
                        server_rows(SERVERS["InfraServer02"], 2, at(1, 30))], ignore_index=True)
        cls.snapshot = os.path.join(cls.base, "snapshots", "dev-20261201T080000.csv")
        E.save_snapshot(df, cls.snapshot, T0 - timedelta(minutes=21), at(8))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.base, ignore_errors=True)

    def setUp(self):
        self.tmp = tempfile.mkdtemp(dir=self.base)
        self.labels_dir = os.path.join(self.tmp, "labels")
        self.results = os.path.join(self.tmp, "results")
        self.write_labels("dev", labels())
        inference._model_cache.clear()

    def write_labels(self, split, rows):
        os.makedirs(self.labels_dir, exist_ok=True)
        with open(os.path.join(self.labels_dir, f"{split}.jsonl"), "w", encoding="utf-8") as f:
            f.writelines(json.dumps(r) + "\n" for r in rows)

    def run_eval(self, split="dev", **kw):
        return E.run_evaluation(split, self.snapshot, artifacts_dir=self.artifacts, labels_dir=self.labels_dir,
                                results_dir=self.results, **kw)


class TestValidationErrors(RunTest):
    def test_reproduces_the_stored_threshold_exactly(self):
        models = E.load_models(self.artifacts, SERVERS.values())
        for m in models.values():
            self.assertEqual(float(np.percentile(m["val_errors"], 95)), m["art"]["config"]["anomaly_threshold"])

    def _edit_config(self, change):
        sid = SERVERS["InfraServer01"]
        path = os.path.join(self.artifacts, sid, "config.json")
        with open(path) as f:
            original = f.read()
        cfg = json.loads(original)
        change(cfg)
        with open(path, "w") as f:
            json.dump(cfg, f)
        inference._model_cache.clear()

        def restore():
            with open(path, "w") as f:
                f.write(original)
            inference._model_cache.clear()
        self.addCleanup(restore)
        return sid

    def test_refuses_a_threshold_that_does_not_reproduce(self):
        self._edit_config(lambda c: c.update(anomaly_threshold=c["anomaly_threshold"] * (1 + 1e-12)))
        with self.assertRaisesRegex(E.EvaluationError, "recomputed threshold"):
            E.load_models(self.artifacts, SERVERS.values())

    def test_refuses_the_wrong_validation_set(self):
        self._edit_config(lambda c: c["data"].update(val_windows=c["data"]["val_windows"] + 1))
        with self.assertRaisesRegex(E.EvaluationError, "validation windows"):
            E.load_models(self.artifacts, SERVERS.values())


class TestRun(RunTest):
    def test_report_content(self):
        out, status = self.run_eval()
        self.assertEqual(status, "written")
        with open(os.path.join(out, "report.json"), encoding="utf-8") as f:
            r = json.load(f)
        self.assertEqual(len(r["main"]["cells"]), 24)
        self.assertEqual(len(r["secondary"]["cells"]), 24)
        self.assertEqual({c["key"] for c in r["main"]["cells"]} >= {"P95 x1 k=1", "P99 x2 k=3"}, True)
        self.assertTrue(all(m["threshold_reproduced"] for m in r["models"].values()))
        self.assertEqual(r["inputs"]["snapshot"]["sha256"], E.sha256_file(self.snapshot))
        self.assertEqual(set(r["inputs"]["code"]), set(E.CODE_FILES))
        # the obvious cpu faults are caught by the setting live today
        live = r["main"]["details"]["P95 x1 k=1"]
        ev = {e["id"]: e for e in live["events"]}
        for name in SERVERS:
            self.assertTrue(ev[f"{name}-cpu"]["detected"])
            self.assertEqual(ev[f"{name}-mem"]["status"], "complete")
        self.assertEqual(r["main"]["live_setting"], "P95 x1 k=1")
        self.assertTrue(r["main"]["candidate"] is None or r["main"]["candidate"] in {c["key"] for c in r["main"]["cells"]})
        self.assertEqual(len(r["coverage"]), 6)  # 3 events per server; normal periods are not events
        self.assertTrue(any("5 minutes" in a and "D26" in a for a in r["assumptions"]))
        self.assertTrue(any(x.startswith("Heartbeat gap") for x in r["limitations"]))
        # normal time is scorable time only, never more than the labelled 3.5 h + benign per server
        for c in r["main"]["cells"]:
            self.assertLessEqual(c["normal_hours"], 2 * (3.5 + (4 * 60 + 200) / 3600) + 1e-9)
        with open(os.path.join(out, "report.md"), encoding="utf-8") as f:
            md = f.read()
        for heading in ("## Main result: live rule-engine checks every 30 s", "## Secondary result",
                        "## Coverage (M3 rule 7)", "## Assumptions", "## Known limitations", "Heartbeat gap"):
            self.assertIn(heading, md)

    def test_rerun_gives_the_same_report(self):
        out, _ = self.run_eval()
        with open(os.path.join(out, "report.json"), "rb") as f:
            first = f.read()
        out2, status = self.run_eval()
        self.assertEqual((out2, status), (out, "reproduced"))
        with open(os.path.join(out, "report.json"), "rb") as f:
            self.assertEqual(f.read(), first)
        with open(os.path.join(self.results, "runs.jsonl"), encoding="utf-8") as f:
            runs = [json.loads(line) for line in f]
        self.assertEqual([x["status"] for x in runs], ["written", "reproduced"])
        self.assertEqual(runs[0]["report_sha256"], runs[1]["report_sha256"])

    def test_changed_inputs_are_refused_and_the_old_report_is_kept(self):
        out, _ = self.run_eval()
        with open(os.path.join(out, "report.json"), "rb") as f:
            first = f.read()
        rows = labels()
        rows[1]["intensity"] = "high"
        self.write_labels("dev", rows)
        with self.assertRaisesRegex(E.EvaluationError, "different content"):
            self.run_eval()
        with open(os.path.join(out, "report.json"), "rb") as f:
            self.assertEqual(f.read(), first)

    def test_labels_that_do_not_validate_are_refused(self):
        rows = labels()
        rows[0]["start_api_utc"] = (T0 - timedelta(hours=1)).isoformat()  # before T0
        rows[0]["start_vm_utc"] = rows[0]["start_api_utc"]
        self.write_labels("dev", rows)
        with self.assertRaisesRegex(E.EvaluationError, "do not validate"):
            self.run_eval()


class TestFinalLock(RunTest):
    def setUp(self):
        super().setUp()
        self.write_labels("test", [dict(r, split="test") for r in labels()])

    def test_test_split_needs_final_and_a_setting(self):
        with self.assertRaisesRegex(E.EvaluationError, "needs --final"):
            self.run_eval("test")
        with self.assertRaisesRegex(E.EvaluationError, "needs --setting"):
            self.run_eval("test", final=True)
        with self.assertRaisesRegex(E.EvaluationError, "only for the test split"):
            self.run_eval("dev", final=True, setting=(95, 1.0, 2))
        self.assertFalse(os.path.exists(self.results))  # nothing written by a refused run

    def test_final_runs_once_with_the_locked_setting_only(self):
        out, status = self.run_eval("test", final=True, setting=(95, 1.0, 2))
        self.assertEqual(status, "written")
        self.assertTrue(out.endswith("-final"))
        with open(os.path.join(out, "report.json"), encoding="utf-8") as f:
            r = json.load(f)
        self.assertEqual(([c["key"] for c in r["main"]["cells"]], r["grid"]), (["P95 x1 k=2"], {"locked": [95, 1.0, 2]}))
        self.assertTrue(r["final"])
        self.assertTrue(os.path.isfile(os.path.join(self.results, "test.final.lock")))
        with self.assertRaisesRegex(E.EvaluationError, "already been run"):
            self.run_eval("test", final=True, setting=(95, 1.0, 2))

    def test_cli_refuses_the_test_split_without_final(self):
        self.assertEqual(E.main(["run", "--split", "test", "--snapshot", self.snapshot]), 2)


class TestMakeSnapshot(RunTest):
    def test_snapshot_reads_from_twenty_minutes_before_t0_and_names_the_file(self):
        calls = []

        def fetch(sids, start, end):
            calls.append((sorted(sids), start, end))
            return server_rows(SERVERS["InfraServer01"], 1, at(1))

        out_dir = os.path.join(self.tmp, "snaps")
        path, meta = E.make_snapshot("dev", at(8).to_pydatetime(), self.artifacts, out_dir, fetch=fetch)
        self.assertEqual(os.path.basename(path), "dev-20261201T080000.csv")
        self.assertEqual(calls, [(sorted(SERVERS.values()), (T0 - timedelta(minutes=20)).to_pydatetime(),
                                  at(8).to_pydatetime())])
        self.assertEqual(meta["csv_sha256"], E.sha256_file(path))
        with self.assertRaises(E.SnapshotError):
            E.make_snapshot("dev", at(8).to_pydatetime(), self.artifacts, out_dir, fetch=fetch)


if __name__ == "__main__":
    unittest.main()
