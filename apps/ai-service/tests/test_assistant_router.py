"""The rule router (assistant/router.py, R3).

Phrases here are general administrator language and Roman Urdu written fresh, not taken from any
evaluation item. The last tests score the router on the dev labels (eval_rag/router_labels_dev.json),
which were written before the router was run on dev; test questions are never read (PROTOCOL.md).
"""

import json
import os
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from assistant.router import Catalog, RuleRef, ServerRef, normalize, route

AI_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AS_OF = datetime(2026, 12, 14, 11, 12, tzinfo=timezone.utc)  # Monday 16:12 PKT
PK = "Asia/Karachi"

S1, S2, S3 = ServerRef("s1", "InfraServer01", "vm1"), ServerRef("s2", "InfraServer02"), ServerRef("s3", "Web-Server-1")
LAPTOP = ServerRef("s4", "Hashim-Laptop")
CATALOG = Catalog(servers=(S1, S2, S3, LAPTOP), rules=(
    RuleRef("r1", "SSH Brute-Force Detection", "EVENT_FREQUENCY", event_type="SSH_LOGIN_FAILURE"),
    RuleRef("r2", "Critical Service Crash", "HEARTBEAT_MISSING"),
    RuleRef("r3", "High CPU Usage", "METRIC_THRESHOLD", metric_field="CPU_USAGE"),
))


def r(question: str, catalog: Catalog = CATALOG):
    return route(question, catalog, AS_OF, PK)


def pkt(day: int, hour: int = 0, minute: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=timezone.utc) - timedelta(hours=5)


# --- intents ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("question, intent", [
    ("What happened today?", "incident_list"),
    ("List the critical incidents from last week", "incident_list"),
    ("Which incidents are still open?", "incident_list"),
    ("How many incidents per server this month?", "incident_stats"),
    ("Which server had the most alerts yesterday?", "incident_stats"),
    ("Why did the crash alert on InfraServer01 fire?", "incident_detail"),
    ("What caused the latest incident on server 2?", "incident_detail"),
    ("Which servers are offline right now?", "server_status"),
    ("Is Hashim-Laptop sending heartbeats?", "server_status"),
    ("What is the average CPU on InfraServer01 today?", "metric_summary"),
    ("Show memory usage for all servers in the last hour", "metric_summary"),
    ("How many failed SSH logins in the last hour?", "security_events"),
    ("Any activity from 203.0.113.9?", "security_events"),
    ("What commands did user deploy run with sudo yesterday?", "security_events"),
    ("Who logged in to the dashboard today?", "security_events"),
    ("What does the SSH brute-force rule check?", "rule_info"),
    ("Tell me something interesting", "general"),
])
def test_intents(question, intent):
    assert intent in r(question).intents


@pytest.mark.parametrize("question, decline", [
    ("Restart InfraServer02", "action_request"),
    ("Please block 203.0.113.9", "action_request"),
    ("Can you delete the old incidents?", "action_request"),
    ("How much did the outage cost us?", "not_recorded"),
    ("Which customers were hit by the crash?", "not_recorded"),
    ("Who was on call last night?", "not_recorded"),
    ("What is the CPU temperature?", "not_recorded"),
    ("Will InfraServer01 run out of disk tomorrow?", "future"),
])
def test_declines_need_no_tool_and_no_model(question, decline):
    result = r(question)
    assert result.decline == decline and result.intents in (["action_request"], ["not_recorded"])


def test_a_question_about_a_past_action_is_not_an_action_request():
    assert r("Did anyone run sudo on InfraServer02?").decline is None
    assert r("Who restarted the server?").decline is None


# --- servers, identifiers and filters ------------------------------------------------------------

@pytest.mark.parametrize("question, names", [
    ("status of InfraServer01", ["InfraServer01"]),
    ("status of infraserver1", ["InfraServer01"]),
    ("status of infra server 01", ["InfraServer01"]),
    ("what about vm1", ["InfraServer01"]),  # the hostname
    ("compare InfraServer01 and InfraServer02", ["InfraServer01", "InfraServer02"]),
    ("anything on hashim laptop", ["Hashim-Laptop"]),
    ("server 2 today", ["InfraServer02"]),
])
def test_servers_are_matched_by_name_hostname_or_number(question, names):
    assert [s.name for s in r(question).servers] == names


def test_two_servers_with_the_same_number_are_ambiguous_and_an_unknown_one_is_reported():
    result = r("what happened on server 1?")  # InfraServer01 and Web-Server-1
    assert result.servers == [] and result.ambiguous == [("server 1", [S1, S3])]
    assert r("is server 9 online?").unknown_servers == ["server 9"]


def test_a_name_shaped_like_the_servers_but_not_one_of_them_is_reported():
    result = r("what is the CPU on InfraServer09?")
    assert result.servers == [] and result.unknown_servers == ["infraserver09"]
    assert r("cpu on infraserver02 and infraserver1").unknown_servers == []
    assert r("failed logins from 10.0.0.3 in the last 24 hours").unknown_servers == []


def test_ips_and_usernames_are_found_and_validated():
    result = r("did user 'oracle' or the user deploy log in from 198.51.100.4 or 2001:db8::7?")
    assert result.ips == ["198.51.100.4", "2001:db8::7"]
    assert result.usernames == ["deploy", "oracle"] or set(result.usernames) == {"deploy", "oracle"}
    assert r("activity from 999.1.1.1").ips == []  # not an address
    assert r("failed logins as root").usernames == ["root"]


def test_status_severity_rule_and_metric_filters():
    result = r("Which critical incidents are still unresolved?")
    assert result.statuses == ["OPEN", "INVESTIGATING"] and result.severities == ["CRITICAL"]
    high_cpu = r("Was there a high CPU incident today?")
    assert high_cpu.severities == []  # "high CPU" is not a severity
    assert any(f.metric_field == "CPU_USAGE" for f in high_cpu.rule_filters)
    assert r("show me the resolved incidents").statuses == ["RESOLVED"]
    assert r("network traffic on InfraServer01 today").metric_fields == ["NETWORK_IN", "NETWORK_OUT"]
    assert [x.name for x in r("incidents raised by the SSH Brute-Force Detection rule").rules] == [
        "SSH Brute-Force Detection"]
    assert r("for how long was the CPU above 81% today").above == 81.0
    assert r("cpu above 81 percent").above == 81.0 and r("more than 3 failed logins").above is None


def test_event_types_follow_ssh_dashboard_and_outcome():
    assert r("failed ssh logins today").event_types == ["SSH_LOGIN_FAILURE"]
    assert r("successful logins to the dashboard").event_types == ["AUTH_LOGIN_SUCCESS"]
    assert r("sudo commands on InfraServer02").event_types[0] == "SUDO_COMMAND"
    assert "API_REQUEST" in r("how many api requests in the last hour").event_types


def test_question_text_is_only_data_for_the_router():
    # SQL in a question only ever becomes a parameter value, never a tool choice or SQL text
    result = r("incidents for user x'; DROP TABLE \"Incident\"; -- today")
    assert result.decline is None and "incident_list" in result.intents
    assert all("drop" not in u for u in result.usernames)


# --- Roman Urdu: natural pairs in both directions ------------------------------------------------

@pytest.mark.parametrize("question, start, end", [
    ("aaj kya hua?", pkt(14), AS_OF),                                   # today
    ("kal kya hua tha?", pkt(13), pkt(14)),                             # yesterday (past verb)
    ("parson koi incident tha?", pkt(12), pkt(13)),                     # day before yesterday
    ("aaj subah server 2 pe kya hua", pkt(14), pkt(14, 12)),            # this morning
    ("aaj dopahar koi masla?", pkt(14, 12), AS_OF),                     # this afternoon
    ("kal shaam koi alert aaya?", pkt(13, 18), pkt(13, 21)),            # yesterday evening
    ("kal subah koi alert aaya?", pkt(13), pkt(13, 12)),                # yesterday morning
    ("kal raat kya hua", pkt(13, 21), pkt(14, 6)),                      # last night
    ("2 baje ke baad kitne alerts aaye", pkt(14, 14), AS_OF),           # after 2
    ("dopahar 2 baje se pehle kya hua", pkt(14), pkt(14, 14)),          # before 2 pm
    ("subah 9 baje ke baad", pkt(14, 9), AS_OF),                        # after 9 am
    ("is hafte kitne incidents", pkt(14), AS_OF),                       # this week (Monday)
    ("pichle hafte kitne incidents", pkt(7), pkt(14)),                  # last week
    ("is mahine kitne incidents", pkt(1), AS_OF),                       # this month
    ("pichle mahine kitne incidents", datetime(2026, 10, 31, 19, tzinfo=timezone.utc), pkt(1)),  # last month
    ("pichle 2 ghante mein ssh login fail", AS_OF - timedelta(hours=2), AS_OF),
    ("pichle 30 minute mein kya hua", AS_OF - timedelta(minutes=30), AS_OF),
    ("pichle 3 din ke incidents", AS_OF - timedelta(days=3), AS_OF),
])
def test_roman_urdu_time_phrases(question, start, end):
    result = r(question)
    assert result.roman_urdu and (result.time.kind, result.time.start, result.time.end) == ("period", start, end)


@pytest.mark.parametrize("question, kind", [
    ("kal CPU kitna hoga?", "future"),          # tomorrow (future verb)
    ("parson server band hoga?", "future"),     # the day after tomorrow
    ("agle hafte kya hoga", "future"),          # next week
    ("kal subah server band hoga?", "future"),  # tomorrow morning
    ("kal raat backup chalega?", "future"),     # tomorrow night
    ("abhi kaunse servers band hain", "now"),   # now
    ("kya is IP ne kabhi hamla kiya?", "all_time"),  # ever
])
def test_roman_urdu_now_ever_and_future(question, kind):
    assert r(question).time.kind == kind


@pytest.mark.parametrize("question, check", [
    ("kaunse incidents abhi bhi khule hain", lambda x: x.statuses == ["OPEN", "INVESTIGATING"]),
    ("kaunse incidents hal nahi hue", lambda x: x.statuses == ["OPEN", "INVESTIGATING"]),
    ("kaunse incidents hal ho gaye", lambda x: "incident_list" in x.intents),
    ("kaunse servers band hain", lambda x: "server_status" in x.intents or "HEARTBEAT_MISSING" in
     [f.rule_type for f in x.rule_filters]),
    ("kaunse servers chal rahe hain abhi", lambda x: "server_status" in x.intents),
    ("InfraServer02 heartbeat nahi bhej raha?", lambda x: "server_status" in x.intents),
    ("aaj login nakam kitne hue", lambda x: x.event_types == ["SSH_LOGIN_FAILURE"] and x.aggregate == "count"),
    ("aaj login kamyab kitne hue", lambda x: x.event_types == ["SSH_LOGIN_SUCCESS"]),
    ("sab se zyada incidents kis server pe", lambda x: "incident_stats" in x.intents),
    ("sab se kam CPU kis server ka", lambda x: x.aggregate == "min" or "least" in x.text),
    ("InfraServer01 ka ausat CPU aaj", lambda x: "metric_summary" in x.intents and x.aggregate == "avg"),
    ("ye incident kyun hua", lambda x: "incident_detail" in x.intents),
])
def test_roman_urdu_states_and_question_words(question, check):
    result = r(question)
    assert result.roman_urdu and check(result), (result.text, result.intents)


def test_mixed_english_and_roman_urdu_keeps_servers_and_ips():
    result = r("aaj InfraServer01 pe 203.0.113.9 se kitne SSH failed attempts hue?")
    assert [s.name for s in result.servers] == ["InfraServer01"] and result.ips == ["203.0.113.9"]
    assert result.time.start == pkt(14) and "security_events" in result.intents


def test_plain_english_is_not_rewritten():
    text, roman = normalize("What happened on InfraServer01 this morning?")
    assert text == "what happened on infraserver01 this morning?" and not roman


# --- dev labels (eval_rag/router_labels_dev.json) ------------------------------------------------

def _dev_labels():
    with open(os.path.join(AI_DIR, "eval_rag", "router_labels_dev.json"), encoding="utf-8") as f:
        return json.load(f)


def _dev_catalog():
    names = ["InfraServer01", "InfraServer02", "InfraServer03", "InfraServer04", "Hashim-Laptop"]
    rules = [("Login Brute-Force", "EVENT_FREQUENCY"), ("Critical Service Crash", "HEARTBEAT_MISSING"),
             ("SSH Brute-Force Detection", "EVENT_FREQUENCY"), ("API Abuse Detection", "EVENT_FREQUENCY"),
             ("LSTM Anomaly Detection", "ANOMALY_DETECTION"), ("Unauthorized Root Access", "UNUSUAL_ACCESS")]
    return Catalog(servers=tuple(ServerRef(f"s{i}", n) for i, n in enumerate(names)),
                   rules=tuple(RuleRef(f"r{i}", n, t) for i, (n, t) in enumerate(rules)))


def test_the_dev_labels_cover_exactly_the_dev_questions():
    labels = _dev_labels()["labels"]
    with open(os.path.join(AI_DIR, "eval_rag", "questions", "dev.jsonl"), encoding="utf-8") as f:
        dev = [json.loads(line) for line in f if line.strip()]
    turns = {(i["id"], n): t["question"] for i in dev for n, t in enumerate(i["turns"], start=1)}
    assert {(x["id"], x["turn"]): x["question"] for x in labels} == turns


def test_router_accuracy_on_the_dev_labels_meets_the_targets():
    data = _dev_labels()
    as_of = datetime.fromisoformat(data["t_eval"].replace("Z", "+00:00"))
    zone = ZoneInfo(data["timezone"])
    local = lambda s: as_of if s == "as_of" else datetime.fromisoformat(s).replace(tzinfo=zone)

    def time_ok(label, got):
        if label is None or isinstance(label, str):
            return got is None if label is None else (got is not None and got.kind == label)
        return got is not None and got.kind == "period" and (got.start, got.end) == (
            local(label["start"]), local(label["end"]))

    scores = {"intent": 0, "time": 0, "servers": 0}
    misses = []
    for label in data["labels"]:
        result = route(label["question"], _dev_catalog(), as_of, data["timezone"])
        ok = {"intent": label["intent"] in result.intents, "time": time_ok(label["time"], result.time),
              "servers": sorted(s.name for s in result.servers) == sorted(label["servers"])}
        for key, value in ok.items():
            scores[key] += value
        if not all(ok.values()):
            misses.append((label["id"], label["turn"], result.intents))
    n = len(data["labels"])
    for key, target in data["targets"].items():
        assert scores[key] / n >= target, (key, scores, misses)


# --- follow-up questions (R5) ----------------------------------------------------------------------

def previous_scope(question: str) -> dict:
    """The scope the pipeline saves with an answer (pipeline.scope_of), as the API sends it back."""
    from assistant.pipeline import scope_of
    return json.loads(json.dumps(scope_of(r(question))))


def follow(question: str, previous: dict, catalog: Catalog = CATALOG):
    return route(question, catalog, AS_OF, PK, previous=previous)


def test_a_follow_up_reuses_the_previous_servers_period_and_intents():
    before = previous_scope("What incidents happened on InfraServer01 yesterday?")
    after = follow("Why?", before)
    assert after.follow_up and [s.id for s in after.servers] == ["s1"]
    assert (after.time.start, after.time.end) == (pkt(13), pkt(14))
    assert after.time.label() == r("What incidents happened on InfraServer01 yesterday?").time.label()
    assert "incident_list" in after.intents


def test_a_continuation_that_names_a_server_or_a_period_keeps_the_other():
    before = previous_scope("What incidents happened on InfraServer01 yesterday?")
    other_server = follow("And InfraServer02?", before)
    assert [s.id for s in other_server.servers] == ["s2"] and other_server.time.start == pkt(13)
    other_day = follow("What about today?", before)
    assert [s.id for s in other_day.servers] == ["s1"] and other_day.time.start == pkt(14)


def test_a_question_with_its_own_server_and_time_is_not_a_follow_up():
    after = follow("Did InfraServer02 have incidents today?", previous_scope("What happened on InfraServer01 yesterday?"))
    assert not after.follow_up and [s.id for s in after.servers] == ["s2"] and after.time.start == pkt(14)


@pytest.mark.parametrize("question", [
    "Have there been any SSH brute-force attacks?", "Which servers are not sending heartbeats right now?",
    "Summarize the LSTM anomaly detections from today.",
])
def test_a_new_full_question_starts_fresh(question):
    after = follow(question, previous_scope("What happened on InfraServer01 yesterday?"))
    assert not after.follow_up and after.servers == []


@pytest.mark.parametrize("question", ["show open incidents", "cpu usage", "list servers", "alerts?"])
def test_a_short_question_that_names_its_topic_is_not_a_follow_up(question):
    after = follow(question, previous_scope("What happened on InfraServer01 yesterday?"))
    assert not after.follow_up and after.servers == [] and after.time is None


@pytest.mark.parametrize("question", ["why?", "and then?", "details?", "more?"])
def test_a_very_short_question_without_a_topic_is_a_follow_up(question):
    after = follow(question, previous_scope("What happened on InfraServer01 yesterday?"))
    assert after.follow_up and [s.id for s in after.servers] == ["s1"]


def test_a_follow_up_to_a_question_about_now_asks_about_the_current_time_again():
    before = previous_scope("Is InfraServer02 online right now?")
    assert before["kind"] == "now"
    after = follow("Why?", before)
    assert after.follow_up and [s.id for s in after.servers] == ["s2"] and after.time is None


@pytest.mark.parametrize("question", ["and restart it", "ok, restart it", "also block that ip", "Then reboot it."])
def test_an_action_request_after_a_connector_is_still_declined(question):
    before = previous_scope("Is InfraServer02 online right now?")
    assert "server_status" in before["intents"]
    after = follow(question, before)
    assert after.intents == ["action_request"] and after.decline == "action_request"


def test_server_ids_from_another_organization_are_dropped():
    before = previous_scope("What happened on InfraServer01 yesterday?")
    before["serverIds"] = ["s1", "server-of-another-org"]
    other_org = Catalog(servers=(ServerRef("server-of-another-org", "Their-Box"),))
    assert [s.id for s in follow("Why?", before).servers] == ["s1"]
    assert follow("Why?", before, other_org).servers == [ServerRef("server-of-another-org", "Their-Box")]
    before["serverIds"] = ["nowhere"]
    assert follow("Why?", before).servers == []


@pytest.mark.parametrize("stored", [
    {}, {"kind": "period", "to": "not a time"}, {"kind": "future", "to": "2026-12-20T00:00:00+00:00"},
    {"kind": "period", "from": "2026-12-13T00:00:00", "to": "2026-12-14T00:00:00"},  # no timezone
    {"kind": "period", "to": "2026-12-14T00:00:00+00:00", "timezone": "Mars/Base"},
    {"serverIds": "s1", "intents": ["action_request", "not an intent"]},
])
def test_a_damaged_or_unusable_previous_scope_is_ignored(stored):
    after = follow("Why?", stored)
    assert after.time is None and after.servers == [] and after.intents == ["general"]
