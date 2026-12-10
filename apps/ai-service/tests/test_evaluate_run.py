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
from itertools import pairwise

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
import preprocess as P

T0 = pd.Timestamp("2026-12-01 00:00:00")
SERVERS = {name: F.DEFAULT_SERVERS[name] for name in ("InfraServer01", "InfraServer02")}
# Test rules (not the committed approved list): the synthetic faults set cpu 100 % and memory 99 %
RULES = [
    {"name": "High CPU", "metricField": "CPU_USAGE", "operator": "GREATER_THAN", "threshold": 80.0,
     "durationSeconds": 100, "cross_check": True},
    {"name": "High memory", "metricField": "MEM_USAGE", "operator": "GREATER_THAN", "threshold": 90.0,
     "durationSeconds": 60, "cross_check": True},
    {"name": "High load", "metricField": "LOAD_AVERAGE", "operator": "GREATER_THAN", "threshold": 4.0,
     "durationSeconds": 60, "cross_check": False},
]


def write_rules(path: str, rules: list[dict]):
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"approved_utc_date": "2026-12-01", "rules": rules}, f)


def at(h=0, m=0) -> pd.Timestamp:
    return T0 + pd.Timedelta(hours=h, minutes=m)


def make_frozen_model(artifacts_dir: str, sid: str, seed: int):
    """Model + scaler, then prepared/val_sequences.npy and a config whose threshold is the
    P95 of their errors, computed as train.py does; and the prepared training windows,
    scaler copy and meta.json the z-score baseline rebuilds its training rows from
    (the scaler of write_model is fitted on exactly those 500 rows)."""
    write_model(artifacts_dir, sid, list(C.FEATURE_COLUMNS), seed=seed)
    inference._model_cache.clear()
    art = inference.load_server_artifacts(sid, artifacts_dir)
    values = inference.model_input(art, make_metrics(400, seed=seed + 10))
    val = np.stack([values[i:i + C.WINDOW_SIZE] for i in range(len(values) - C.WINDOW_SIZE + 1)]).astype(np.float32)
    sdir = os.path.join(artifacts_dir, sid)
    os.makedirs(os.path.join(sdir, "prepared"))
    np.save(os.path.join(sdir, "prepared", "val_sequences.npy"), val)
    hist = make_metrics(500, seed=3)  # the rows write_model fitted the scaler on
    train = P.create_sequences(inference.model_input(art, hist))
    np.save(os.path.join(sdir, "prepared", "train_sequences.npy"), train)
    shutil.copyfile(os.path.join(sdir, "scaler.pkl"), os.path.join(sdir, "prepared", "scaler.pkl"))
    with open(os.path.join(sdir, "prepared", "meta.json"), "w") as f:
        json.dump({"features": list(C.FEATURE_COLUMNS), "train_rows": len(hist), "segments_used": 1,
                   "val_windows": len(val), "segments_with_validation": 1}, f)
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
        E.save_snapshot(df, cls.snapshot, T0 - timedelta(minutes=21), at(8), metric_rules=RULES)
        cls.rules_path = os.path.join(cls.base, "static_rules.json")
        write_rules(cls.rules_path, RULES)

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
        kw.setdefault("rules_path", self.rules_path)
        return E.run_evaluation(split, self.snapshot, artifacts_dir=self.artifacts, labels_dir=self.labels_dir,
                                results_dir=self.results, **kw)

    def report(self, out):
        with open(os.path.join(out, "report.json"), encoding="utf-8") as f:
            return json.load(f)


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
        self.assertTrue(any(x.startswith("Check timing") and "25 s" in x for x in r["limitations"]))
        self.assertTrue(any(x.startswith("Live alerts never resolve") and "K13" in x for x in r["limitations"]))
        self.assertFalse(any("Sub-second" in a for a in r["assumptions"]))
        self.assertIsNone(r["revision"])
        # the "alert already open at the fault start" check: every cell, both ways
        self.assertTrue(any(a.startswith("Alert already open at the fault start (added after the first dev run")
                            and "not a lock criterion" in a for a in r["assumptions"]))
        for c in r["main"]["cells"] + r["baselines"]["comparison"]:
            self.assertLessEqual(c["recall_alert_not_open"]["value"], c["recall"]["value"])
            self.assertEqual(set(c["alert_open_at_start"]), {"faults", "detected"})
        for e in live["events"]:
            self.assertEqual(e["alert_open_at_start"] is None, e["status"] != "complete")
        # normal time is scorable time only, never more than the labelled 3.5 h + benign per server
        for c in r["main"]["cells"]:
            self.assertLessEqual(c["normal_hours"], 2 * (3.5 + (4 * 60 + 200) / 3600) + 1e-9)
        with open(os.path.join(out, "report.md"), encoding="utf-8") as f:
            md = f.read()
        for heading in ("## Main result: live rule-engine checks every 30 s", "## Secondary result",
                        "## Coverage (M3 rule 7)", "## Assumptions", "## Known limitations", "Heartbeat gap",
                        "Recall, no alert open at start", "| Alert open at start |"):
            self.assertIn(heading, md)
        # every table row has as many cells as its header
        rows = [line for line in md.splitlines() if line.startswith("|")]
        for head, sep in pairwise(rows):
            if set(sep) <= set("|-"):
                self.assertEqual(head.count("|"), sep.count("|"), head)

    def test_a_revision_is_written_next_to_the_old_report(self):
        out, _ = self.run_eval()
        out2, status = self.run_eval(revision="r2")
        self.assertEqual((out2, status), (out + "-r2", "written"))
        self.assertEqual(self.report(out2)["revision"], "r2")
        self.assertTrue(os.path.exists(os.path.join(out, "report.json")))
        with open(os.path.join(out2, "report.md"), encoding="utf-8") as f:
            self.assertIn("report revision r2", f.readline())
        for bad in ("R2", "../x", "", "r 2"):
            with self.subTest(bad), self.assertRaisesRegex(E.EvaluationError, "revision"):
                self.run_eval(revision=bad)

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


Z_LOCKED = {"floor": (99, 1.5, 2), "min_std": (95, 1.25, 3)}  # each variant's own, unlike the LSTM's


class TestFinalLock(RunTest):
    Z_LOCKED = Z_LOCKED

    def setUp(self):
        super().setUp()
        self.write_labels("test", [dict(r, split="test") for r in labels()])
        self.locked_path = os.path.join(self.tmp, "locked_settings.json")
        with open(self.locked_path, "w", encoding="utf-8") as f:
            json.dump({"lstm": [95, 1.0, 2], "zscore": {v: list(s) for v, s in self.Z_LOCKED.items()}}, f)

    def run_eval(self, split="dev", **kw):
        kw.setdefault("locked_path", self.locked_path)
        return super().run_eval(split, **kw)

    def test_final_refuses_any_setting_other_than_the_locked_one(self):
        cases = {"LSTM": {"setting": (99, 1.5, 1), "zscore_settings": self.Z_LOCKED},
                 "z-score floor": {"setting": (95, 1.0, 2),
                                   "zscore_settings": {**self.Z_LOCKED, "floor": (95, 1.0, 3)}},
                 "z-score min_std": {"setting": (95, 1.0, 2),
                                     "zscore_settings": {**self.Z_LOCKED, "min_std": (99, 1.5, 2)}}}
        for name, kw in cases.items():
            with self.subTest(name), self.assertRaisesRegex(E.EvaluationError, f"locked on dev.*{name}"):
                self.run_eval("test", final=True, **kw)
        with self.assertRaisesRegex(E.EvaluationError, "missing"):
            self.run_eval("test", final=True, setting=(95, 1.0, 2), zscore_settings=self.Z_LOCKED,
                          locked_path=os.path.join(self.tmp, "nope.json"))
        self.assertFalse(os.path.exists(self.results))  # nothing written, no lock file
        # 95,1,2 and 95.0,1.0,2 are the same setting
        E.check_locked_settings((95.0, 1, 2), {v: tuple(map(float, s)) for v, s in self.Z_LOCKED.items()},
                                self.locked_path)

    def test_the_committed_lock_file_holds_the_approved_settings(self):
        with open(E.LOCKED_SETTINGS_FILE, encoding="utf-8") as f:
            locked = json.load(f)
        self.assertEqual(locked["lstm"], [99, 1.5, 1])
        self.assertEqual(locked["zscore"], {"floor": [95, 1.0, 3], "min_std": [95, 1.0, 3]})

    def test_test_split_needs_final_and_a_setting(self):
        with self.assertRaisesRegex(E.EvaluationError, "needs --final"):
            self.run_eval("test")
        with self.assertRaisesRegex(E.EvaluationError, "needs --setting"):
            self.run_eval("test", final=True, zscore_settings=self.Z_LOCKED)
        with self.assertRaisesRegex(E.EvaluationError, "needs --zscore-setting"):
            self.run_eval("test", final=True, setting=(95, 1.0, 2))
        with self.assertRaisesRegex(E.EvaluationError, "needs --zscore-setting"):
            self.run_eval("test", final=True, setting=(95, 1.0, 2), zscore_settings={"floor": (99, 1.5, 2)})
        with self.assertRaisesRegex(E.EvaluationError, "only for the test split"):
            self.run_eval("dev", final=True, setting=(95, 1.0, 2), zscore_settings=self.Z_LOCKED)
        with self.assertRaisesRegex(E.EvaluationError, "only for the final test run"):
            self.run_eval("dev", zscore_settings=self.Z_LOCKED)
        self.assertFalse(os.path.exists(self.results))  # nothing written by a refused run

    def test_final_runs_once_with_each_detectors_own_locked_setting(self):
        out, status = self.run_eval("test", final=True, setting=(95, 1.0, 2), zscore_settings=self.Z_LOCKED)
        self.assertEqual(status, "written")
        self.assertTrue(out.endswith("-final"))
        r = self.report(out)
        self.assertEqual([c["key"] for c in r["main"]["cells"]], ["P95 x1 k=2"])
        self.assertEqual(r["grid"], {"locked": [95, 1.0, 2],
                                     "zscore_locked": {"floor": [99, 1.5, 2], "min_std": [95, 1.25, 3]}})
        self.assertTrue(r["final"])
        # no grid on the test split: every detector at its own setting locked on dev
        self.assertEqual([(c["detector"], c["role"], c["key"]) for c in r["baselines"]["comparison"]], [
            ("LSTM", "locked setting", "P95 x1 k=2"),
            ("z-score (std floor only)", "locked setting", "P99 x1.5 k=2"),
            ("z-score (minimum std)", "locked setting", "P95 x1.25 k=3"),
            ("Static rules", "approved rules", "static rules")])
        variants = r["baselines"]["zscore"]["variants"]
        self.assertEqual([c["key"] for c in variants["floor"]["main"]["cells"]], ["P99 x1.5 k=2"])
        self.assertEqual([c["key"] for c in variants["min_std"]["secondary"]["cells"]], ["P95 x1.25 k=3"])
        self.assertTrue(any(a.startswith("Every detector is locked on dev") for a in r["assumptions"]))
        with open(os.path.join(out, "report.md"), encoding="utf-8") as f:
            self.assertIn("Locked setting evaluated (this variant's own, chosen on dev): **P99 x1.5 k=2**", f.read())
        # the same cell as on dev (same calibration, same events): the locked thresholds are the variant's own
        dev = self.report(self.run_eval("dev")[0])["baselines"]["zscore"]["variants"]
        for v, key in (("floor", "P99 x1.5 k=2"), ("min_std", "P95 x1.25 k=3")):
            on_dev = next(c for c in dev[v]["main"]["cells"] if c["key"] == key)
            self.assertEqual(variants[v]["main"]["cells"][0], on_dev)
        self.assertTrue(os.path.isfile(os.path.join(self.results, "test.final.lock")))
        with self.assertRaisesRegex(E.EvaluationError, "already been run"):
            self.run_eval("test", final=True, setting=(95, 1.0, 2), zscore_settings=self.Z_LOCKED)

    def test_cli_refuses_the_test_split_without_final(self):
        self.assertEqual(E.main(["run", "--split", "test", "--snapshot", self.snapshot]), 2)

    def test_cli_parses_and_refuses_zscore_settings(self):
        base = ["run", "--split", "test", "--snapshot", self.snapshot, "--final", "--setting", "95,1.0,2"]
        self.assertEqual(E.parse_setting("99,1.5,2"), (99.0, 1.5, 2))
        for bad in (["--zscore-setting", "median=95,1.0,1"], ["--zscore-setting", "floor=95,1.0"],
                    ["--zscore-setting", "floor=95,1,1", "--zscore-setting", "floor=99,1,1"],
                    ["--zscore-setting", "floor=95,1.0,1"]):  # the last one misses min_std
            with self.subTest(bad=bad):
                self.assertEqual(E.main(base + bad), 2)  # refused before any file is read


class TestMakeSnapshot(RunTest):
    def test_snapshot_reads_from_twenty_minutes_before_t0_and_names_the_file(self):
        calls = []

        def fetch(sids, start, end):
            calls.append((sorted(sids), start, end))
            return server_rows(SERVERS["InfraServer01"], 1, at(1))

        out_dir = os.path.join(self.tmp, "snaps")
        # the database returns the rule fields only, in its own order
        db_rules = [{k: r[k] for k in reversed(E.B.RULE_KEYS)} for r in reversed(RULES)]
        path, meta = E.make_snapshot("dev", at(8).to_pydatetime(), self.artifacts, out_dir, fetch=fetch,
                                     fetch_rules=lambda sids: db_rules, rules_path=self.rules_path)
        self.assertEqual(os.path.basename(path), "dev-20261201T080000.csv")
        self.assertEqual(calls, [(sorted(SERVERS.values()), (T0 - timedelta(minutes=20)).to_pydatetime(),
                                  at(8).to_pydatetime())])
        self.assertEqual(meta["csv_sha256"], E.sha256_file(path))
        self.assertEqual([r["name"] for r in meta["metric_rules"]], ["High CPU", "High load", "High memory"])
        with open(path + ".json", encoding="utf-8") as f:
            self.assertEqual(json.load(f)["metric_rules"], meta["metric_rules"])
        with self.assertRaises(E.SnapshotError):
            E.make_snapshot("dev", at(8).to_pydatetime(), self.artifacts, out_dir, fetch=fetch,
                            fetch_rules=lambda sids: db_rules, rules_path=self.rules_path)

    def test_refuses_before_reading_metrics_when_the_live_rules_differ(self):
        calls = []
        out_dir = os.path.join(self.tmp, "snaps")
        cases = {
            "not approved": RULES + [{"name": "Test CPU", "metricField": "CPU_USAGE", "operator": "GREATER_THAN",
                                      "threshold": 1.0, "durationSeconds": 60}],
            "approved but not active": RULES[:2],
            "changed": [RULES[0], RULES[1], {**RULES[2], "threshold": 1.0}],
        }
        for reason, found in cases.items():
            with self.subTest(reason), self.assertRaisesRegex(E.SnapshotError, reason):
                E.make_snapshot("dev", at(8).to_pydatetime(), self.artifacts, out_dir,
                                fetch=lambda *a: calls.append(a), fetch_rules=lambda sids, f=found: f,
                                rules_path=self.rules_path)
        self.assertEqual(calls, [])
        self.assertFalse(os.path.exists(out_dir))


def write_manifest(models_dir: str, path: str):
    files = {}
    for root, _, names in os.walk(models_dir):
        for n in names:
            p = os.path.join(root, n)
            files[os.path.relpath(p, models_dir).replace(os.sep, "/")] = E.sha256_file(p)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"files": files}, f)


class TestFrozenModels(RunTest):
    """The evaluation reads a protected copy of the models, checked against a manifest."""

    def setUp(self):
        super().setUp()
        self.copy = os.path.join(self.tmp, "frozen_models")
        shutil.copytree(self.artifacts, self.copy)
        self.manifest = os.path.join(self.tmp, "frozen_models.json")
        write_manifest(self.copy, self.manifest)
        sdir = os.path.join(self.copy, SERVERS["InfraServer01"])
        self.model_file = os.path.join(sdir, "model.pt")

    def test_tools_default_to_the_protected_copy(self):
        import inspect

        import cross_check as X
        for fn in (E.run_evaluation, E.make_snapshot, X.run):
            self.assertEqual(inspect.signature(fn).parameters["artifacts_dir"].default, E.FROZEN_MODELS_DIR)
        self.assertEqual(E.FROZEN_MODELS_DIR, os.path.join(AI_DIR, "eval", "frozen_models"))
        self.assertNotEqual(os.path.abspath(E.FROZEN_MODELS_DIR), os.path.abspath(C.ARTIFACTS_DIR))

    def test_an_unchanged_copy_passes(self):
        E.check_frozen_models(self.copy, self.manifest)

    def test_a_changed_missing_or_extra_file_is_refused(self):
        with open(self.model_file, "ab") as f:
            f.write(b"x")
        with self.assertRaisesRegex(E.EvaluationError, "model.pt: sha256 differs"):
            E.check_frozen_models(self.copy, self.manifest)
        os.remove(self.model_file)
        with self.assertRaisesRegex(E.EvaluationError, "model.pt: missing"):
            E.check_frozen_models(self.copy, self.manifest)
        write_manifest(self.copy, self.manifest)
        with open(os.path.join(self.copy, "extra.txt"), "w") as f:
            f.write("x")
        with self.assertRaisesRegex(E.EvaluationError, "extra.txt: not in the manifest"):
            E.check_frozen_models(self.copy, self.manifest)

    def test_run_and_snapshot_check_the_copy_before_reading_anything(self):
        from unittest import mock
        with open(self.model_file, "ab") as f:
            f.write(b"x")
        calls = []
        with mock.patch.object(E, "FROZEN_MODELS_DIR", self.copy), mock.patch.object(E, "FROZEN_MANIFEST", self.manifest):
            with self.assertRaisesRegex(E.EvaluationError, "does not match"):
                E.run_evaluation("dev", self.snapshot, artifacts_dir=self.copy, labels_dir=self.labels_dir,
                                 results_dir=self.results, rules_path=self.rules_path)
            with self.assertRaisesRegex(E.EvaluationError, "does not match"):
                E.make_snapshot("dev", at(8).to_pydatetime(), self.copy, os.path.join(self.tmp, "snaps"),
                                fetch=lambda *a: calls.append(a), fetch_rules=lambda sids: calls.append(sids),
                                rules_path=self.rules_path)
        self.assertEqual(calls, [])
        self.assertFalse(os.path.exists(self.results))

    def test_the_copy_gives_the_same_report_as_the_original(self):
        from unittest import mock
        out, _ = self.run_eval()
        with open(os.path.join(out, "report.json"), "rb") as f:
            original = f.read()
        results2 = os.path.join(self.tmp, "results2")
        with mock.patch.object(E, "FROZEN_MODELS_DIR", self.copy), mock.patch.object(E, "FROZEN_MANIFEST", self.manifest):
            out2, status = E.run_evaluation("dev", self.snapshot, artifacts_dir=self.copy, labels_dir=self.labels_dir,
                                            results_dir=results2, rules_path=self.rules_path)
        self.assertEqual(status, "written")
        with open(os.path.join(out2, "report.json"), "rb") as f:
            self.assertEqual(f.read(), original)


class TestStaticRuleGuards(RunTest):
    def _snapshot_with(self, rules, name):
        df, meta = E.load_snapshot(self.snapshot)
        path = os.path.join(self.tmp, name)
        E.save_snapshot(df, path, pd.Timestamp(meta["start_exclusive"]), pd.Timestamp(meta["end_inclusive"]),
                        metric_rules=rules)
        return path

    def test_refuses_a_snapshot_without_recorded_rules(self):
        df, meta = E.load_snapshot(self.snapshot)
        path = os.path.join(self.tmp, "dev-norules.csv")
        E.save_snapshot(df, path, pd.Timestamp(meta["start_exclusive"]), pd.Timestamp(meta["end_inclusive"]))
        with self.assertRaisesRegex(E.EvaluationError, "records no METRIC_THRESHOLD rules"):
            E.run_evaluation("dev", path, artifacts_dir=self.artifacts, labels_dir=self.labels_dir,
                             results_dir=self.results, rules_path=self.rules_path)

    def test_refuses_a_snapshot_whose_rules_differ_from_the_approved_list(self):
        path = self._snapshot_with([{**RULES[0], "durationSeconds": 60}, *RULES[1:]], "dev-other.csv")
        with self.assertRaisesRegex(E.EvaluationError, "rules differ"):
            E.run_evaluation("dev", path, artifacts_dir=self.artifacts, labels_dir=self.labels_dir,
                             results_dir=self.results, rules_path=self.rules_path)
        self.assertFalse(os.path.exists(self.results))

    def test_refuses_a_broken_rules_file(self):
        bad = os.path.join(self.tmp, "bad_rules.json")
        write_rules(bad, [{**RULES[0], "operator": "EQUALS"}])
        with self.assertRaises(E.B.RuleError):
            self.run_eval(rules_path=bad)

    def test_the_committed_rules_are_the_owner_approved_list(self):
        rules, info = E.load_static_rules()
        self.assertEqual(info["file"], "static_rules.json")
        self.assertEqual([(r["name"], r["metricField"], r["operator"], r["threshold"], r["durationSeconds"],
                           r["cross_check"]) for r in rules], [
            ("High CPU alert", "CPU_USAGE", "GREATER_THAN", 80.0, 100, True),
            ("High Disk Usage", "DISK_USAGE", "GREATER_THAN", 85.0, 60, True),
            ("High Load Alert", "LOAD_AVERAGE", "GREATER_THAN", 4.0, 60, False),
            ("High Memory Alert", "MEM_USAGE", "GREATER_THAN", 90.0, 60, True),
            ("High process count", "PROCESS_COUNT", "GREATER_THAN", 360.0, 60, True)])


class TestBaselines(RunTest):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tmp_cls = tempfile.mkdtemp(dir=cls.base)
        labels_dir = os.path.join(cls.tmp_cls, "labels")
        os.makedirs(labels_dir)
        with open(os.path.join(labels_dir, "dev.jsonl"), "w", encoding="utf-8") as f:
            f.writelines(json.dumps(r) + "\n" for r in labels())
        inference._model_cache.clear()
        out, _ = E.run_evaluation("dev", cls.snapshot, artifacts_dir=cls.artifacts, labels_dir=labels_dir,
                                  results_dir=os.path.join(cls.tmp_cls, "results"), rules_path=cls.rules_path)
        with open(os.path.join(out, "report.json"), encoding="utf-8") as f:
            cls.r = json.load(f)
        with open(os.path.join(out, "report.md"), encoding="utf-8") as f:
            cls.md = f.read()

    def events(self, res):
        return {e["id"]: e for e in res["events"]}

    def test_comparison_lists_every_detector(self):
        rows = self.r["baselines"]["comparison"]
        self.assertEqual(rows[0]["detector"], "LSTM")
        self.assertEqual(rows[0]["key"], "P95 x1 k=1")
        detectors = [c["detector"] for c in rows]
        self.assertEqual(sorted(set(detectors)), ["LSTM", "Static rules", "z-score (minimum std)",
                                                  "z-score (std floor only)"])
        self.assertEqual(detectors[-1], "Static rules")
        lstm_live = next(c for c in self.r["main"]["cells"] if c["key"] == "P95 x1 k=1")
        self.assertEqual({k: v for k, v in rows[0].items() if k not in ("detector", "role")}, lstm_live)

    def test_every_detector_has_the_same_events_and_normal_time(self):
        lstm = self.r["main"]["details"]["P95 x1 k=1"]
        sr = self.r["baselines"]["static_rules"]["main"]["details"]
        z = self.r["baselines"]["zscore"]["variants"]["floor"]["main"]["details"]["P95 x1 k=1"]
        for other in (sr, z):
            self.assertEqual([(e["id"], e["status"]) for e in other["events"]],
                             [(e["id"], e["status"]) for e in lstm["events"]])
            self.assertEqual(other["false_alarms"]["normal_hours"], lstm["false_alarms"]["normal_hours"])

    def test_static_rules_known_answers(self):
        sr = self.r["baselines"]["static_rules"]
        ev = self.events(sr["main"]["details"])
        for name in SERVERS:
            # memory 99 % breaches "> 90 % for 60 s" first: the check 60 s after the fault start
            self.assertTrue(ev[f"{name}-cpu"]["detected"])
            self.assertEqual(ev[f"{name}-cpu"]["delay_s"], 60.0)
            self.assertFalse(ev[f"{name}-mem"]["detected"])  # no load was injected for it
        self.assertEqual(sr["main"]["cell"]["alerts"], 0)
        per_rule = {c["key"]: c for c in sr["main"]["per_rule"]}
        self.assertEqual(per_rule["High CPU"]["median_delay_s"], 120.0)  # 100 s, then the next 30 s check
        self.assertEqual(per_rule["High memory"]["median_delay_s"], 60.0)
        self.assertEqual(per_rule["High load"]["recall"]["value"], 0.0)
        self.assertEqual(sr["secondary"]["cell"]["key"], "static rules")

    def test_zscore_known_answers(self):
        z = self.r["baselines"]["zscore"]
        for v in ("floor", "min_std"):
            main = z["variants"][v]["main"]
            self.assertEqual(len(main["cells"]), 24)
            self.assertEqual(len(z["variants"][v]["secondary"]["cells"]), 24)
            ev = self.events(main["details"]["P95 x1 k=1"])
            for name in SERVERS:
                self.assertTrue(ev[f"{name}-cpu"]["detected"])
        for s in z["servers"].values():
            self.assertEqual(s["train_rows"], 500)
            self.assertEqual(s["std"]["diskUsage"], 0.0)  # constant 52 % in the synthetic training rows
            self.assertEqual(s["min_std_used_for"], ["diskUsage"])

    def test_inputs_and_report_text(self):
        inp = self.r["inputs"]
        self.assertEqual(inp["static_rules"]["sha256"], E.sha256_file(self.rules_path))
        for sid in SERVERS.values():
            self.assertIn("prepared/train_sequences.npy", self.r["models"][sid]["files"])
        self.assertTrue(any("single reading" in x for x in self.r["limitations"]))
        self.assertTrue(any("left out of the real-alert cross-check: High load" in x for x in self.r["limitations"]))
        self.assertTrue(any(a.startswith("Baselines (M4)") for a in self.r["assumptions"]))
        for text in ("## Baselines: same checks, same scoring code", "### Static rules", "### z-score",
                     "#### z-score (std floor only)", "#### z-score (minimum std)", "| Approved static rules |"):
            self.assertIn(text, self.md)


if __name__ == "__main__":
    unittest.main()
