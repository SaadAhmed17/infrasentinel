#!/usr/bin/env python3
"""
Stage 2 fault-injection and labelling tool (M1).

Runs on the monitored VMs (Python 3.10+ standard library only, no database
access) and on the laptop (plan / validate). See eval/PROTOCOL.md.

Subcommands
  plan      laptop: build a seeded, staggered schedule (one VM stressed at a time)
  clock     VM: measure VM clock vs API clock (HTTP Date header) and print it
  dryrun    VM: preflight checks + one fake event (no load) -> labels/dryrun.jsonl
  run       VM: execute this VM's events from a schedule, one JSONL label per event
  normal    VM: record a quiet "normal" period as a label
  validate  laptop: check label files (schema, after T0, no overlaps)

Clock method: GET <API_URL>/health (404 is fine, the route is excluded from API
request logging). Each probe bounds the offset (API - VM) to
[Date - t_recv, Date + 1 - t_send]; 12 probes timed by bisection (each lands
on the estimated second boundary) narrow it to about one round trip. The bound is stored with every label.
"""

from __future__ import annotations

import argparse
import compileall
import hashlib
import json
import math
import os
import random
import re
import shutil
import signal
import socket
import subprocess
import sys
import sysconfig
import tarfile
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.request
import warnings
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

SCHEMA_VERSION = 1
HERE = os.path.dirname(os.path.abspath(__file__))

# Monitored VMs: name used on the command line -> Server.id in the database.
DEFAULT_SERVERS = {
    "InfraServer01": "7a46cf07-104b-41c3-b7e0-9039a899c63f",
    "InfraServer02": "1015919d-0c86-43e5-944c-017522a1d4f8",
    "InfraServer03": "b7a48c13-f663-49d9-b37b-4fb3e817eb1f",
}

FAULT_TYPES = ["cpu", "memory", "memory_ramp", "disk", "network", "combined"]
INTENSITIES = ["low", "high"]
BENIGN_TYPES = ["benign_copy", "benign_archive", "benign_compile"]
KINDS = ["fault", "benign_busy", "normal"]
STATUSES = ["completed", "aborted", "timeout", "failed", "stopped_early"]

# Intensity catalogue (approved M1 design). MB = 1,000,000 bytes, like the agent's rates.
INTENSITY = {
    "cpu": {"low": {"cpu_load": 40}, "high": {"cpu_load": 90}},
    "memory": {"low": {"mem_frac": 0.10}, "high": {"mem_frac": 0.20}},
    "memory_ramp": {"low": {"mem_frac": 0.10}, "high": {"mem_frac": 0.20}},
    "disk": {"low": {"disk_mbps": 5}, "high": {"disk_mbps": 40}},
    "network": {"low": {"net_mbps": 1}, "high": {"net_mbps": 20}},
    "combined": {"low": {"cpu_load": 50, "mem_frac": 0.10, "net_mbps": 5},
                 "high": {"cpu_load": 70, "mem_frac": 0.15, "net_mbps": 10}},
}

SLOT_MINUTES = 15
MIN_FAULT_S, MAX_FAULT_S = 180, 300
MAX_EVENT_S = 600                  # nothing runs longer than this
COOLDOWN_MIN_S = 600               # at least 10 min of quiet after every event
LATE_GRACE_S = 60                  # a slot started more than this ago is skipped
PRE_START_MEASURE_S = 20           # re-measure the clock this long before a slot
PROBES, MAX_OFFSET_ERR_S = 12, 1.0
MEM_FLOOR_BYTES = 200 * 1024 * 1024
DISK_MIN_FREE_BYTES = 2 * 1024 ** 3
DISK_FILE_MAX_BYTES = 512 * 1_000_000  # disk fault file is overwritten in place, never larger
BENIGN_COPY_MB = 500                   # benign_copy: one 500 MB file copied (in place on repeats)
MB = 1_000_000
DEFAULT_WORKDIR = os.path.expanduser("~/infrasentinel-eval")


class ClockError(RuntimeError):
    pass


class ConfigError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# Time helpers: all label times are naive UTC strings, like Metric.timestamp
# ---------------------------------------------------------------------------
def iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).replace(tzinfo=None).isoformat(timespec="milliseconds")


def epoch_of(s: str) -> float:
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def sha256_file(path: str) -> str:
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


# ---------------------------------------------------------------------------
# Clock: VM time vs API time from the HTTP Date header
# ---------------------------------------------------------------------------
@dataclass
class Offset:
    offset_s: float   # API clock minus VM clock
    err_s: float      # half-width of the guaranteed interval
    probes: int
    rtt_min_s: float


def http_date_probe(api_url: str, now: Callable[[], float] = time.time, timeout: float = 5.0):
    """One probe: (t_send, server_date_epoch, t_recv). A 404 is fine; only the Date header matters."""
    url = api_url.rstrip("/") + "/health"
    t_send = now()
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            date = resp.headers.get("Date")
    except urllib.error.HTTPError as e:
        date = e.headers.get("Date")
    except (urllib.error.URLError, OSError) as e:
        raise ClockError(f"API not reachable at {url}: {e}") from e
    t_recv = now()
    if not date:
        raise ClockError("API response has no Date header")
    return t_send, parsedate_to_datetime(date).timestamp(), t_recv


def offset_from_probes(samples) -> Offset:
    """Intersect the per-probe intervals [D - t_recv, D + 1 - t_send]."""
    lo = max(d - t_recv for t_send, d, t_recv in samples)
    hi = min(d + 1.0 - t_send for t_send, d, t_recv in samples)
    if lo > hi:
        raise ClockError("clock probes disagree (a clock jumped during measurement); retry")
    rtt = min(t_recv - t_send for t_send, _, t_recv in samples)
    return Offset((lo + hi) / 2, (hi - lo) / 2, len(samples), rtt)


def measure_offset(probe: Callable[[], tuple], sleep: Callable[[float], None] = time.sleep,
                   now: Callable[[], float] = time.time, n: int = PROBES) -> Offset:
    """
    Bisection: each probe after the first is timed to reach the server exactly when
    the current best estimate says the server's clock ticks over to a new second.
    Whichever second the Date header then shows halves the uncertainty, so 12
    probes narrow +/-0.5 s down to about one round trip.
    """
    samples = [probe()]
    for _ in range(n - 1):
        mid = offset_from_probes(samples).offset_s
        half_rtt = (samples[-1][2] - samples[-1][0]) / 2
        earliest = now() + 0.05
        boundary = math.ceil(earliest + half_rtt + mid)        # next whole second, server time
        sleep(max(0.0, boundary - half_rtt - mid - now()))     # send so it arrives right then
        samples.append(probe())
    off = offset_from_probes(samples)
    if off.err_s > MAX_OFFSET_ERR_S:
        raise ClockError(f"clock offset bound +/-{off.err_s:.3f} s is wider than {MAX_OFFSET_ERR_S} s")
    return off


# ---------------------------------------------------------------------------
# VM identity: --server InfraServer0N must match --env-file .env.serverN
# ---------------------------------------------------------------------------
def server_number(server: str) -> int:
    m = re.fullmatch(r"InfraServer0*(\d+)", server)
    if not m or server not in DEFAULT_SERVERS:
        raise ConfigError(f"unknown server {server!r}; expected one of {sorted(DEFAULT_SERVERS)}")
    return int(m.group(1))


def check_server_matches_env(server: str, env_file: str) -> int:
    n = server_number(server)
    m = re.fullmatch(r"\.env\.server(\d+)", os.path.basename(env_file))
    if not m:
        raise ConfigError(f"env file {env_file!r} is not named .env.serverN")
    if int(m.group(1)) != n:
        raise ConfigError(f"--server {server} does not match env file {os.path.basename(env_file)} "
                          f"(expected .env.server{n}); refusing to start")
    return n


def read_api_url(env_file: str) -> str:
    """Read ONLY API_URL from the agent's env file (API_KEY is never read)."""
    with open(env_file, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line.startswith("API_URL="):
                value = line.split("=", 1)[1].strip().strip('"').strip("'")
                if value:
                    return value
    raise ConfigError(f"API_URL not found in {env_file}")


# ---------------------------------------------------------------------------
# Plan: seeded, staggered schedule
# ---------------------------------------------------------------------------
def load_t0(artifacts_dir: str, server_ids) -> dict[str, str]:
    """T0 = data_end of each frozen model (docs/DEVELOPMENT_PLAN.md, Stage 2)."""
    out = {}
    for sid in server_ids:
        with open(os.path.join(artifacts_dir, sid, "config.json")) as f:
            out[sid] = json.load(f)["data"]["data_end"].replace(" ", "T")
    return out


def build_events(seed: int, servers: list[str], repeats: int = 1, benign_per_server: int = 2) -> list[dict]:
    """Every server gets every fault type x intensity (x repeats) plus benign-busy slots.
    Slots rotate between servers so the same VM is never stressed twice in a row."""
    rng = random.Random(seed)
    queues = {}
    for s in sorted(servers):
        q = [{"server": s, "kind": "fault", "fault_type": ft, "intensity": it,
              "duration_s": rng.randint(MIN_FAULT_S, MAX_FAULT_S)}
             for _ in range(repeats) for ft in FAULT_TYPES for it in INTENSITIES]
        q += [{"server": s, "kind": "benign_busy", "fault_type": bt, "intensity": None, "duration_s": None}
              for bt in rng.sample(BENIGN_TYPES, benign_per_server)]
        rng.shuffle(q)
        queues[s] = q
    events: list[dict] = []
    while any(queues.values()):
        order = [s for s in sorted(queues) if queues[s]]
        rng.shuffle(order)
        if events and len(order) > 1 and order[0] == events[-1]["server"]:
            order[0], order[1] = order[1], order[0]
        for s in order:
            events.append(queues[s].pop())
    return events


def order_without_repeats(events: list[dict], rng: random.Random, prev: str | None = None) -> list[dict]:
    """Always take the VM with the most events left that is not the previous slot's VM (ties broken
    by rng). This never stresses the same VM twice in a row whenever such an order exists."""
    queues: dict[str, list[dict]] = {}
    for ev in sorted(events, key=lambda e: e["n"]):
        queues.setdefault(ev["server"], []).append(ev)
    out = []
    while any(queues.values()):
        cands = [s for s in sorted(queues) if queues[s] and s != prev]
        if not cands:
            raise ConfigError(f"cannot order these events without stressing {prev} twice in a row")
        most = max(len(queues[s]) for s in cands)
        prev = rng.choice([s for s in cands if len(queues[s]) == most])
        out.append(queues[prev].pop(0))
    return out


def make_schedule(split: str, seed: int, start_utc: str, t0: dict[str, str], servers: dict[str, str],
                  repeats: int = 1, benign_per_server: int = 2, parts: int = 1, part: int = 1,
                  slot_minutes: int = SLOT_MINUTES, extra: list[str] | None = None,
                  only: list[str] | None = None, last: list[str] | None = None, name: str | None = None,
                  redo_benign: bool = False) -> dict:
    """extra: ids of events from another part (e.g. a slot that was skipped) to repeat at the end of this one.
    only / last / name: a make-up part holding just the events in `only` (those in `last` at the end),
    named <split>-s<seed>-<name>. Events keep their ids and are marked rescheduled.
    redo_benign + name: a part that repeats every benign slot (same VM and type) with a 180-300 s
    duration. These are new events, <split>-s<seed>-<name>-NN, each naming the short one it supersedes."""
    if split not in ("dev", "test"):
        raise ConfigError("split must be dev or test")
    if not 1 <= part <= parts:
        raise ConfigError("--part must be between 1 and --parts")
    if slot_minutes * 60 < MAX_FAULT_S + COOLDOWN_MIN_S:
        raise ConfigError("slot too short for the longest fault plus the 10 min cooldown")
    start = epoch_of(start_utc)
    latest_t0 = max(epoch_of(v) for v in t0.values())
    if start <= latest_t0:
        raise ConfigError(f"start {start_utc} is not after T0 ({iso(latest_t0)}); refusing to schedule")
    events = build_events(seed, list(servers), repeats, benign_per_server)
    for i, ev in enumerate(events, 1):
        ev["n"] = i
        ev["id"] = f"{split}-s{seed}-{i:03d}"
    by_id = {ev["id"]: ev for ev in events}
    if redo_benign:
        if parts != 1 or extra or only:
            raise ConfigError("--redo-benign cannot be combined with --parts, --extra or --only")
        if not name:
            raise ConfigError("--redo-benign needs --name (e.g. b1)")
        rng = random.Random(f"{seed}-{name}")  # own stream: the base schedule must not change
        redo = [{"n": k, "id": f"{split}-s{seed}-{name}-{k:02d}", "server": ev["server"], "kind": "benign_busy",
                 "fault_type": ev["fault_type"], "intensity": None,
                 "duration_s": rng.randint(MIN_FAULT_S, MAX_FAULT_S), "supersedes": ev["id"]}
                for k, ev in enumerate((e for e in events if e["kind"] == "benign_busy"), 1)]
        return _timed_schedule(split, seed, start, t0, servers, repeats, benign_per_server, slot_minutes,
                               order_without_repeats(redo, rng), f"{split}-s{seed}-{name}",
                               parts=1, part=1, extra=[], redo_benign=True)
    if only:
        last = last or []
        if parts != 1 or extra:
            raise ConfigError("--only cannot be combined with --parts or --extra")
        if not name:
            raise ConfigError("--only needs --name (e.g. p3)")
        if len(set(only)) != len(only) or len(set(last)) != len(last):
            raise ConfigError("--only / --last list an event twice")
        unknown = [i for i in only if i not in by_id]
        if unknown:
            raise ConfigError(f"events not in this schedule: {unknown}")
        if not set(last) <= set(only):
            raise ConfigError(f"--last events must also be in --only: {sorted(set(last) - set(only))}")
        rng = random.Random(seed)
        head = order_without_repeats([by_id[i] for i in only if i not in last], rng)
        tail = order_without_repeats([by_id[i] for i in last], rng, prev=head[-1]["server"] if head else None)
        return _timed_schedule(split, seed, start, t0, servers, repeats, benign_per_server, slot_minutes,
                               [dict(ev, rescheduled=True) for ev in head + tail], f"{split}-s{seed}-{name}",
                               parts=1, part=1, extra=[], only=list(only), last=list(last))
    size = -(-len(events) // parts)
    chosen = events[(part - 1) * size: part * size]
    for eid in extra or []:
        if eid not in by_id:
            raise ConfigError(f"extra event {eid} is not in this schedule")
        if any(ev["id"] == eid for ev in chosen):
            raise ConfigError(f"extra event {eid} is already in part {part}")
        if chosen and chosen[-1]["server"] == by_id[eid]["server"]:
            raise ConfigError(f"extra event {eid} would stress {by_id[eid]['server']} twice in a row")
        chosen.append(dict(by_id[eid], rescheduled=True))
    sid = f"{split}-s{seed}" + (f"-p{part}of{parts}" if parts > 1 else "")
    return _timed_schedule(split, seed, start, t0, servers, repeats, benign_per_server, slot_minutes,
                           chosen, sid, parts=parts, part=part, extra=list(extra or []))


def _timed_schedule(split, seed, start, t0, servers, repeats, benign_per_server, slot_minutes, chosen, sid,
                    **fields) -> dict:
    """Give the chosen events back-to-back slots from start and wrap them in a schedule."""
    for k, ev in enumerate(chosen):
        s = start + k * slot_minutes * 60
        ev["slot_start_utc"] = iso(s)
        ev["slot_end_utc"] = iso(s + slot_minutes * 60)
    return {"schema": SCHEMA_VERSION, "schedule_id": sid, "split": split, "seed": seed,
            "repeats": repeats, "benign_per_server": benign_per_server, "parts": fields.pop("parts"),
            "part": fields.pop("part"), "slot_minutes": slot_minutes, "start_utc": iso(start), **fields,
            "servers": dict(servers), "t0": dict(t0), "events": chosen}


# ---------------------------------------------------------------------------
# What an event runs, and whether it is safe
# ---------------------------------------------------------------------------
def read_meminfo() -> dict[str, int]:
    out = {}
    with open("/proc/meminfo") as f:
        for line in f:
            k, v = line.split(":", 1)
            out[k] = int(v.split()[0]) * 1024
    return {"total": out["MemTotal"], "available": out["MemAvailable"]}


def disk_free(path: str) -> int:
    os.makedirs(path, exist_ok=True)
    return shutil.disk_usage(path).free


def event_params(ev: dict) -> dict:
    return INTENSITY[ev["fault_type"]][ev["intensity"]] if ev["kind"] == "fault" else {}


def build_actions(ev: dict, mem_total: int, workdir: str) -> list[list[str]]:
    """Commands (argv lists) started together for one event."""
    py, me = sys.executable or "python3", os.path.abspath(__file__)
    if ev["kind"] == "benign_busy":
        dur = ["--duration", str(ev["duration_s"])] if ev.get("duration_s") else []  # old parts: run once
        return [[py, me, "_worker", "benign", "--type", ev["fault_type"], *dur, "--dir", workdir]]
    p, d = event_params(ev), str(ev["duration_s"])
    ft = ev["fault_type"]
    acts = []
    if "cpu_load" in p:
        acts.append(["stress-ng", "--cpu", "2", "--cpu-load", str(p["cpu_load"]), "--timeout", f"{d}s"])
    if "mem_frac" in p:
        nbytes = int(p["mem_frac"] * mem_total)
        if ft == "memory_ramp":
            acts.append([py, me, "_worker", "ramp", "--bytes", str(nbytes), "--duration", d])
        else:
            acts.append(["stress-ng", "--vm", "1", "--vm-bytes", f"{nbytes // (1024 * 1024)}M",
                         "--vm-hang", "0", "--timeout", f"{d}s"])
    if "disk_mbps" in p:
        acts.append([py, me, "_worker", "disk", "--mbps", str(p["disk_mbps"]), "--duration", d, "--dir", workdir])
    if "net_mbps" in p:
        acts.append([py, me, "_worker", "net", "--mbps", str(p["net_mbps"]), "--duration", d])
    return acts


def safety_problem(ev: dict, mem: dict[str, int], free_bytes: int) -> str | None:
    """Reason to refuse an event, or None if it is safe to run."""
    dur = ev.get("duration_s")
    if dur is not None and dur > MAX_EVENT_S:
        return f"duration {dur}s exceeds {MAX_EVENT_S}s"
    p = event_params(ev)
    if "mem_frac" in p:
        need = int(p["mem_frac"] * mem["total"])
        if mem["available"] - need < MEM_FLOOR_BYTES:
            return (f"memory: needs {need / 2**20:.0f} MiB but only {mem['available'] / 2**20:.0f} MiB "
                    f"available (must leave {MEM_FLOOR_BYTES / 2**20:.0f} MiB)")
    if ("disk_mbps" in p or ev["kind"] == "benign_busy") and free_bytes < DISK_MIN_FREE_BYTES:
        return f"disk: only {free_bytes / 2**30:.1f} GiB free, need {DISK_MIN_FREE_BYTES / 2**30:.0f} GiB"
    return None


def execute(argvs: list[list[str]], timeout_s: float, log_path: str) -> tuple[str, int]:
    """Start all commands, wait for them, kill everything on Ctrl+C or timeout."""
    procs = []
    with open(log_path, "ab") as errlog:
        try:
            for a in argvs:
                procs.append(subprocess.Popen(a, stdout=subprocess.DEVNULL, stderr=errlog,
                                              start_new_session=True))
            deadline = time.time() + timeout_s
            while any(p.poll() is None for p in procs):
                if time.time() > deadline:
                    _kill_all(procs)
                    return "timeout", -1
                time.sleep(0.5)
        except KeyboardInterrupt:
            _kill_all(procs)
            return "aborted", -2
        except OSError as e:
            _kill_all(procs)
            errlog.write(f"failed to start: {e}\n".encode())
            return "failed", -3
    codes = [p.returncode for p in procs]
    return ("completed" if all(c == 0 for c in codes) else "failed"), max(codes, key=abs)


def _kill_all(procs):
    for sig in (signal.SIGTERM, getattr(signal, "SIGKILL", signal.SIGTERM)):
        for p in procs:
            if p.poll() is None:
                try:
                    os.killpg(p.pid, sig)
                except (AttributeError, ProcessLookupError, PermissionError):
                    p.send_signal(sig)
        end = time.time() + 5
        while time.time() < end and any(p.poll() is None for p in procs):
            time.sleep(0.2)


# ---------------------------------------------------------------------------
# Running events and writing labels
# ---------------------------------------------------------------------------
@dataclass
class Io:
    """Everything that touches the outside world, so tests can replace it."""
    now: Callable[[], float] = time.time
    sleep: Callable[[float], None] = time.sleep
    probe: Callable[[], tuple] | None = None
    execute: Callable[[list, float, str], tuple] = execute
    meminfo: Callable[[], dict] = read_meminfo
    disk_free: Callable[[str], int] = disk_free
    lines: list = field(default_factory=list)
    log_file: str | None = None

    def log(self, msg: str):
        line = f"[{iso(self.now())} VM-UTC] {msg}"
        print(line, flush=True)
        self.lines.append(line)
        if self.log_file:
            with open(self.log_file, "a", encoding="utf-8") as f:
                f.write(line + "\n")

    def measure(self) -> Offset:
        return measure_offset(self.probe, self.sleep, self.now)


def append_label(path: str, row: dict):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")
        f.flush()
        os.fsync(f.fileno())


def label_row(ev: dict, *, label_id: str, split: str, server: str, server_id: str, hostname: str,
              command: str | None, start_vm: float, start_off: Offset, end_vm: float, end_off: Offset,
              status: str, exit_code: int | None, dry_run: bool, schedule_id: str | None = None,
              schedule_sha: str | None = None) -> dict:
    return {
        "schema": SCHEMA_VERSION, "id": label_id, "split": split,
        "schedule_id": schedule_id, "schedule_sha256": schedule_sha,
        "script_sha256": sha256_file(os.path.abspath(__file__)),
        "server_id": server_id, "server_name": server, "hostname": hostname,
        "kind": ev["kind"], "fault_type": ev.get("fault_type"), "intensity": ev.get("intensity"),
        "command": command, "planned_duration_s": ev.get("duration_s"),
        "start_vm_utc": iso(start_vm), "start_offset_s": round(start_off.offset_s, 4),
        "start_offset_err_s": round(start_off.err_s, 4), "start_api_utc": iso(start_vm + start_off.offset_s),
        "end_vm_utc": iso(end_vm), "end_offset_s": round(end_off.offset_s, 4),
        "end_offset_err_s": round(end_off.err_s, 4), "end_api_utc": iso(end_vm + end_off.offset_s),
        "status": status, "exit_code": exit_code, "dry_run": dry_run,
        **({"supersedes": ev["supersedes"]} if ev.get("supersedes") else {}),
    }


def run_schedule(schedule: dict, schedule_sha: str, server: str, io: Io, labels_path: str,
                 workdir: str, hostname: str) -> list[dict]:
    sid = schedule["servers"][server]
    t0 = epoch_of(schedule["t0"][sid])
    mine = sorted((e for e in schedule["events"] if e["server"] == server), key=lambda e: e["slot_start_utc"])
    io.log(f"schedule {schedule['schedule_id']}: {len(mine)} events for {server}; T0 {schedule['t0'][sid]}")
    rows = []
    off = io.measure()
    io.log(f"clock offset API-VM {off.offset_s:+.3f} s (+/-{off.err_s:.3f})")
    for ev in mine:
        start = epoch_of(ev["slot_start_utc"])
        try:
            while io.now() + off.offset_s < start - PRE_START_MEASURE_S:
                io.sleep(min(60.0, start - PRE_START_MEASURE_S - (io.now() + off.offset_s)))
        except KeyboardInterrupt:
            io.log("stopped while waiting; no event was running")
            return rows
        off = io.measure()
        api_now = io.now() + off.offset_s
        if api_now > start + LATE_GRACE_S:
            io.log(f"SKIP {ev['id']}: slot started {api_now - start:.0f}s ago (late); no label written")
            continue
        if start <= t0 or api_now <= t0:
            io.log(f"SKIP {ev['id']}: not after T0; no label written")
            continue
        if start > api_now:
            io.sleep(start - api_now)
        problem = safety_problem(ev, io.meminfo(), io.disk_free(workdir))
        if problem:
            io.log(f"SKIP {ev['id']}: unsafe ({problem}); no label written")
            continue
        acts = build_actions(ev, io.meminfo()["total"], workdir)
        command = " + ".join(" ".join(a) for a in acts)
        start_vm = io.now()
        io.log(f"START {ev['id']} {ev['kind']} {ev['fault_type']} {ev['intensity'] or ''}: {command}")
        timeout = (ev["duration_s"] + 30) if ev["duration_s"] else MAX_EVENT_S
        status, code = io.execute(acts, timeout, os.path.join(workdir, "logs", "commands.err"))
        end_vm = io.now()
        end_off = io.measure()
        row = label_row(ev, label_id=ev["id"], split=schedule["split"], server=server, server_id=sid,
                        hostname=hostname, command=command, start_vm=start_vm, start_off=off,
                        end_vm=end_vm, end_off=end_off, status=status, exit_code=code, dry_run=False,
                        schedule_id=schedule["schedule_id"], schedule_sha=schedule_sha)
        append_label(labels_path, row)
        rows.append(row)
        io.log(f"END   {ev['id']} status={status} ({end_vm - start_vm:.0f}s); label written")
        off = end_off
        if status == "aborted":
            io.log("aborted by user; stopping the run")
            break
    io.log(f"done: {len(rows)} labels written to {labels_path}")
    return rows


def record_normal(schedule: dict, server: str, hours: float, io: Io, labels_path: str, hostname: str) -> dict:
    sid = schedule["servers"][server]
    t0 = epoch_of(schedule["t0"][sid])
    start_off = io.measure()
    start_vm = io.now()
    if start_vm + start_off.offset_s <= t0:
        raise ConfigError("normal period would start before T0; refusing")
    io.log(f"NORMAL period started for {server} ({hours} h); keep every VM quiet. Ctrl+C ends it early.")
    status, end_at = "completed", start_vm + hours * 3600
    try:
        while io.now() < end_at:
            io.sleep(min(60.0, end_at - io.now()))
    except KeyboardInterrupt:
        status = "stopped_early"
    end_vm = io.now()
    end_off = io.measure()
    ev = {"kind": "normal", "fault_type": None, "intensity": None, "duration_s": int(hours * 3600)}
    row = label_row(ev, label_id=f"{schedule['split']}-normal-{server}-{iso(start_vm)[:16].replace(':', '')}",
                    split=schedule["split"], server=server, server_id=sid, hostname=hostname, command=None,
                    start_vm=start_vm, start_off=start_off, end_vm=end_vm, end_off=end_off, status=status,
                    exit_code=None, dry_run=False, schedule_id=schedule["schedule_id"])
    append_label(labels_path, row)
    io.log(f"NORMAL period ended ({status}); label written to {labels_path}")
    return row


def dry_run(server: str, io: Io, labels_path: str, workdir: str, hostname: str) -> dict:
    """Preflight + one fake event. Runs NO load."""
    n = server_number(server)
    io.log(f"python {sys.version.split()[0]} on {sys.platform}; hostname {hostname}")
    if hostname != f"server{n}":
        io.log(f"WARNING: hostname {hostname!r} is not 'server{n}'")
    sng = shutil.which("stress-ng")
    if sng:
        out = subprocess.run([sng, "--version"], capture_output=True, text=True, check=False).stdout.strip()
        io.log(f"stress-ng: {out}")
    else:
        io.log("WARNING: stress-ng not found (cpu and memory faults need it)")
    mem = io.meminfo()
    io.log(f"memory: total {mem['total'] / 2**20:.0f} MiB, available {mem['available'] / 2**20:.0f} MiB")
    free = io.disk_free(workdir)
    io.log(f"disk free in {workdir}: {free / 2**30:.1f} GiB")
    for ft in FAULT_TYPES:
        for it in INTENSITIES:
            p = safety_problem({"kind": "fault", "fault_type": ft, "intensity": it, "duration_s": 300}, mem, free)
            if p:
                io.log(f"WARNING: {ft}/{it} would be refused right now: {p}")
    if os.path.exists("/proc/net/dev"):
        with open("/proc/net/dev") as f:
            io.log("loopback interface present: " + str(any(line.strip().startswith("lo:") for line in f)))
    offs = []
    for i in range(3):
        o = io.measure()
        offs.append(o)
        io.log(f"clock measurement {i + 1}: API-VM {o.offset_s:+.3f} s (+/-{o.err_s:.3f}), min RTT {o.rtt_min_s * 1000:.1f} ms")
    ev = {"kind": "fault", "fault_type": "cpu", "intensity": "low", "duration_s": 10}
    acts = build_actions(ev, mem["total"], workdir)
    command = " + ".join(" ".join(a) for a in acts)
    start_vm = io.now()
    io.log(f"DRY-RUN event (not executed): {command}")
    io.sleep(10)
    end_vm = io.now()
    end_off = io.measure()
    row = label_row(ev, label_id=f"dryrun-{server}-{iso(start_vm)[:19].replace(':', '')}", split="dryrun",
                    server=server, server_id=DEFAULT_SERVERS[server], hostname=hostname, command=command,
                    start_vm=start_vm, start_off=offs[-1], end_vm=end_vm, end_off=end_off,
                    status="completed", exit_code=None, dry_run=True)
    append_label(labels_path, row)
    io.log(f"label written to {labels_path}:")
    print(json.dumps(row), flush=True)
    return row


# ---------------------------------------------------------------------------
# Validation (laptop)
# ---------------------------------------------------------------------------
REQUIRED = {
    "schema": int, "id": str, "split": str, "server_id": str, "server_name": str, "kind": str,
    "start_vm_utc": str, "start_offset_s": (int, float), "start_offset_err_s": (int, float),
    "start_api_utc": str, "end_vm_utc": str, "end_offset_s": (int, float),
    "end_offset_err_s": (int, float), "end_api_utc": str, "status": str, "dry_run": bool,
}


def validate_rows(rows: list[dict], t0: dict[str, str]) -> list[str]:
    errors, seen = [], set()
    for i, r in enumerate(rows, 1):
        where = f"row {i} ({r.get('id', '?')})"
        bad = [k for k, t in REQUIRED.items() if not isinstance(r.get(k), t)]
        if bad:
            errors.append(f"{where}: missing or wrong type: {bad}")
            continue
        if r["id"] in seen:
            errors.append(f"{where}: duplicate id")
        seen.add(r["id"])
        if r["kind"] not in KINDS:
            errors.append(f"{where}: unknown kind {r['kind']}")
        if r["kind"] != "normal" and (r.get("fault_type") not in FAULT_TYPES + BENIGN_TYPES):
            errors.append(f"{where}: unknown fault_type {r.get('fault_type')}")
        if r["status"] not in STATUSES:
            errors.append(f"{where}: unknown status {r['status']}")
        if r["dry_run"] and r["split"] in ("dev", "test"):
            errors.append(f"{where}: dry-run row in the {r['split']} split")
        for side in ("start", "end"):
            if abs(epoch_of(r[f"{side}_vm_utc"]) + r[f"{side}_offset_s"] - epoch_of(r[f"{side}_api_utc"])) > 0.01:
                errors.append(f"{where}: {side}_api_utc != {side}_vm_utc + offset")
            if r[f"{side}_offset_err_s"] > MAX_OFFSET_ERR_S:
                errors.append(f"{where}: {side} clock bound too wide")
        if epoch_of(r["end_api_utc"]) < epoch_of(r["start_api_utc"]):
            errors.append(f"{where}: ends before it starts")
        if not r["dry_run"]:
            if r["server_id"] not in t0:
                errors.append(f"{where}: no T0 for server {r['server_id']}")
            elif epoch_of(r["start_api_utc"]) <= epoch_of(t0[r["server_id"]]):
                errors.append(f"{where}: starts at or before T0 {t0[r['server_id']]}")
    ok = [r for r in rows if all(isinstance(r.get(k), t) for k, t in REQUIRED.items()) and not r["dry_run"]]
    span = [(epoch_of(r["start_api_utc"]), epoch_of(r["end_api_utc"]), r) for r in ok]
    load = [s for s in span if s[2]["kind"] in ("fault", "benign_busy")]
    for a in range(len(load)):
        for b in range(a + 1, len(load)):
            (s1, e1, r1), (s2, e2, r2) = load[a], load[b]
            if s1 < e2 and s2 < e1:
                errors.append(f"{r1['id']} and {r2['id']} overlap (only one VM may be loaded at a time)")
    for s, e, r in (x for x in span if x[2]["kind"] == "normal"):
        for s2, e2, r2 in load:
            if s < e2 + COOLDOWN_MIN_S and s2 < e:
                errors.append(f"normal period {r['id']} overlaps {r2['id']} or its 10 min cooldown")
    return errors


# ---------------------------------------------------------------------------
# Load workers (started as child processes by execute())
# ---------------------------------------------------------------------------
def _stop_on_sigterm():
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))


def worker_ramp(nbytes: int, duration: float, now=time.monotonic, sleep=time.sleep):
    """Memory rising linearly to nbytes over the first 80% of the event, then held."""
    chunk, held, start = 8 * 1024 * 1024, [], now()
    ramp_s = max(1.0, 0.8 * duration)
    while (elapsed := now() - start) < duration:
        target = nbytes * min(1.0, elapsed / ramp_s)
        while len(held) * chunk + chunk <= target:
            held.append(bytearray(b"\x01") * chunk)  # filled, so the pages are really resident
        sleep(1.0)
    return len(held) * chunk


def worker_disk(mbps: float, duration: float, directory: str, max_bytes: int = DISK_FILE_MAX_BYTES):
    """Write mbps MB every second (fsync'd) to a temp file, then delete it.
    The file never grows past max_bytes: writing wraps to the start and overwrites the same
    blocks. Truncating instead freed the blocks, so new writes kept landing on fresh blocks
    and the VM's growable virtual disk kept growing until the host disk was full (dev part 2)."""
    os.makedirs(directory, exist_ok=True)
    block = os.urandom(MB)
    fd, path = tempfile.mkstemp(prefix="disk-", dir=directory)
    written, start = 0, time.monotonic()
    try:
        with os.fdopen(fd, "wb") as f:
            while time.monotonic() - start < duration:
                tick = time.monotonic()
                for _ in range(int(mbps)):
                    if f.tell() + MB > max_bytes:
                        f.seek(0)
                    f.write(block)
                    written += MB
                f.flush()
                os.fsync(f.fileno())
                time.sleep(max(0.0, 1.0 - (time.monotonic() - tick)))
    finally:
        if os.path.exists(path):
            os.remove(path)
    return written


def worker_net(mbps: float, duration: float):
    """Send mbps MB per second over a loopback TCP connection (counts in networkIn and networkOut)."""
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)

    def sink():
        conn, _ = srv.accept()
        with conn:
            while conn.recv(1 << 16):
                pass

    t = threading.Thread(target=sink, daemon=True)
    t.start()
    cli = socket.create_connection(srv.getsockname())
    piece, sent, start = b"\0" * (1 << 16), 0, time.monotonic()
    try:
        while time.monotonic() - start < duration:
            tick, goal = time.monotonic(), sent + mbps * MB
            while sent < goal:
                cli.sendall(piece)
                sent += len(piece)
            time.sleep(max(0.0, 1.0 - (time.monotonic() - tick)))
    finally:
        cli.close()
        t.join(timeout=5)
        srv.close()
    return sent


def _overwrite(path: str):
    """Open for writing WITHOUT truncating, so a repeat rewrites the same disk blocks instead of
    new ones (new blocks grow the VM's virtual disk on the laptop; see worker_disk)."""
    return os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT, 0o600), "wb")


def _compile_in_memory(tree: str):
    """Byte-compile every .py file in tree without writing .pyc files (CPU only)."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # old stdlib sources raise SyntaxWarning
        for root, _, files in os.walk(tree):
            for name in files:
                if name.endswith(".py"):
                    with open(os.path.join(root, name), "rb") as f:
                        source = f.read()
                    try:
                        compile(source, os.path.join(root, name), "exec", dont_inherit=True)
                    except (SyntaxError, ValueError):
                        pass  # some stdlib test data is invalid on purpose; compileall skips it too


def worker_benign(kind: str, directory: str, duration: float | None = None, now=time.monotonic,
                  copy_mb: int = BENIGN_COPY_MB, tree: str | None = None) -> int:
    """Ordinary busy work that must NOT count as a fault. Without a duration the task runs once
    (the dev parts 1-3 behaviour); with one, it repeats until the time is up. Returns the repeats."""
    if kind not in BENIGN_TYPES:
        raise ConfigError(f"unknown benign type {kind}")
    os.makedirs(directory, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="benign-", dir=directory)
    tree = tree or sysconfig.get_paths()["stdlib"]
    skip = shutil.ignore_patterns("site-packages", "__pycache__")
    start, reps = now(), 0
    try:
        while True:
            if kind == "benign_copy":
                src = os.path.join(tmp, "src.bin")
                if reps == 0:
                    block = os.urandom(MB)
                    with open(src, "wb") as f:
                        f.writelines(block for _ in range(copy_mb))
                with open(src, "rb") as fi, _overwrite(os.path.join(tmp, "copy.bin")) as fo:
                    shutil.copyfileobj(fi, fo, MB)
                    fo.flush()
                    os.fsync(fo.fileno())
            elif kind == "benign_archive":
                with _overwrite(os.path.join(tmp, "stdlib.tgz")) as f, \
                        tarfile.open(fileobj=f, mode="w:gz") as tar:
                    tar.add(tree, arcname="stdlib", filter=lambda ti: None if "site-packages" in ti.name else ti)
            else:  # benign_compile: copy and compile once, then keep compiling in memory
                dst = os.path.join(tmp, "stdlib")
                if reps == 0:
                    shutil.copytree(tree, dst, ignore=skip)
                    compileall.compile_dir(dst, quiet=2, force=True)
                else:
                    _compile_in_memory(dst)
            reps += 1
            if duration is None or now() - start >= duration:
                return reps
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------
def _stop_like_ctrl_c_on_signals(io: Io):
    """SIGTERM / SIGHUP (shutdown, tmux kill-session) stop the run the same way as Ctrl+C:
    the running load is killed, an 'aborted' label is written, and the log says why."""
    def handler(signum, _frame):
        io.log(f"received {signal.Signals(signum).name}; stopping as if Ctrl+C was pressed")
        raise KeyboardInterrupt
    for name in ("SIGTERM", "SIGHUP"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), handler)


def _id_list(text: str) -> list[str]:
    return [s.strip() for s in text.split(",") if s.strip()]


def _report_exit(io: Io | None, msg: str):
    """Exit reasons go to the run log too, not only the terminal (which is lost if the VM restarts)."""
    if io is not None:
        io.log(msg)
    else:
        print(msg, file=sys.stderr)


def _vm_io(args, workdir: str) -> Io:
    check_server_matches_env(args.server, args.env_file)
    api_url = read_api_url(args.env_file)
    os.makedirs(os.path.join(workdir, "logs"), exist_ok=True)
    io = Io(log_file=os.path.join(workdir, "logs", f"{args.cmd}-{args.server}.log"))
    io.probe = lambda: http_date_probe(api_url)
    io.log(f"{args.cmd} for {args.server} using API {api_url}/health for the clock")
    return io


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("plan", help="laptop: build a schedule")
    p.add_argument("--split", required=True, choices=["dev", "test"])
    p.add_argument("--seed", type=int, required=True)
    p.add_argument("--start", required=True, help="first slot, UTC, e.g. 2026-12-07T09:00:00")
    p.add_argument("--repeats", type=int, default=1)
    p.add_argument("--benign", type=int, default=2, help="benign-busy slots per server")
    p.add_argument("--parts", type=int, default=1)
    p.add_argument("--part", type=int, default=1)
    p.add_argument("--extra", action="append", default=[],
                   help="event id from another part to repeat at the end (e.g. a skipped slot); can repeat")
    p.add_argument("--only", default="", help="make-up part: comma-separated event ids to run again")
    p.add_argument("--last", default="", help="comma-separated ids from --only to put at the end")
    p.add_argument("--name", help="make-up part name, e.g. p3 (schedule id <split>-s<seed>-<name>)")
    p.add_argument("--redo-benign", action="store_true",
                   help="part repeating every benign slot with a 180-300 s duration (needs --name)")
    p.add_argument("--artifacts", default=os.path.join(HERE, "frozen_models"))  # the evaluated models (T0)
    p.add_argument("--out", default=os.path.join(HERE, "schedules"))

    for name in ("clock", "dryrun", "run", "normal"):
        p = sub.add_parser(name, help=f"VM: {name}")
        p.add_argument("--server", required=True, help="InfraServer01 / 02 / 03")
        p.add_argument("--env-file", required=True, help="the agent env file, e.g. ~/agent/.env.server1")
        p.add_argument("--workdir", default=DEFAULT_WORKDIR)
        if name in ("run", "normal"):
            p.add_argument("--schedule", required=True)
        if name == "normal":
            p.add_argument("--hours", type=float, required=True)

    p = sub.add_parser("validate", help="laptop: check label files")
    p.add_argument("files", nargs="+")
    p.add_argument("--artifacts", default=os.path.join(HERE, "frozen_models"))  # the evaluated models (T0)

    p = sub.add_parser("_worker")
    p.add_argument("what", choices=["ramp", "disk", "net", "benign"])
    p.add_argument("--bytes", type=int)
    p.add_argument("--mbps", type=float)
    p.add_argument("--duration", type=float)
    p.add_argument("--dir")
    p.add_argument("--type")

    args = ap.parse_args(argv)
    io = None
    try:
        if args.cmd == "_worker":
            _stop_on_sigterm()
            if args.what == "ramp":
                worker_ramp(args.bytes, args.duration)
            elif args.what == "disk":
                worker_disk(args.mbps, args.duration, args.dir)
            elif args.what == "net":
                worker_net(args.mbps, args.duration)
            else:
                worker_benign(args.type, args.dir, args.duration)
            return 0

        if args.cmd == "plan":
            t0 = load_t0(args.artifacts, DEFAULT_SERVERS.values())
            sched = make_schedule(args.split, args.seed, args.start, t0, DEFAULT_SERVERS, args.repeats,
                                  args.benign, args.parts, args.part, extra=args.extra,
                                  only=_id_list(args.only), last=_id_list(args.last), name=args.name,
                                  redo_benign=args.redo_benign)
            os.makedirs(args.out, exist_ok=True)
            path = os.path.join(args.out, f"{sched['schedule_id']}.json")
            if os.path.exists(path):
                raise ConfigError(f"{path} already exists; not overwriting")
            with open(path, "w", encoding="utf-8", newline="\n") as f:  # same bytes on Windows and the VMs
                json.dump(sched, f, indent=2)
            last = sched["events"][-1]["slot_end_utc"] if sched["events"] else sched["start_utc"]
            print(f"wrote {path}: {len(sched['events'])} slots, {sched['start_utc']} -> {last} UTC")
            return 0

        if args.cmd == "validate":
            rows = []
            for fpath in args.files:
                with open(fpath, encoding="utf-8") as f:
                    rows += [json.loads(line) for line in f if line.strip()]
            t0 = load_t0(args.artifacts, DEFAULT_SERVERS.values())
            errors = validate_rows(rows, t0)
            for e in errors:
                print("ERROR", e)
            print(f"{len(rows)} rows, {len(errors)} errors")
            return 1 if errors else 0

        workdir = os.path.expanduser(args.workdir)
        io = _vm_io(args, workdir)
        hostname = socket.gethostname()
        if args.cmd == "clock":
            o = io.measure()
            io.log(f"API-VM offset {o.offset_s:+.3f} s (+/-{o.err_s:.3f}), {o.probes} probes, "
                   f"min RTT {o.rtt_min_s * 1000:.1f} ms")
            return 0
        if args.cmd == "dryrun":
            dry_run(args.server, io, os.path.join(workdir, "labels", "dryrun.jsonl"), workdir, hostname)
            return 0
        with open(args.schedule, encoding="utf-8") as f:
            sched = json.load(f)
        if args.server not in sched["servers"]:
            raise ConfigError(f"{args.server} is not in schedule {sched['schedule_id']}")
        labels = os.path.join(workdir, "labels", f"{sched['split']}-{args.server}.jsonl")
        _stop_like_ctrl_c_on_signals(io)
        if args.cmd == "run":
            run_schedule(sched, sha256_file(args.schedule), args.server, io, labels, workdir, hostname)
        else:
            record_normal(sched, args.server, args.hours, io, labels, hostname)
        return 0
    except (ConfigError, ClockError) as e:
        _report_exit(io, f"REFUSED: {e}")
        return 2
    except KeyboardInterrupt:
        _report_exit(io, "stopped by user")
        return 130
    except Exception:
        if io is not None:
            io.log("CRASHED:\n" + traceback.format_exc().rstrip())
        raise


if __name__ == "__main__":
    sys.exit(main())
