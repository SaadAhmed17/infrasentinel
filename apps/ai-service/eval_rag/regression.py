"""The 6 demo questions, asked to the live assistant after every phase (PROTOCOL.md).

Read-only. It calls the assistant's own answer function with the service's .env, so it uses the
live database through the restricted role exactly as the Assistant page does, and the real LLM:
--pipeline v1 asks rag.query_incidents (the current assistant), --pipeline v2 asks the new pipeline
(assistant/pipeline.py, as /rag/query does with ASSISTANT_PIPELINE=v2). Right before each question
it computes that question's ground truth with SQL on the same restricted connection. It prints both
side by side with automatic checks (count, incident times, statuses, server names) and per-stage
timings over several rounds. The owner decides pass or fail; the automatic checks only help.

It refuses to run unless the service's .env sets RAG_DATABASE_URL to a role other than the owner,
and --org-id is required, so it never connects as the owner. It prints the host and role it uses.

From apps/ai-service, with the venv active:
    python -X utf8 eval_rag/regression.py --pipeline v1 --org-id <demo org id> --rounds 3 --pace 30
    python -X utf8 eval_rag/regression.py --pipeline v2 --org-id <demo org id> --rounds 3 --pace 30
"--timezone" sets what "today" and "this morning" mean: UTC by default for v1 (its prompt works in
UTC), Asia/Karachi by default for v2, which also writes its times in that timezone.
"""

import argparse
import json
import os
import re
import statistics
import sys
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import metrics as M
from common import RESULTS_DIR, mask_deep

_INCIDENT_COLS = 'SELECT DISTINCT i.id, i."createdAt", i.title, i.status FROM "Incident" i'
_WITH_ALERT = ' JOIN "Alert" a ON a."incidentId" = i.id'

# Each: the question exactly as on the Assistant page, the ground-truth SQL (restricted role,
# organization set, and filtered explicitly), and what the checks look for.
QUESTIONS = [
    {"key": "server01_morning", "question": "What happened on InfraServer01 this morning?", "kind": "incidents",
     "sql": _INCIDENT_COLS + _WITH_ALERT + ' JOIN "Server" s ON s.id = a."serverId" WHERE i."organizationId" = %(org)s'
            " AND s.name = 'InfraServer01' AND i.\"createdAt\" >= %(day_start)s AND i.\"createdAt\" < %(morning_end)s"
            ' ORDER BY i."createdAt" DESC'},
    {"key": "open_now", "question": "Which incidents are still open right now?", "kind": "incidents",
     "sql": _INCIDENT_COLS + " WHERE i.\"organizationId\" = %(org)s AND i.status <> 'RESOLVED'"
            ' ORDER BY i."createdAt" DESC'},
    {"key": "high_cpu_today", "question": "Was there a high CPU problem today, and is it resolved?",
     "kind": "incidents_status",
     "sql": _INCIDENT_COLS + _WITH_ALERT + ' JOIN "Rule" r ON r.id = a."ruleId" WHERE i."organizationId" = %(org)s'
            " AND r.\"metricField\" = 'CPU_USAGE' AND i.\"createdAt\" >= %(day_start)s ORDER BY i.\"createdAt\" DESC"},
    {"key": "lstm_today", "question": "Summarize the LSTM anomaly detections from today.", "kind": "incidents",
     "sql": _INCIDENT_COLS + _WITH_ALERT + ' JOIN "Rule" r ON r.id = a."ruleId" WHERE i."organizationId" = %(org)s'
            " AND r.\"ruleType\" = 'ANOMALY_DETECTION' AND i.\"createdAt\" >= %(day_start)s ORDER BY i.\"createdAt\" DESC"},
    {"key": "no_heartbeat", "question": "Which servers are not sending heartbeats right now?", "kind": "servers",
     "sql": 'SELECT s.name, s.status, s."lastHeartbeat" FROM "Server" s WHERE s."organizationId" = %(org)s'
            " AND (s.status <> 'ONLINE' OR s.\"lastHeartbeat\" IS NULL"
            " OR s.\"lastHeartbeat\" < %(now)s - interval '120 seconds') ORDER BY s.name"},
    {"key": "ssh_bruteforce", "question": "Have there been any SSH brute-force attacks?", "kind": "incidents",
     "sql": _INCIDENT_COLS + _WITH_ALERT + ' JOIN "Rule" r ON r.id = a."ruleId" WHERE i."organizationId" = %(org)s'
            " AND r.\"eventType\" = 'SSH_LOGIN_FAILURE' ORDER BY i.\"createdAt\" DESC"},
]


def time_bounds(now: datetime, tz_name: str) -> dict:
    """Naive-UTC bounds: start of the local day, end of the local morning (12:00, or now if earlier)."""
    local_now = now.astimezone(ZoneInfo(tz_name))
    day_start = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
    noon = day_start.replace(hour=12)
    morning_end = min(noon, local_now)
    to_naive = lambda dt: dt.astimezone(timezone.utc).replace(tzinfo=None)
    return {"now": to_naive(now), "day_start": to_naive(day_start), "morning_end": to_naive(morning_end)}


def minute_strings(ts: datetime, tz_name: str = "UTC") -> list[str]:
    """The incident time as the assistant writes it (YYYY-MM-DD HH:MM in tz_name; the database
    stores naive UTC), with one minute either side."""
    local = (ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)).astimezone(ZoneInfo(tz_name))
    return [(local + timedelta(minutes=d)).strftime("%Y-%m-%d %H:%M") for d in (0, -1, 1)]


# The model sometimes writes non-breaking hyphens (U+2011) in dates and names, and a narrow
# no-break space (U+202F) between date and time (the v2 check on main, 2026-12-23). NFKC alone
# turns U+2011 into U+2010, not "-", so the characters are mapped one by one.
_PLAIN = str.maketrans({**{c: "-" for c in "\u2010\u2011\u2012\u2013\u2014\u2212\ufe63\uff0d"},
                        **{c: " " for c in "\u00a0\u2007\u2009\u200a\u202f"}})


def plain(text: str) -> str:
    """Unicode hyphens and dashes as "-", no-break and thin spaces as " "."""
    return (text or "").translate(_PLAIN)


def check_answer(kind: str, rows: list[tuple], answer: str, times_tz: str = "UTC") -> dict:
    answer = plain(answer)
    low = answer.lower()
    checks = {}
    if kind == "servers":
        checks["servers_named"] = {r[0]: plain(r[0]).lower() in low for r in rows}
        # Naming every server gives the count as well as writing the number.
        checks["count"] = M.number_found(answer, len(rows)) or all(checks["servers_named"].values())
    else:
        n = len(rows)
        checks["count"] = M.number_found(answer, n) or (n == 0 and bool(re.search(r"\b(no|none)\b", low)))
        if n <= 10:  # the answer lists at most 10 bullets
            checks["times_listed"] = {str(r[1]): any(s in answer for s in minute_strings(r[1], times_tz))
                                      for r in rows}
        if kind == "incidents_status":
            checks["statuses_named"] = {r[3]: plain(r[3]).lower() in low for r in rows}
    ok = all(v if isinstance(v, bool) else all(v.values()) for v in checks.values())
    return {"auto_pass": ok, **checks}


class _Timer:
    """Times the assistant's own steps by wrapping rag.py's functions for the duration of one call."""

    def __init__(self, rag):
        self.rag, self.t = rag, {}

    def __enter__(self):
        rag, t = self.rag, self.t
        t.update(embed=0.0, retrieval=0.0, llm=0.0, prompt_tokens=None, completion_tokens=None)
        self._saved = (rag.embed_text, rag.retrieve_incidents, rag.get_groq_client)
        orig_embed, orig_retrieve, orig_client = self._saved

        def embed(text):
            s = time.perf_counter()
            try:
                return orig_embed(text)
            finally:
                t["embed"] += time.perf_counter() - s

        def retrieve(*args, **kwargs):  # a pooled connection and one query (R1)
            s = time.perf_counter()
            try:
                return orig_retrieve(*args, **kwargs)
            finally:
                t["retrieval"] += time.perf_counter() - s

        def client():
            real = orig_client()

            def create(**kwargs):
                s = time.perf_counter()
                try:
                    completion = real.chat.completions.create(**kwargs)
                finally:
                    t["llm"] += time.perf_counter() - s
                usage = getattr(completion, "usage", None)
                t["prompt_tokens"] = getattr(usage, "prompt_tokens", None)
                t["completion_tokens"] = getattr(usage, "completion_tokens", None)
                return completion
            return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))

        rag.embed_text, rag.retrieve_incidents, rag.get_groq_client = embed, retrieve, client
        return self

    def __exit__(self, *exc):
        self.rag.embed_text, self.rag.retrieve_incidents, self.rag.get_groq_client = self._saved
        return False


def ground_truth(rag, org_id: str, sql: str, params: dict) -> list[tuple]:
    """On the assistant's own restricted, pooled connection (assistant/db.py), read-only: the
    query runs in a transaction set to read only, in the same message as the organization."""
    url, scoped = rag._database()
    return rag.db.fetch_all(url, org_id, "SET LOCAL transaction_read_only = on; " + sql,
                            {**params, "org": org_id}, scoped=scoped)


def restricted_connection(rag) -> str:
    """The assistant's database connection, refused unless it is the restricted role: without
    RAG_DATABASE_URL the assistant falls back to the owner URL, which this check never uses."""
    from urllib.parse import urlsplit

    url, scoped = rag._database()
    parts = urlsplit(url or "")
    role = parts.username or ""
    if not scoped or not role or role.endswith("_owner"):
        raise SystemExit("REFUSED: the service's .env must set RAG_DATABASE_URL to the restricted role "
                         "(infrasentinel_app), not the owner")
    return f"{parts.hostname} as {role}"


def ask_v2(rag, org_id: str, question: str, tz_name: str) -> dict:
    """As pipeline.answer_live (/rag/query with ASSISTANT_PIPELINE=v2), keeping the timings and
    tokens, with the timezone of --timezone."""
    from assistant import db, pipeline
    from assistant import llm as live_llm

    url, scoped = rag._database()

    def fetch(sql, params):
        return db.fetch_all(url, org_id, sql, params, scoped=scoped)

    provider = live_llm.GroqProvider(rag.get_groq_client, rag.GROQ_MODEL)
    tokens = {"prompt": None, "completion": None}

    def complete(messages):
        completion = provider.complete(messages)
        tokens.update(prompt=completion.prompt_tokens, completion=completion.completion_tokens)
        return completion

    started = time.perf_counter()  # as in /rag/query, the (cached) catalog lookup is part of the time
    catalog = pipeline.catalog_for((url, org_id), org_id, fetch)
    out = pipeline.answer(org_id, question, fetch=fetch, embed=rag.embed_text, complete=complete,
                          live_status=rag.with_live_status, tz_name=tz_name, catalog=catalog)
    total = time.perf_counter() - started
    t = out.get("timings", {})
    stages = {"embed": t.get("embed_ms", 0.0), "retrieval": t.get("retrieval_ms", 0.0), "llm": t.get("llm_ms", 0.0)}
    ms = {"total": round(total * 1000), **{k: round(v) for k, v in stages.items()}}
    ms["rest"] = round(total * 1000 - sum(stages.values()))
    return {"answer": out["answer"], "sources": len(out.get("sources", [])), "ms": ms, "tokens": tokens,
            "evidence": len(out.get("evidence", [])), "tools": out.get("tools", []),
            "fallback": "notice" in out}


def ask_v1(rag, org_id: str, question: str) -> dict:
    with _Timer(rag) as timer:
        started = time.perf_counter()
        result = rag.query_incidents(org_id, question)
        total = time.perf_counter() - started
    t = timer.t
    return {"answer": result["answer"], "sources": len(result["sources"]),
            "ms": {"total": round(total * 1000), "embed": round(t["embed"] * 1000),
                   "retrieval": round(t["retrieval"] * 1000), "llm": round(t["llm"] * 1000),
                   "rest": round((total - t["embed"] - t["retrieval"] - t["llm"]) * 1000)},
            "tokens": {"prompt": t["prompt_tokens"], "completion": t["completion_tokens"]}}


def run(rag, org_id: str, rounds: int, tz_name: str, pace: float, pipeline: str = "v1") -> dict:
    print(f"asking the {pipeline} pipeline on {restricted_connection(rag)}, timezone {tz_name}", flush=True)
    times_tz = tz_name if pipeline == "v2" else "UTC"  # v1 writes UTC times; v2 writes them in tz_name
    records = []
    for rnd in range(1, rounds + 1):
        for q in QUESTIONS:
            now = datetime.now(timezone.utc)
            gt = ground_truth(rag, org_id, q["sql"], time_bounds(now, tz_name))
            result = ask_v2(rag, org_id, q["question"], tz_name) if pipeline == "v2" else ask_v1(rag, org_id, q["question"])
            records.append({
                "round": rnd, "key": q["key"], "question": q["question"], "asked_at": now.isoformat(),
                "ground_truth": [[str(c) for c in row] for row in gt],
                "checks": check_answer(q["kind"], gt, result["answer"], times_tz), **result,
            })
            r = records[-1]
            print(f"round {rnd} {q['key']:18s} auto={'pass' if r['checks']['auto_pass'] else 'CHECK'}"
                  f"  total {r['ms']['total']} ms (llm {r['ms']['llm']})", flush=True)
            time.sleep(pace)
    return {"pipeline": pipeline, "timezone": tz_name, "rounds": rounds, "records": records,
            "latency": latency(records)}


def latency(records: list[dict]) -> dict:
    out = {}
    for stage in ("total", "embed", "retrieval", "llm", "rest"):
        values = [r["ms"][stage] for r in records]
        out[stage] = {"median": statistics.median(values), "max": max(values)}
    return out


def print_side_by_side(report: dict):
    for r in [x for x in report["records"] if x["round"] == 1]:
        print("=" * 100)
        print(f"Q: {r['question']}   (asked {r['asked_at']})")
        print(f"Ground truth ({len(r['ground_truth'])} rows):")
        for row in r["ground_truth"]:
            print("   ", " | ".join(row))
        print("Answer:")
        print("   " + r["answer"].replace("\n", "\n   "))
        print(f"Checks: {json.dumps(r['checks'])}")
    passes = {}
    for r in report["records"]:
        passes.setdefault(r["key"], []).append(r["checks"]["auto_pass"])
    print("=" * 100)
    print("Automatic checks passed per question (all rounds):")
    for key, values in passes.items():
        print(f"   {key:18s} {sum(values)}/{len(values)}")
    print("Latency (ms, median / max):")
    for stage, v in report["latency"].items():
        print(f"   {stage:18s} {v['median']:7.0f} / {v['max']:7.0f}")


def use_utf8_output():
    """Answers can hold characters the Windows console code page (cp1252) lacks, such as a narrow
    no-break space; printing one crashed the R2 check on main. Print UTF-8, replacing what can't be."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):  # not a text stream that can be reconfigured
            pass


def write_report(report: dict) -> str:
    os.makedirs(RESULTS_DIR, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = os.path.join(RESULTS_DIR, f"regression-{report.get('pipeline', 'v1')}-{stamp}.json")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(mask_deep(report), f, indent=2, ensure_ascii=False)
    return path


def main(argv=None):
    use_utf8_output()
    parser = argparse.ArgumentParser(description="The 6 demo questions on the live assistant (read-only)")
    parser.add_argument("--pipeline", choices=("v1", "v2"), default="v1",
                        help="v1: the current assistant; v2: the new pipeline")
    parser.add_argument("--rounds", type=int, default=7)
    parser.add_argument("--timezone", help="default: UTC for v1, Asia/Karachi for v2")
    parser.add_argument("--pace", type=float, default=2.0, help="seconds between questions")
    parser.add_argument("--org-id", required=True,
                        help="the demo organization's id (required: the script never looks it up as the owner)")
    args = parser.parse_args(argv)
    tz_name = args.timezone or ("Asia/Karachi" if args.pipeline == "v2" else "UTC")
    ZoneInfo(tz_name)  # fail early on a bad name

    import rag  # the live assistant, with the service's own .env
    report = run(rag, args.org_id, args.rounds, tz_name, args.pace, args.pipeline)
    path = write_report(report)  # first, so a printing problem can't lose the answers
    print(f"written to {path}", flush=True)
    print_side_by_side(report)


if __name__ == "__main__":
    main()
