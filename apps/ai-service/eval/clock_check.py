"""
Laptop-side clock check for Stage 2 labelling (read-only: SELECT queries only).

Labels from inject_faults.py are in API time (the HTTP Date header of the NestJS
API the VM agents post to). What matters is how API time relates to
Metric.timestamp. This script measures it directly, and two supporting values:

  metric_minus_heartbeat_s  per server: last Metric.timestamp minus Server.lastHeartbeat.
                            ingestMetric() sets lastHeartbeat = new Date() (API clock)
                            and then creates the metric in the same request, so this is
                            "Metric.timestamp minus API time" plus the query latency in
                            between. Only meaningful while agents are sending.
  db_minus_laptop_s         Neon clock_timestamp() minus this laptop's clock.
  api_minus_laptop_s        API Date header minus this laptop's clock (needs --api-url
                            pointing at the same API the VMs use).

Verdict: if every metric_minus_heartbeat_s is between 0 and 1 s, label times line
up with Metric.timestamp to within about 1 s and need no correction.

Run from apps/ai-service with the venv active (needs TRAIN_ENV_FILE, see data_pipeline.py):
    python eval/clock_check.py --api-url http://<api-host>:3001
    python eval/clock_check.py --api-url http://<api-host>:3001 --record --note "dev part 1 start"
"""

import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import inject_faults as F

from data_pipeline import get_connection

RECORD_FILE = os.path.join(HERE, "labels", "clock_checks.jsonl")
PAIRED_MAX_S = 5.0  # a larger |gap| means the metric and heartbeat came from different requests


def db_offset(cur, samples: int = 10) -> tuple[float, float, float]:
    """(db - laptop, +/- bound, rtt) from the lowest-latency SELECT clock_timestamp()."""
    cur.execute("SELECT 1")  # warm up the connection
    best = None
    for _ in range(samples):
        t_send = time.time()
        cur.execute("SELECT extract(epoch FROM clock_timestamp())::float8")
        db = cur.fetchone()[0]
        t_recv = time.time()
        rtt = t_recv - t_send
        if best is None or rtt < best[2]:
            best = (db - (t_send + t_recv) / 2, rtt / 2, rtt)
    return best


def metric_vs_heartbeat(cur) -> dict[str, dict]:
    out = {}
    for name, sid in F.DEFAULT_SERVERS.items():
        cur.execute(
            'SELECT s."lastHeartbeat", (SELECT max("timestamp") FROM "Metric" WHERE "serverId" = s.id) '
            'FROM "Server" s WHERE s.id = %s', (sid,))
        hb, ts = cur.fetchone() or (None, None)
        gap = (ts - hb).total_seconds() if hb and ts else None
        out[name] = {"last_heartbeat": hb.isoformat() if hb else None,
                     "last_metric": ts.isoformat() if ts else None,
                     "metric_minus_heartbeat_s": round(gap, 3) if gap is not None else None,
                     "paired": gap is not None and abs(gap) <= PAIRED_MAX_S}
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--api-url", default="http://localhost:3001", help="the same API_URL the VM agents use")
    ap.add_argument("--record", action="store_true", help="append the result to eval/labels/clock_checks.jsonl")
    ap.add_argument("--note", default="", help="e.g. 'dev part 1 start'")
    args = ap.parse_args(argv)

    now = time.time()
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            db, db_err, db_rtt = db_offset(cur)
            pairs = metric_vs_heartbeat(cur)
    finally:
        conn.close()

    print(f"laptop UTC              {F.iso(now)}")
    for name, p in pairs.items():
        tag = "" if p["paired"] else "  (not paired: agent not sending, or metric insert failing)"
        print(f"{name}: Metric - API {p['metric_minus_heartbeat_s']} s  "
              f"(heartbeat {p['last_heartbeat']}, metric {p['last_metric']}){tag}")
    print(f"DB - laptop             {db:+.3f} s (+/-{db_err:.3f}, RTT {db_rtt * 1000:.0f} ms)")
    row = {"checked_at_laptop_utc": F.iso(now), "note": args.note, "servers": pairs,
           "db_minus_laptop_s": round(db, 4), "db_err_s": round(db_err, 4)}
    try:
        api = F.measure_offset(lambda: F.http_date_probe(args.api_url))
        print(f"API - laptop            {api.offset_s:+.3f} s (+/-{api.err_s:.3f})")
        row.update(api_url_host=args.api_url.split("//")[-1].split("/")[0],
                   api_minus_laptop_s=round(api.offset_s, 4), api_err_s=round(api.err_s, 4))
    except F.ClockError as e:
        print(f"API - laptop            not measured: {e}")
        row.update(api_minus_laptop_s=None, api_err_s=None)

    gaps = [p["metric_minus_heartbeat_s"] for p in pairs.values() if p["paired"]]
    if not gaps:
        verdict = "UNKNOWN: no server has a paired metric/heartbeat; run while the agents are sending"
    elif all(0 <= g < 1.0 for g in gaps):
        verdict = f"OK: Metric.timestamp is API time + {min(gaps):.2f} to {max(gaps):.2f} s; no correction needed"
    else:
        verdict = "CHECK: Metric.timestamp differs from API time by >= 1 s; M3 must correct label times"
    row["verdict"] = verdict
    print(f"verdict                 {verdict}")
    if args.record:
        F.append_label(RECORD_FILE, row)
        print(f"recorded in {RECORD_FILE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
