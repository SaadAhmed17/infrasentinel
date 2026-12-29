"""
M1 tests for eval/inject_faults.py. No network, database or real load: clocks,
HTTP probes and process execution are all faked.

Run from apps/ai-service with the venv active:
    python -m unittest discover -s tests -v
"""

import itertools
import json
import math
import os
import shutil
import signal
import sys
import tempfile
import unittest
from typing import ClassVar

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "eval"))

import inject_faults as F

S1, S2, S3 = "InfraServer01", "InfraServer02", "InfraServer03"
T0 = {sid: "2026-12-05T19:16:26.997" for sid in F.DEFAULT_SERVERS.values()}
START = "2026-12-07T09:00:00"
GIB = 1024 ** 3


class FakeClock:
    """VM clock that only moves when the code sleeps or a probe takes time."""

    def __init__(self, start: float, true_offset: float = 2.345, rtt: float = 0.004):
        self.t, self.offset, self.rtt = start, true_offset, rtt

    def now(self):
        return self.t

    def sleep(self, s):
        self.t += max(0.0, s)

    def probe(self):
        t_send = self.t
        self.t += self.rtt / 2
        server = math.floor(self.t + self.offset)  # Date header: whole seconds, rounded down
        self.t += self.rtt / 2
        return t_send, float(server), self.t


def fake_io(clock, executed=None, status=("completed", 0), mem=None, free=10 * GIB):
    def run(acts, timeout, log):
        if executed is not None:
            executed.append(acts)
        clock.sleep(60)
        return status
    return F.Io(now=clock.now, sleep=clock.sleep, probe=clock.probe, execute=run,
                meminfo=lambda: mem or {"total": 2 * GIB, "available": int(1.5 * GIB)},
                disk_free=lambda p: free)


class TempDir(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def labels(self, name="labels.jsonl"):
        return os.path.join(self.tmp, name)

    def read(self, path):
        with open(path) as f:
            return [json.loads(line) for line in f]


class TestClock(unittest.TestCase):
    def test_probes_bound_the_true_offset_to_about_one_round_trip(self):
        for true in (2.345, -0.71, 0.0, 3600.999):
            c = FakeClock(F.epoch_of(START) + 0.123, true_offset=true)
            o = F.measure_offset(c.probe, c.sleep, c.now)
            self.assertLessEqual(abs(o.offset_s - true), o.err_s + 1e-9)
            self.assertLess(2 * o.err_s, c.rtt + 0.02)

    def test_real_http_probe_against_local_server(self):
        """End to end over real HTTP: a 404 with a Date header is enough, offset ~0 on one machine."""
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        class NotFound(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_error(404)

            def log_message(self, *a):
                pass

        srv = ThreadingHTTPServer(("127.0.0.1", 0), NotFound)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            url = f"http://127.0.0.1:{srv.server_address[1]}"
            o = F.measure_offset(lambda: F.http_date_probe(url))
        finally:
            srv.shutdown()
            srv.server_close()
        self.assertLess(abs(o.offset_s), 0.05)
        self.assertLess(o.err_s, 0.05)

    def test_unreachable_api_is_a_clock_error(self):
        with self.assertRaises(F.ClockError):
            F.http_date_probe("http://127.0.0.1:9", timeout=1)

    def test_disagreeing_probes_are_rejected(self):
        with self.assertRaises(F.ClockError):
            F.offset_from_probes([(0.0, 100.0, 0.01), (1.0, 50.0, 1.01)])

    def test_single_probe_is_within_one_second(self):
        o = F.offset_from_probes([(10.2, 12.0, 10.21)])
        self.assertLessEqual(o.err_s, 0.51)


class TestIdentityAndEnv(TempDir):
    def env(self, n, body="API_KEY=secret-should-not-be-read\nAPI_URL=\"http://192.168.1.5:3001\"\n"):
        path = os.path.join(self.tmp, f".env.server{n}")
        with open(path, "w") as f:
            f.write(body)
        return path

    def test_server_must_match_env_file(self):
        self.assertEqual(F.check_server_matches_env(S1, self.env(1)), 1)
        self.assertEqual(F.check_server_matches_env(S3, self.env(3)), 3)
        with self.assertRaises(F.ConfigError):
            F.check_server_matches_env(S1, self.env(2))
        with self.assertRaises(F.ConfigError):
            F.check_server_matches_env(S1, os.path.join(self.tmp, ".env"))
        with self.assertRaises(F.ConfigError):
            F.check_server_matches_env("InfraServer09", self.env(9))

    def test_cli_refuses_mismatched_env_before_any_probe(self):
        code = F.main(["clock", "--server", S1, "--env-file", self.env(2), "--workdir", self.tmp])
        self.assertEqual(code, 2)

    def keep_signal_handlers(self):
        for name in ("SIGTERM", "SIGHUP"):
            if hasattr(signal, name):
                sig = getattr(signal, name)
                self.addCleanup(signal.signal, sig, signal.getsignal(sig))

    def run_log(self, server=S1):
        with open(os.path.join(self.tmp, "logs", f"run-{server}.log"), encoding="utf-8") as f:
            return f.read()

    def test_refusal_is_written_to_run_log(self):
        """API down at a clock check: the REFUSED reason must survive in the log, not only the terminal."""
        self.keep_signal_handlers()
        sched = os.path.join(self.tmp, "s.json")
        with open(sched, "w") as f:
            json.dump(F.make_schedule("dev", 42, START, T0, F.DEFAULT_SERVERS), f)
        env = self.env(1, body="API_URL=http://127.0.0.1:9\n")
        code = F.main(["run", "--server", S1, "--env-file", env, "--workdir", self.tmp, "--schedule", sched])
        self.assertEqual(code, 2)
        self.assertIn("REFUSED: API not reachable", self.run_log())

    def test_crash_is_written_to_run_log(self):
        self.keep_signal_handlers()
        sched = os.path.join(self.tmp, "broken.json")
        with open(sched, "w") as f:
            f.write("{")
        with self.assertRaises(json.JSONDecodeError):
            F.main(["run", "--server", S1, "--env-file", self.env(1), "--workdir", self.tmp, "--schedule", sched])
        log = self.run_log()
        self.assertIn("CRASHED:", log)
        self.assertIn("JSONDecodeError", log)

    def test_sigterm_stops_like_ctrl_c_and_is_logged(self):
        self.keep_signal_handlers()
        io = F.Io(log_file=os.path.join(self.tmp, "x.log"))
        F._stop_like_ctrl_c_on_signals(io)
        handler = signal.getsignal(signal.SIGTERM)
        with self.assertRaises(KeyboardInterrupt):
            handler(signal.SIGTERM, None)
        with open(io.log_file, encoding="utf-8") as f:
            self.assertIn("received SIGTERM", f.read())

    def test_plan_writes_lf_only(self):
        """Same bytes on Windows and Linux, so schedule_sha256 on the VMs matches the committed file."""
        arts, out = os.path.join(self.tmp, "artifacts"), os.path.join(self.tmp, "schedules")
        for sid in F.DEFAULT_SERVERS.values():
            os.makedirs(os.path.join(arts, sid))
            with open(os.path.join(arts, sid, "config.json"), "w") as f:
                json.dump({"data": {"data_end": "2026-12-05 19:16:26.997"}}, f)
        code = F.main(["plan", "--split", "dev", "--seed", "42", "--start", START, "--artifacts", arts, "--out", out])
        self.assertEqual(code, 0)
        with open(os.path.join(out, "dev-s42.json"), "rb") as f:
            self.assertNotIn(b"\r", f.read())

    def test_only_api_url_is_read(self):
        self.assertEqual(F.read_api_url(self.env(1)), "http://192.168.1.5:3001")
        with self.assertRaises(F.ConfigError):
            F.read_api_url(self.env(1, body="API_KEY=x\n"))


class TestPlan(unittest.TestCase):
    def sched(self, **kw):
        return F.make_schedule("dev", 42, START, T0, F.DEFAULT_SERVERS, **kw)

    def test_same_seed_same_schedule(self):
        self.assertEqual(self.sched(), self.sched())
        self.assertNotEqual(self.sched()["events"], F.make_schedule("dev", 43, START, T0, F.DEFAULT_SERVERS)["events"])

    def test_dev_has_36_faults_and_6_benign_slots(self):
        ev = self.sched()["events"]
        faults = [e for e in ev if e["kind"] == "fault"]
        self.assertEqual((len(faults), len(ev) - len(faults)), (36, 6))
        for s in (S1, S2, S3):
            combos = {(e["fault_type"], e["intensity"]) for e in faults if e["server"] == s}
            self.assertEqual(len(combos), 12)  # every type x intensity once per VM
            self.assertEqual(sum(e["kind"] == "benign_busy" and e["server"] == s for e in ev), 2)
        self.assertTrue(all(F.MIN_FAULT_S <= e["duration_s"] <= F.MAX_FAULT_S for e in faults))

    def test_slots_are_staggered_with_cooldown(self):
        ev = self.sched()["events"]
        for a, b in itertools.pairwise(ev):
            self.assertNotEqual(a["server"], b["server"])  # never the same VM twice in a row
            self.assertEqual(a["slot_end_utc"], b["slot_start_utc"])  # no two slots overlap
        for e in ev:
            slot = F.epoch_of(e["slot_end_utc"]) - F.epoch_of(e["slot_start_utc"])
            if e["duration_s"]:
                self.assertGreaterEqual(slot - e["duration_s"], F.COOLDOWN_MIN_S)

    def test_parts_cover_every_event_once(self):
        ids = [e["id"] for k in (1, 2) for e in self.sched(parts=2, part=k)["events"]]
        self.assertEqual(sorted(ids), sorted(e["id"] for e in self.sched()["events"]))
        self.assertEqual(self.sched(parts=2, part=2)["events"][0]["slot_start_utc"], START + ".000")

    def test_extra_event_is_repeated_at_the_end(self):
        """A skipped part-1 slot goes to the end of part 2, unchanged apart from its slot time."""
        p1, p2 = self.sched(parts=2, part=1)["events"], self.sched(parts=2, part=2)["events"]
        sched = self.sched(parts=2, part=2, extra=["dev-s42-001"])
        ev = sched["events"]
        self.assertEqual(sched["extra"], ["dev-s42-001"])
        self.assertEqual(len(ev), len(p2) + 1)
        self.assertEqual(ev[:-1], p2)  # the rest of part 2 is untouched
        strip = lambda e: {k: v for k, v in e.items() if not k.startswith("slot_") and k != "rescheduled"}
        self.assertEqual(strip(ev[-1]), strip(p1[0]))
        self.assertTrue(ev[-1]["rescheduled"])
        self.assertEqual(ev[-1]["slot_start_utc"], ev[-2]["slot_end_utc"])
        for a, b in itertools.pairwise(ev):
            self.assertNotEqual(a["server"], b["server"])

    def test_extra_event_refusals(self):
        p1, p2 = self.sched(parts=2, part=1)["events"], self.sched(parts=2, part=2)["events"]
        same_vm = next(e["id"] for e in p1 if e["server"] == p2[-1]["server"])
        for bad in ([same_vm], [p2[0]["id"]], ["dev-s42-999"]):
            with self.assertRaises(F.ConfigError):
                self.sched(parts=2, part=2, extra=bad)

    MAKEUP: ClassVar[list] = [f"dev-s42-{n:03d}" for n in (1, 3, 4, 24, 25, 26, 28, 30, 31, 33, 35, 36, 37,
                                                            38, 39, 40, 41, 42)]
    LAST: ClassVar[list] = ["dev-s42-025", "dev-s42-038", "dev-s42-039"]

    def test_makeup_part_holds_exactly_the_listed_events(self):
        sched = self.sched(only=self.MAKEUP, last=self.LAST, name="p3")
        ev, full = sched["events"], {e["id"]: e for e in self.sched()["events"]}
        self.assertEqual(sched["schedule_id"], "dev-s42-p3")
        self.assertEqual(sorted(e["id"] for e in ev), sorted(self.MAKEUP))
        self.assertEqual({e["id"] for e in ev[-3:]}, set(self.LAST))  # risky events at the end
        strip = lambda e: {k: v for k, v in e.items() if not k.startswith("slot_") and k != "rescheduled"}
        for e in ev:
            self.assertTrue(e["rescheduled"])
            self.assertEqual(strip(e), strip(full[e["id"]]))  # same type, intensity, duration, VM
        for a, b in itertools.pairwise(ev):
            self.assertNotEqual(a["server"], b["server"])
            self.assertEqual(a["slot_end_utc"], b["slot_start_utc"])
        self.assertEqual(sched, self.sched(only=self.MAKEUP, last=self.LAST, name="p3"))  # reproducible

    def test_makeup_part_refusals(self):
        same_vm = [e["id"] for e in self.sched()["events"] if e["server"] == S1][:2]
        bad = [{"only": ["dev-s42-999"], "name": "p3"},
               {"only": self.MAKEUP, "last": ["dev-s42-002"], "name": "p3"},  # --last not in --only
               {"only": self.MAKEUP},                                          # no --name
               {"only": self.MAKEUP, "name": "p3", "parts": 2},
               {"only": ["dev-s42-001", "dev-s42-001"], "name": "p3"},
               {"only": same_vm, "name": "p3"}]                                # same VM twice in a row
        for kw in bad:
            with self.assertRaises(F.ConfigError, msg=kw):
                self.sched(**kw)

    def test_benign_redo_part_replaces_each_short_benign_slot(self):
        """Same VM and benign type as each old slot, 180-300 s, new ids that name the old one."""
        sched = self.sched(redo_benign=True, name="b1")
        ev, old = sched["events"], {e["id"]: e for e in self.sched()["events"] if e["kind"] == "benign_busy"}
        self.assertEqual(sched["schedule_id"], "dev-s42-b1")
        self.assertTrue(sched["redo_benign"])
        self.assertEqual(len(ev), 6)
        self.assertEqual(sorted(e["supersedes"] for e in ev), sorted(old))
        for e in ev:
            self.assertRegex(e["id"], r"^dev-s42-b1-0[1-6]$")
            self.assertEqual((e["server"], e["fault_type"], e["kind"]),
                             (old[e["supersedes"]]["server"], old[e["supersedes"]]["fault_type"], "benign_busy"))
            self.assertTrue(F.MIN_FAULT_S <= e["duration_s"] <= F.MAX_FAULT_S)
        for s in (S1, S2, S3):
            self.assertEqual(sum(e["server"] == s for e in ev), 2)
        for a, b in itertools.pairwise(ev):
            self.assertNotEqual(a["server"], b["server"])
            self.assertEqual(a["slot_end_utc"], b["slot_start_utc"])
        self.assertEqual(sched, self.sched(redo_benign=True, name="b1"))  # reproducible
        self.assertEqual(self.sched()["events"], self.sched()["events"])  # base schedule unaffected
        for kw in ({}, {"name": "b1", "parts": 2}, {"name": "b1", "only": ["dev-s42-001"]},
                   {"name": "b1", "extra": ["dev-s42-001"]}):
            with self.assertRaises(F.ConfigError, msg=kw):
                self.sched(redo_benign=True, **kw)

    def test_refuses_to_schedule_before_t0(self):
        with self.assertRaises(F.ConfigError):
            F.make_schedule("dev", 42, "2026-12-05T19:00:00", T0, F.DEFAULT_SERVERS)
        with self.assertRaises(F.ConfigError):
            F.make_schedule("dev", 42, "2026-12-05T19:16:26.997", T0, F.DEFAULT_SERVERS)


def one_event_schedule(events, t0=T0):
    return {"schema": 1, "schedule_id": "dev-test", "split": "dev", "servers": dict(F.DEFAULT_SERVERS),
            "t0": dict(t0), "events": events}


def ev(n, server, start, kind="fault", ft="cpu", it="high", dur=200):
    s = F.epoch_of(start)
    return {"n": n, "id": f"dev-test-{n:03d}", "server": server, "kind": kind, "fault_type": ft,
            "intensity": it if kind == "fault" else None, "duration_s": dur if kind == "fault" else None,
            "slot_start_utc": F.iso(s), "slot_end_utc": F.iso(s + 900)}


class TestRun(TempDir):
    def test_runs_only_this_vms_events_and_labels_both_clocks(self):
        sched = F.make_schedule("dev", 42, START, T0, F.DEFAULT_SERVERS)
        clock, executed = FakeClock(F.epoch_of(START) - 3600), []
        rows = F.run_schedule(sched, "abc", S1, fake_io(clock, executed), self.labels(), self.tmp, "server1")
        mine = [e for e in sched["events"] if e["server"] == S1]
        self.assertEqual(len(rows), len(mine))
        self.assertEqual(len(executed), len(mine))
        self.assertEqual(rows, self.read(self.labels()))
        for r, e in zip(rows, mine):
            self.assertEqual((r["server_name"], r["id"], r["schedule_sha256"]), (S1, e["id"], "abc"))
            self.assertAlmostEqual(r["start_offset_s"], clock.offset, delta=r["start_offset_err_s"] + 1e-3)
            # Started at the slot start in API time, within the clock bound.
            self.assertAlmostEqual(F.epoch_of(r["start_api_utc"]), F.epoch_of(e["slot_start_utc"]), delta=0.05)
        self.assertEqual(F.validate_rows(rows, T0), [])

    def test_missed_slot_is_skipped_without_label(self):
        sched = one_event_schedule([ev(1, S1, START), ev(2, S1, "2026-12-07T09:30:00")])
        clock, executed = FakeClock(F.epoch_of(START) + 300), []
        rows = F.run_schedule(sched, "x", S1, fake_io(clock, executed), self.labels(), self.tmp, "server1")
        self.assertEqual([r["id"] for r in rows], ["dev-test-002"])
        self.assertEqual(len(executed), 1)

    def test_event_before_t0_is_skipped_without_label(self):
        late_t0 = {sid: "2026-12-07T09:10:00" for sid in F.DEFAULT_SERVERS.values()}
        sched = one_event_schedule([ev(1, S1, START), ev(2, S1, "2026-12-07T09:30:00")], t0=late_t0)
        clock, executed = FakeClock(F.epoch_of(START) - 600), []
        rows = F.run_schedule(sched, "x", S1, fake_io(clock, executed), self.labels(), self.tmp, "server1")
        self.assertEqual([r["id"] for r in rows], ["dev-test-002"])

    def test_abort_writes_label_and_stops(self):
        sched = one_event_schedule([ev(1, S1, START), ev(2, S1, "2026-12-07T09:30:00")])
        clock = FakeClock(F.epoch_of(START) - 60)
        rows = F.run_schedule(sched, "x", S1, fake_io(clock, status=("aborted", -2)),
                              self.labels(), self.tmp, "server1")
        self.assertEqual([(r["id"], r["status"]) for r in rows], [("dev-test-001", "aborted")])

    def test_unsafe_event_is_skipped(self):
        sched = one_event_schedule([ev(1, S1, START, ft="memory")])
        clock, executed = FakeClock(F.epoch_of(START) - 60), []
        io = fake_io(clock, executed, mem={"total": 2 * GIB, "available": 500 * 2**20})
        self.assertEqual(F.run_schedule(sched, "x", S1, io, self.labels(), self.tmp, "server1"), [])
        self.assertEqual(executed, [])

    def test_dry_run_executes_nothing(self):
        clock, executed = FakeClock(F.epoch_of(START)), []
        row = F.dry_run(S1, fake_io(clock, executed), self.labels(), self.tmp, "server1")
        self.assertEqual(executed, [])
        self.assertTrue(row["dry_run"])
        self.assertEqual(row["server_id"], F.DEFAULT_SERVERS[S1])
        self.assertEqual(self.read(self.labels()), [row])


class TestCommandsAndSafety(unittest.TestCase):
    MEM: ClassVar[dict] = {"total": 2000 * 2**20, "available": 1500 * 2**20}

    def acts(self, ft, it="high", kind="fault"):
        e = {"kind": kind, "fault_type": ft, "intensity": it, "duration_s": 240}
        return [" ".join(a) for a in F.build_actions(e, self.MEM["total"], "/tmp/w")]

    def test_commands_per_type(self):
        self.assertEqual(self.acts("cpu", "low"), ["stress-ng --cpu 2 --cpu-load 40 --timeout 240s"])
        self.assertEqual(self.acts("cpu"), ["stress-ng --cpu 2 --cpu-load 90 --timeout 240s"])
        self.assertEqual(self.acts("memory", "low"), ["stress-ng --vm 1 --vm-bytes 200M --vm-hang 0 --timeout 240s"])
        self.assertEqual(self.acts("memory"), ["stress-ng --vm 1 --vm-bytes 400M --vm-hang 0 --timeout 240s"])
        self.assertIn("_worker ramp --bytes 209715200 --duration 240", self.acts("memory_ramp", "low")[0])
        self.assertIn("_worker ramp --bytes 419430400 --duration 240", self.acts("memory_ramp")[0])
        self.assertIn("_worker disk --mbps 40 --duration 240", self.acts("disk")[0])
        self.assertIn("_worker net --mbps 1 --duration 240", self.acts("network", "low")[0])
        low, high = self.acts("combined", "low"), self.acts("combined")
        self.assertEqual(len(low), 3)
        self.assertEqual(low[0], "stress-ng --cpu 2 --cpu-load 50 --timeout 240s")
        self.assertEqual(low[1], "stress-ng --vm 1 --vm-bytes 200M --vm-hang 0 --timeout 240s")
        self.assertIn("_worker net --mbps 5 --duration 240", low[2])
        self.assertEqual(len(high), 3)
        self.assertEqual(high[0], "stress-ng --cpu 2 --cpu-load 70 --timeout 240s")
        self.assertEqual(high[1], "stress-ng --vm 1 --vm-bytes 300M --vm-hang 0 --timeout 240s")
        self.assertIn("_worker net --mbps 10 --duration 240", high[2])
        self.assertIn("_worker benign --type benign_copy --duration 240 --dir",
                      self.acts("benign_copy", None, "benign_busy")[0])
        old = {"kind": "benign_busy", "fault_type": "benign_copy", "intensity": None, "duration_s": None}
        (once,) = F.build_actions(old, self.MEM["total"], "/tmp/w")  # dev parts 1-3: run once
        self.assertNotIn("--duration", once)

    def test_safety_checks(self):
        e = {"kind": "fault", "fault_type": "memory_ramp", "intensity": "high", "duration_s": 240}
        self.assertIsNone(F.safety_problem(e, self.MEM, 10 * GIB))
        self.assertIn("memory", F.safety_problem(e, {"total": 2000 * 2**20, "available": 550 * 2**20}, 10 * GIB))
        d = {"kind": "fault", "fault_type": "disk", "intensity": "low", "duration_s": 240}
        self.assertIn("disk", F.safety_problem(d, self.MEM, GIB))
        self.assertIn("exceeds", F.safety_problem(dict(d, duration_s=601), self.MEM, 10 * GIB))

    def test_disk_events_need_2_gib_free_on_the_vm(self):
        for it in ("low", "high"):
            d = {"kind": "fault", "fault_type": "disk", "intensity": it, "duration_s": 240}
            self.assertIn("disk", F.safety_problem(d, self.MEM, 2 * GIB - 1))
            self.assertIsNone(F.safety_problem(d, self.MEM, 2 * GIB))

    def test_memory_high_on_vm3(self):
        """VM3 (1915 MiB): 20 % (383 MiB) is refused at 524 MiB available, allowed at 767 MiB."""
        e = {"kind": "fault", "fault_type": "memory", "intensity": "high", "duration_s": 240}
        total = 1915 * 2**20
        self.assertIn("memory", F.safety_problem(e, {"total": total, "available": 524 * 2**20}, 10 * GIB))
        self.assertIsNone(F.safety_problem(e, {"total": total, "available": 767 * 2**20}, 10 * GIB))


def row(id_, server, start, end, kind="fault", **kw):
    off = 1.5
    r = {"schema": 1, "id": id_, "split": "dev", "server_id": F.DEFAULT_SERVERS[server], "server_name": server,
         "kind": kind, "fault_type": None if kind == "normal" else "cpu", "intensity": "high",
         "start_vm_utc": F.iso(F.epoch_of(start) - off), "start_offset_s": off, "start_offset_err_s": 0.01,
         "start_api_utc": F.iso(F.epoch_of(start)), "end_vm_utc": F.iso(F.epoch_of(end) - off),
         "end_offset_s": off, "end_offset_err_s": 0.01, "end_api_utc": F.iso(F.epoch_of(end)),
         "status": "completed", "dry_run": False}
    r.update(kw)
    return r


class TestValidate(unittest.TestCase):
    def test_good_rows_pass(self):
        rows = [row("a", S1, "2026-12-07T09:00:00", "2026-12-07T09:04:00"),
                row("b", S2, "2026-12-07T09:15:00", "2026-12-07T09:19:00"),
                row("n", S3, "2026-12-07T22:00:00", "2026-12-08T06:00:00", kind="normal")]
        self.assertEqual(F.validate_rows(rows, T0), [])

    def test_bad_rows_are_reported(self):
        cases = {
            "before T0": [row("a", S1, "2026-12-05T19:00:00", "2026-12-05T19:04:00")],
            "overlap": [row("a", S1, "2026-12-07T09:00:00", "2026-12-07T09:04:00"),
                        row("b", S2, "2026-12-07T09:03:00", "2026-12-07T09:07:00")],
            "cooldown": [row("a", S1, "2026-12-07T09:00:00", "2026-12-07T09:04:00"),
                         row("n", S2, "2026-12-07T09:10:00", "2026-12-07T12:00:00", kind="normal")],
            "wrong type": [row("a", S1, "2026-12-07T09:00:00", "2026-12-07T09:04:00", start_offset_s="1.5")],
            "dry run": [row("a", S1, "2026-12-07T09:00:00", "2026-12-07T09:04:00", dry_run=True)],
            "api time": [row("a", S1, "2026-12-07T09:00:00", "2026-12-07T09:04:00", start_offset_s=9.0)],
            "duplicate": [row("a", S1, "2026-12-07T09:00:00", "2026-12-07T09:04:00"),
                          row("a", S1, "2026-12-07T10:00:00", "2026-12-07T10:04:00")],
        }
        for name, rows in cases.items():
            self.assertTrue(F.validate_rows(rows, T0), name)


class TestWorkers(TempDir):
    def test_memory_ramp_rises_to_target(self):
        t = [0.0]
        held = F.worker_ramp(80 * 2**20, 10, now=lambda: t[0], sleep=lambda s: t.__setitem__(0, t[0] + s))
        self.assertGreaterEqual(held, 72 * 2**20)
        self.assertLessEqual(held, 80 * 2**20)

    def test_disk_writer_is_throttled_and_cleans_up(self):
        written = F.worker_disk(2, 1.5, self.tmp)
        self.assertEqual(written, 4 * F.MB)  # 2 MB in each of 2 one-second ticks
        self.assertEqual(os.listdir(self.tmp), [])

    def test_disk_writer_overwrites_in_place(self):
        """Writing more than max_bytes must not grow the file past max_bytes (no fresh blocks)."""
        from unittest import mock
        with mock.patch.object(F.os, "remove"):  # keep the file so its final size can be checked
            written = F.worker_disk(2, 2.5, self.tmp, max_bytes=3 * F.MB)
        (name,) = os.listdir(self.tmp)
        self.assertEqual(written, 6 * F.MB)  # 2 MB in each of 3 ticks
        self.assertEqual(os.path.getsize(os.path.join(self.tmp, name)), 3 * F.MB)

    def tiny_tree(self):
        tree = os.path.join(self.tmp, "src")
        os.makedirs(os.path.join(tree, "pkg"))
        with open(os.path.join(tree, "pkg", "ok.py"), "w") as f:
            f.write("x = 1\n")
        with open(os.path.join(tree, "pkg", "bad.py"), "w") as f:
            f.write("def (:\n")  # invalid on purpose, like some stdlib test data
        return tree

    def test_benign_repeats_until_the_duration_is_up(self):
        work, tree = os.path.join(self.tmp, "work"), self.tiny_tree()
        for kind in F.BENIGN_TYPES:
            clock = itertools.count(0, 10)  # every now() call moves 10 s on
            reps = F.worker_benign(kind, work, 25, now=lambda c=clock: next(c), copy_mb=2, tree=tree)
            self.assertEqual(reps, 3, kind)  # finished at 10, 20 and 30 s: stops once 25 s have passed
            self.assertEqual(os.listdir(work), [])  # cleaned up
        self.assertEqual(F.worker_benign("benign_copy", work, None, copy_mb=2), 1)  # no duration: once
        with self.assertRaises(F.ConfigError):
            F.worker_benign("benign_unknown", work, 10)

    def test_benign_repeats_overwrite_in_place(self):
        """A repeat must reuse the file's disk blocks: no truncation, same file."""
        path = os.path.join(self.tmp, "copy.bin")
        with F._overwrite(path) as f:
            f.write(b"a" * 3 * F.MB)
        ino = os.stat(path).st_ino
        with F._overwrite(path) as f:
            f.write(b"b" * F.MB)
        self.assertEqual(os.path.getsize(path), 3 * F.MB)
        self.assertEqual(os.stat(path).st_ino, ino)
        with open(path, "rb") as f:
            self.assertEqual((f.read(1), f.read()[-1:]), (b"b", b"a"))

    def test_network_sender_is_throttled(self):
        sent = F.worker_net(1, 1.0)
        self.assertGreaterEqual(sent, F.MB)
        self.assertLess(sent, 2 * F.MB)


if __name__ == "__main__":
    unittest.main()
