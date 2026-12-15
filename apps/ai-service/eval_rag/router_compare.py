"""Compare an LLM router with the fixed-rule router on the dev router labels (R3, comparison only).

From apps/ai-service, with the venv active:
    python eval_rag/router_compare.py --key A --pace 3
    python eval_rag/router_compare.py --key A --pace 3 --only 5      (the first 5 turns, a dry run)

Both routers read every dev turn in router_labels_dev.json (written before either router ran) and
are scored the same way as tests/test_assistant_router.py: the intent is right if the router's
intents include it, the time range and the servers must match exactly. The LLM router may name at
most 2 intents; top-1 accuracy (the first intent only) is reported for both routers too.

The LLM router is one call per turn to the evaluation's model with the locked settings
(settings.json) and an evaluation key (.env.rag-eval, never the live key). It sees the question,
the time, the timezone and the organization's servers; it never sees the labels. Time spent waiting
for the provider is not counted as latency. Nothing here reads a database or the test split.

The rule router stays the router (owner decision): this only measures what an LLM router would
cost and gain. Results go to results/router-compare-<UTC time>/.
"""

import argparse
import json
import os
import re
import statistics
import sys
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from common import (
    GROQ_KEY_NAMES,
    RESULTS_DIR,
    EvalError,
    eval_groq_key,
    groq_key_label,
    load_fixture_env,
)
from llm import GroqChat, load_settings

from assistant.router import INTENTS, Catalog, RuleRef, ServerRef, route

LABELS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "router_labels_dev.json")
MAX_LLM_INTENTS = 2
TIME_FORMAT = "%Y-%m-%d %H:%M:%S"

# The demo organization's servers and live rules on the evaluation branch, as in
# tests/test_assistant_router.py (the same catalog for both routers).
DEV_SERVERS = ("InfraServer01", "InfraServer02", "InfraServer03", "InfraServer04", "Hashim-Laptop")
DEV_RULES = (("Login Brute-Force", "EVENT_FREQUENCY"), ("Critical Service Crash", "HEARTBEAT_MISSING"),
             ("SSH Brute-Force Detection", "EVENT_FREQUENCY"), ("API Abuse Detection", "EVENT_FREQUENCY"),
             ("LSTM Anomaly Detection", "ANOMALY_DETECTION"), ("Unauthorized Root Access", "UNUSUAL_ACCESS"))

# What each intent means, in general administrator language (not from any evaluation item).
INTENT_HELP = {
    "incident_list": "which incidents or alerts exist or happened (open ones, today's, a server's)",
    "incident_stats": "counts, totals or averages over incidents",
    "incident_detail": "details of one incident: what happened, when, how long, why",
    "server_status": "whether a server is online or offline now, its last heartbeat",
    "metric_summary": "a server's CPU, memory, disk or network readings",
    "security_events": "log events: SSH logins and failures, sudo commands, IP addresses, usernames",
    "rule_info": "the detection rules and their thresholds",
    "general": "a broad question about the organization's monitoring that fits none of the above",
    "action_request": "asks the assistant to do something (restart, block, delete, change)",
    "not_recorded": "something InfraSentinel does not record (costs, customers, staff, tickets)",
}


def dev_catalog() -> Catalog:
    return Catalog(servers=tuple(ServerRef(f"s{i}", n) for i, n in enumerate(DEV_SERVERS)),
                   rules=tuple(RuleRef(f"r{i}", n, t) for i, (n, t) in enumerate(DEV_RULES)))


def load_labels(path: str = LABELS_FILE) -> dict:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if "dev" not in os.path.basename(path):
        raise EvalError("the router comparison reads the dev labels only")
    return data


# --- scoring (the same rules as tests/test_assistant_router.py) ----------------------------------

def expected_time(label, as_of: datetime, zone: ZoneInfo):
    """None, "now", "all_time", "future", or ("period", start, end) as aware datetimes."""
    if label is None or isinstance(label, str):
        return label
    local = lambda s: as_of if s == "as_of" else datetime.strptime(s, TIME_FORMAT).replace(tzinfo=zone)
    return ("period", local(label["start"]), local(label["end"]))


def time_matches(expected, got) -> bool:
    if expected is None or isinstance(expected, str):
        return got == expected
    return isinstance(got, tuple) and got == expected


def rule_time(time_range):
    if time_range is None:
        return None
    if time_range.kind == "period":
        return ("period", time_range.start, time_range.end)
    return time_range.kind


def score(label: dict, intents: list[str], got_time, servers: list[str], as_of: datetime, zone: ZoneInfo) -> dict:
    return {"intent": label["intent"] in intents,
            "intent_top1": bool(intents) and intents[0] == label["intent"],
            "time": time_matches(expected_time(label["time"], as_of, zone), got_time),
            "servers": sorted(servers) == sorted(label["servers"])}


# --- the LLM router ------------------------------------------------------------------------------

def llm_messages(question: str, as_of: datetime, tz_name: str) -> list[dict]:
    local = as_of.astimezone(ZoneInfo(tz_name))
    intents = "\n".join(f"- {name}: {INTENT_HELP[name]}" for name in INTENTS)
    system = (
        "You route questions for InfraSentinel, a server monitoring assistant. You do not answer them.\n"
        f"Current time: {local.strftime(TIME_FORMAT)} in {tz_name} (call it as_of).\n"
        f"The organization's servers: {', '.join(DEV_SERVERS)}.\n"
        f"Intents:\n{intents}\n"
        "Reply with one JSON object and nothing else:\n"
        '{"intents": [1 or 2 intent names, the main one first],\n'
        ' "time": null if the question names no time; "now" for the present moment; "all_time" for '
        'ever/so far; "future" for a time after as_of; or {"start": "YYYY-MM-DD HH:MM:SS", '
        '"end": "YYYY-MM-DD HH:MM:SS" or "as_of"} in local time,\n'
        ' "servers": [names from the list above that the question names, else []]}'
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": question}]


def parse_llm_route(text: str, as_of: datetime, zone: ZoneInfo) -> dict:
    """The LLM's JSON as (intents, time, servers). Anything malformed scores as wrong, not as an error."""
    match = re.search(r"\{.*\}", text or "", flags=re.DOTALL)
    try:
        data = json.loads(match.group(0)) if match else None
    except json.JSONDecodeError:
        data = None
    if not isinstance(data, dict):
        return {"intents": [], "time": "unparsed", "servers": [], "parsed": False}
    intents = [i for i in (data.get("intents") or []) if i in INTENTS][:MAX_LLM_INTENTS]
    servers = [s for s in (data.get("servers") or []) if s in DEV_SERVERS]
    raw = data.get("time")
    if raw is None or raw in ("now", "all_time", "future"):
        got_time = raw
    elif isinstance(raw, dict):
        try:
            got_time = ("period",) + tuple(
                as_of if raw[k] == "as_of" else datetime.strptime(raw[k], TIME_FORMAT).replace(tzinfo=zone)
                for k in ("start", "end"))
        except (KeyError, TypeError, ValueError):
            got_time = "unparsed"
    else:
        got_time = "unparsed"
    return {"intents": intents, "time": got_time, "servers": servers, "parsed": True}


def _time_text(value) -> object:
    if isinstance(value, tuple):
        return {"start": value[1].astimezone(timezone.utc).isoformat(),
                "end": value[2].astimezone(timezone.utc).isoformat()}
    return value


# --- the comparison ------------------------------------------------------------------------------

def compare(labels: dict, llm, clock=time.perf_counter, limit: int | None = None) -> list[dict]:
    as_of = datetime.fromisoformat(labels["t_eval"].replace("Z", "+00:00"))
    tz_name = labels["timezone"]
    zone = ZoneInfo(tz_name)
    catalog = dev_catalog()
    rows = []
    for label in labels["labels"][:limit]:
        started = clock()
        r = route(label["question"], catalog, as_of, tz_name)
        rule_ms = (clock() - started) * 1000
        rule_time_value = rule_time(r.time)
        rule = {"intents": list(r.intents), "time": _time_text(rule_time_value),
                "servers": [s.name for s in r.servers], "ms": round(rule_ms, 3),
                "ok": score(label, list(r.intents), rule_time_value, [s.name for s in r.servers], as_of, zone)}

        result = llm.complete(llm_messages(label["question"], as_of, tz_name))
        parsed = parse_llm_route(result.text, as_of, zone)
        llm_row = {"intents": parsed["intents"], "time": _time_text(parsed["time"]), "servers": parsed["servers"],
                   "parsed": parsed["parsed"], "ms": round(result.seconds * 1000, 1),
                   "wait_ms": round(result.waited_s * 1000, 1), "retries": result.retries,
                   "tokens": {"prompt": result.prompt_tokens, "completion": result.completion_tokens},
                   "finish_reason": result.finish_reason,
                   "ok": score(label, parsed["intents"], parsed["time"], parsed["servers"], as_of, zone)}
        rows.append({"id": label["id"], "turn": label["turn"], "question": label["question"],
                     "expected": {"intent": label["intent"], "time": label["time"], "servers": label["servers"]},
                     "rule": rule, "llm": llm_row})
        print(f"  {label['id']} turn {label['turn']}: rule {'ok' if all(rule['ok'].values()) else 'miss'}, "
              f"llm {'ok' if all(llm_row['ok'].values()) else 'miss'}", flush=True)
    return rows


def _p90(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(0.9 * (len(ordered) - 1)))]


def summarize(rows: list[dict], targets: dict) -> dict:
    n = len(rows)
    out = {"turns": n, "targets": targets}
    for name in ("rule", "llm"):
        ms = [r[name]["ms"] for r in rows]
        part = {k: sum(r[name]["ok"][k] for r in rows) for k in ("intent", "intent_top1", "time", "servers")}
        part["all_three"] = sum(all(r[name]["ok"][k] for k in ("intent", "time", "servers")) for r in rows)
        part["latency_ms"] = {"median": statistics.median(ms) if ms else None, "p90": _p90(ms)}
        out[name] = part
    tokens = [r["llm"]["tokens"] for r in rows]
    out["llm"]["tokens"] = {"prompt": sum(t["prompt"] or 0 for t in tokens),
                            "completion": sum(t["completion"] or 0 for t in tokens)}
    out["llm"]["unparsed"] = sum(not r["llm"]["parsed"] for r in rows)
    out["llm"]["retries"] = sum(r["llm"]["retries"] for r in rows)
    out["disagreements"] = [{"id": r["id"], "turn": r["turn"],
                             "rule_misses": [k for k, v in r["rule"]["ok"].items() if not v and k != "intent_top1"],
                             "llm_misses": [k for k, v in r["llm"]["ok"].items() if not v and k != "intent_top1"]}
                            for r in rows if r["rule"]["ok"] != r["llm"]["ok"]]
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description="LLM router vs rule router on the dev router labels")
    parser.add_argument("--key", required=True, choices=GROQ_KEY_NAMES,
                        help="evaluation Groq key in .env.rag-eval (never the live key)")
    parser.add_argument("--pace", type=float, default=3.0, help="seconds between LLM calls")
    parser.add_argument("--only", type=int, help="score only the first N turns (a dry run)")
    args = parser.parse_args(argv)
    try:
        labels = load_labels()
        settings = load_settings()
        if not settings["locked"]:
            raise EvalError("settings.json is not locked")
        llm = GroqChat(settings, pace_s=args.pace, api_key=eval_groq_key(load_fixture_env(), args.key))
        started = datetime.now(timezone.utc)
        rows = compare(labels, llm, limit=args.only)
    except EvalError as err:
        raise SystemExit(f"REFUSED: {err}")
    summary = summarize(rows, labels["targets"])
    out_dir = os.path.join(RESULTS_DIR, f"router-compare-{started.strftime('%Y%m%dT%H%M%SZ')}")
    os.makedirs(out_dir)
    info = {"started": started.isoformat(), "finished": datetime.now(timezone.utc).isoformat(),
            "groq_key": groq_key_label(args.key), "settings": settings, "pace_s": args.pace, "only": args.only,
            "labels_file": os.path.basename(LABELS_FILE), "t_eval": labels["t_eval"]}
    for name, obj in (("run.json", info), ("summary.json", summary)):
        with open(os.path.join(out_dir, name), "w", encoding="utf-8", newline="\n") as f:
            json.dump(obj, f, indent=2, sort_keys=True, default=str)
    with open(os.path.join(out_dir, "rows.jsonl"), "w", encoding="utf-8", newline="\n") as f:
        f.writelines(json.dumps(row, ensure_ascii=False, sort_keys=True, default=str) + "\n" for row in rows)
    print(json.dumps(summary, indent=2, default=str))
    print(f"written to {out_dir}")


if __name__ == "__main__":
    main()
