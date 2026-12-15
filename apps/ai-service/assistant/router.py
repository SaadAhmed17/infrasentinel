"""The question router of the new pipeline (R3): fixed rules, no language model.

route() turns a question into what the tools need: intents, a time range (assistant/timeparse.py),
the servers it names, IP addresses, usernames, and filters (status, severity, rule kind, metric,
event type). Why rules and not an LLM (D38): they are testable and predictable, add about a
millisecond and no tokens, and text the question retrieves (attacker-controlled log lines) can never
choose a tool. The LLM never sees a tool list.

Roman Urdu and mixed questions are mapped to English first (ROMAN_URDU_PHRASES and ROMAN_URDU_WORDS),
from general language, with natural pairs in both directions (before/after, yesterday/tomorrow,
this/last week, morning/evening, open/resolved, failed/successful, most/least). Questions in Urdu
script are not understood: they get the general route.

When the rules find nothing specific, the intent is "general": the pipeline still searches the
incidents as the current assistant does, so a miss gives a weaker answer, not a broken one.
"""

import ipaddress
import re
from dataclasses import dataclass, field
from datetime import datetime

from assistant import timeparse

# --- Roman Urdu ------------------------------------------------------------------------------------

# Phrases first (longest first), then single words. Each pair is listed in both directions.
ROMAN_URDU_PHRASES = [
    # clock times with a part of the day: "shaam 5 baje" = 5 pm, "subah 9 baje" = 9 am
    (r"\b(?:shaam|sham|raat|dopahar|dopehar)\s+(\d{1,2}(?::\d\d)?)\s*baje\b", r"\1 pm"),
    (r"\b(?:subah|subha|subeh)\s+(\d{1,2}(?::\d\d)?)\s*baje\b", r"\1 am"),
    # "5 baje ke baad" = after 5, "5 baje se pehle" = before 5, "5 baje tak" = until 5, "5 baje se" = since 5
    (r"\b(\d{1,2}(?::\d\d)?(?:\s*[ap]m)?)\s*(?:baje\s*)?(?:ke|kay|k)\s+baad\b", r"after \1 o'clock"),
    (r"\b(\d{1,2}(?::\d\d)?(?:\s*[ap]m)?)\s*(?:baje\s*)?(?:se|say)\s+pehle\b", r"before \1 o'clock"),
    (r"\b(\d{1,2}(?::\d\d)?(?:\s*[ap]m)?)\s*(?:baje\s*)?tak\b", r"until \1 o'clock"),
    (r"\b(\d{1,2}(?::\d\d)?(?:\s*[ap]m)?)\s*baje\s*(?:se|say)\b", r"since \1 o'clock"),
    (r"\b(\d{1,2}(?::\d\d)?(?:\s*[ap]m)?)\s*baje\b", r"at \1 o'clock"),
    (r"\baaj\s+(subah|subha|subeh)\b", "this morning"),
    (r"\baaj\s+(shaam|sham)\b", "this evening"),
    (r"\baaj\s+(dopahar|dopehar)\b", "this afternoon"),
    (r"\baaj\s+raat\b", "tonight"),
    # this / last / next week and month; last N hours, days, minutes
    (r"\b(?:is|iss)\s+(?:hafte|haftay|hafta)\b", "this week"),
    (r"\b(?:pichle|pichhle|pichley|guzishta)\s+(?:hafte|haftay|hafta)\b", "last week"),
    (r"\b(?:agle|aglay)\s+(?:hafte|haftay|hafta)\b", "next week"),
    (r"\b(?:is|iss)\s+(?:mahine|mahinay|mahina)\b", "this month"),
    (r"\b(?:pichle|pichhle|pichley|guzishta)\s+(?:mahine|mahinay|mahina)\b", "last month"),
    (r"\b(?:agle|aglay)\s+(?:mahine|mahinay|mahina)\b", "next month"),
    (r"\b(?:pichle|pichhle|pichley|aakhri|akhri)\s+(\d+)\s+(?:ghante|ghanton|ghantay|ghanta)\b", r"last \1 hours"),
    (r"\b(?:pichle|pichhle|pichley|aakhri|akhri)\s+(\d+)\s+(?:minute|minat|minton|mint)\b", r"last \1 minutes"),
    (r"\b(?:pichle|pichhle|pichley|aakhri|akhri)\s+(\d+)\s+(?:din|dino|dinon)\b", r"last \1 days"),
    (r"\b(?:pichle|pichhle|pichley|aakhri|akhri)\s+(?:ek\s+)?(?:ghante|ghanta|ghantay)\b", "last hour"),
    (r"\b(?:pichle|pichhle|pichley|aakhri|akhri)\s+(?:din|dino|dinon)\b", "last day"),
    # open / resolved
    (r"\b(?:hal|resolve)\s+(?:nahi|nahin|nai)\s+(?:hua|hue|hui|huay|huwe|hoa)\b", "unresolved"),
    (r"\b(?:hal|resolve)\s+(?:ho\s+)?(?:gaya|gaye|gai|gya|hua|hue|hui)\b", "resolved"),
    (r"\b(?:abhi\s+bhi|ab\s+bhi)\s+(?:khula|khule|khuli|open)\b", "still open"),
    # running / stopped, sending / not sending
    (r"\b(?:nahi|nahin|nai)\s+(?:bhej|bhaij)\s*(?:raha|rahe|rahi|rha|rhe)\b", "not sending"),
    (r"\b(?:bhej|bhaij)\s*(?:raha|rahe|rahi|rha|rhe)\b", "sending"),
    (r"\b(?:chal|chl)\s*(?:raha|rahe|rahi|rha|rhe)\b", "running online"),
    (r"\b(?:band|bund)\s+(?:hai|hain|he|ho\s+gaya|ho\s+gaye|hua|tha|thay)\b", "offline"),
    # most / least, failed / successful
    (r"\b(?:sab\s+se|sabse)\s+(?:zyada|ziada|zyadah)\b", "most"),
    (r"\b(?:sab\s+se|sabse)\s+kam\b", "least"),
    (r"\b(?:login|log\s+in)\s+(?:nakam|nakaam|nakaamyab|fail)\b", "failed login"),
    (r"\b(?:login|log\s+in)\s+(?:kamyab|kaamyaab|kamiyab)\b", "successful login"),
    (r"\bkya\s+(?:hua|huwa|hoa)\b", "what happened"),
    (r"\b(?:kis|kaun|kon)\s+ne\b", "who"),
    (r"\babhi\s+tak\b", "so far"),
    (r"\b(?:kitni|kitne|kitna)\s+(?:dair|der|dafa|baar|bar)\b", "how many times"),
]
ROMAN_URDU_WORDS = {
    # days: yesterday/tomorrow ("kal", "parson") are decided by the verb, see _kal()
    "aaj": "today", "aj": "today", "abhi": "now", "filhal": "currently",
    "subah": "morning", "subha": "morning", "subeh": "morning", "shaam": "evening", "sham": "evening",
    "dopahar": "afternoon", "dopehar": "afternoon", "raat": "night",
    "ghanta": "hour", "ghante": "hours", "ghanton": "hours", "din": "day", "dino": "days", "dinon": "days",
    "hafta": "week", "hafte": "week", "mahina": "month", "mahine": "month", "saal": "year",
    "pehle": "before", "baad": "after", "kabhi": "ever", "hamesha": "always",
    # question words
    "kitne": "how many", "kitni": "how many", "kitna": "how much", "kaunsa": "which", "konsa": "which",
    "kaunse": "which", "konse": "which", "kaunsi": "which", "konsi": "which", "kya": "what",
    "kyun": "why", "kyon": "why", "kiun": "why", "kab": "when", "kahan": "where", "kis": "which",
    # states
    "band": "offline", "chalu": "online", "khula": "open", "khule": "open", "khuli": "open",
    "nakam": "failed", "nakaam": "failed", "kamyab": "successful", "kaamyaab": "successful",
    "zyada": "high", "ziada": "high", "kam": "low", "ausat": "average", "aust": "average",
    "hamla": "attack", "hamle": "attacks", "hamlay": "attacks", "masla": "problem", "masle": "problems",
    "kharabi": "problem", "nahi": "not", "nahin": "not", "nai": "not",
    "hua": "happened", "hue": "happened", "hui": "happened", "huay": "happened",
    "se": "from", "pe": "on", "par": "on", "mein": "in", "mai": "in",
}
# A future verb makes "kal" tomorrow and "parson" the day after tomorrow; otherwise they are past.
_FUTURE_VERB = re.compile(r"\b(hoga|hogi|honge|hogay|ho\s+ga|ho\s+gi|karega|karegi|karenge|jayega|jaye\s+ga|"
                          r"aayega|ayega|ayegi|rahega|rahegi|chalega|chalegi)\b")


def normalize(question: str) -> tuple[str, bool]:
    """(English text in lower case, whether Roman Urdu was found)."""
    text = " ".join(question.lower().replace("’", "'").split())
    before = text
    future = bool(_FUTURE_VERB.search(text))
    # "kal" with a part of the day: last night / tomorrow night, yesterday / tomorrow morning, ...
    day = "tomorrow" if future else "yesterday"
    text = re.sub(r"\bkal\s+raat\b", "tomorrow night" if future else "last night", text)
    for words, part in ((r"subah|subha|subeh", "morning"), (r"shaam|sham", "evening"), (r"dopahar|dopehar", "afternoon")):
        text = re.sub(rf"\bkal\s+(?:{words})\b", f"{day} {part}", text)
    text = re.sub(r"\bparson\b", "the day after tomorrow" if future else "the day before yesterday", text)
    text = re.sub(r"\bkal\b", day, text)
    for pattern, replacement in ROMAN_URDU_PHRASES:
        text = re.sub(pattern, replacement, text)
    text = re.sub(r"\b[a-z]+\b", lambda m: ROMAN_URDU_WORDS.get(m.group(0), m.group(0)), text)
    if future:
        text += " will"
    return text, text != before


# --- what the organization has --------------------------------------------------------------------

@dataclass(frozen=True)
class ServerRef:
    id: str
    name: str
    hostname: str | None = None


@dataclass(frozen=True)
class RuleRef:
    id: str
    name: str
    rule_type: str
    event_type: str | None = None
    metric_field: str | None = None


@dataclass(frozen=True)
class Catalog:
    """The organization's servers and live rules (tools.load_catalog, cached for 60 s)."""

    servers: tuple[ServerRef, ...] = ()
    rules: tuple[RuleRef, ...] = ()


def _key(text: str) -> str:
    """'InfraServer01', 'infra server 1' and 'Infra-Server-1' all become 'infraserver1'."""
    return re.sub(r"(?<![0-9])0+(?=[0-9])", "", re.sub(r"[^a-z0-9]", "", text.lower()))


# --- the route ------------------------------------------------------------------------------------

INTENTS = ("incident_list", "incident_stats", "incident_detail", "server_status", "metric_summary",
           "security_events", "rule_info", "general", "action_request", "not_recorded")


@dataclass(frozen=True)
class RuleFilter:
    """Which rules' incidents a question is about: a rule kind, an event type or a metric."""

    rule_type: str | None = None
    event_type: str | None = None
    metric_field: str | None = None


@dataclass
class Route:
    question: str
    text: str  # normalised
    roman_urdu: bool
    intents: list[str]
    time: timeparse.TimeRange | None
    servers: list[ServerRef] = field(default_factory=list)
    ambiguous: list[tuple[str, list[ServerRef]]] = field(default_factory=list)  # (as written, candidates)
    unknown_servers: list[str] = field(default_factory=list)
    ips: list[str] = field(default_factory=list)
    usernames: list[str] = field(default_factory=list)
    statuses: list[str] = field(default_factory=list)
    severities: list[str] = field(default_factory=list)
    rule_filters: list[RuleFilter] = field(default_factory=list)
    rules: list[RuleRef] = field(default_factory=list)  # rules named in the question
    metric_fields: list[str] = field(default_factory=list)
    event_types: list[str] = field(default_factory=list)
    aggregate: str | None = None  # count, avg, max, min, duration
    above: float | None = None  # "above 81%": time spent above this value
    decline: str | None = None  # not_recorded, action_request, future
    follow_up: bool = False  # the previous question's servers, period or intents were reused (R5)

    @property
    def intent(self) -> str:
        return self.intents[0]


# Metric words to the Metric column's field (Prisma enum MetricField).
METRIC_WORDS = [
    (r"\b(cpu|processors?|processing)\b", "CPU_USAGE"),
    (r"\b(memory|ram|mem)\b", "MEM_USAGE"),
    (r"\b(disk usage|disk space|storage|disk)\b(?! (read|write))", "DISK_USAGE"),
    (r"\b(network in|incoming traffic|inbound|download)\b", "NETWORK_IN"),
    (r"\b(network out|outgoing traffic|outbound|upload)\b", "NETWORK_OUT"),
    (r"\b(network|traffic|bandwidth)\b", "NETWORK"),  # both directions
    (r"\b(disk read|read rate)\b", "DISK_READ_RATE"),
    (r"\b(disk write|write rate)\b", "DISK_WRITE_RATE"),
    (r"\b(process count|processes|number of processes)\b", "PROCESS_COUNT"),
    (r"\b(load average|system load|load)\b", "LOAD_AVERAGE"),
]
_INCIDENT_WORDS = r"\b(incidents?|alerts?|problems?|issues?|outages?|fired|fire|raised|triggered|flag(ged)?|detected|detections?|went wrong|happened|crash(es|ed)?)\b"
_EVENT_WORDS = (r"\b(ssh|log(ged)? ?in|logins?|sign(ed)? ?in|passwords?|sudo|root commands?|commands?|activity|"
                r"attempts?|attack(s|ed)?|brute[- ]?force|ips?|ip address(es)?|usernames?|users?|"
                r"api requests?|requests?)\b")


def route(question: str, catalog: Catalog, as_of: datetime, tz_name: str | None = None,
          previous: dict | None = None) -> Route:
    """previous: the scope the previous answer in the conversation searched (pipeline.scope_of),
    or None. A follow-up that names no server, time or identifier reuses it (follow_up)."""
    text, roman = normalize(question)
    r = Route(question=question, text=text, roman_urdu=roman, intents=[], time=timeparse.resolve(text, as_of, tz_name))
    _find_servers(r, catalog)
    _find_identifiers(r)
    _find_filters(r, catalog)
    carried_intents = _carry(r, previous, catalog, tz_name) if previous else []
    r.intents = _intents(r)
    if carried_intents and r.intents == ["general"]:
        r.intents = carried_intents
    if r.time is not None and r.time.kind == "future" and r.decline is None:
        r.decline = "future"
        r.intents = ["not_recorded"]
    return r


# --- follow-up questions (R5) ------------------------------------------------------------------------

# A question that refers back: it starts like a continuation, or points at something already named.
_CONTINUES = r"^(and|also|then|so|but|what about|how about|why|how come|what caused|how (can|do|should) (we|i))\b"
_REFERS = (r"\b(it|its|this one|that one|this incident|that incident|these incidents|those incidents|"
           r"this server|that server|those|them|the same|same servers?|same time|same period)\b")
# Intents never reused: a refusal applies to its own question only.
_NOT_CARRIED = {"general", "action_request", "not_recorded"}


def is_follow_up(r: Route) -> bool:
    """True when the question names no server, time or identifier of its own and refers back.

    A very short question ("details?", "more?") also refers back, unless it names what it is about:
    "open incidents" or "cpu usage" is a new question, not a follow-up."""
    if r.servers or r.ambiguous or r.unknown_servers or r.time is not None or r.ips or r.usernames:
        return False
    if _has(_CONTINUES, r.text) or _has(_REFERS, r.text):
        return True
    names_a_topic = _has(_INCIDENT_WORDS, r.text) or any(_has(p, r.text) for p, _ in METRIC_WORDS) or \
        _has(r"\b(servers?|srv|vms?|hosts?|machines?|nodes?)\b", r.text)
    return len(r.text.split()) <= 2 and not names_a_topic


def _carry(r: Route, previous: dict, catalog: Catalog, tz_name: str | None) -> list[str]:
    """Reuses the previous answer's servers and period for a follow-up, and returns its intents (used
    if the follow-up's own words give none). Server ids are looked up in this organization's catalog,
    so an id from anywhere else is dropped; the evidence is searched again either way."""
    # "And InfraServer02?", "What about yesterday?": a short continuation that names one of the two
    # keeps the other.
    continues = _has(r"^(and|also|what about|how about)\b", r.text) and len(r.text.split()) <= 8
    if not (is_follow_up(r) or continues):
        return []
    if not (r.servers or r.ambiguous or r.unknown_servers):
        ids = previous.get("serverIds") or []
        by_id = {s.id: s for s in catalog.servers}
        r.servers = [by_id[i] for i in ids if isinstance(i, str) and i in by_id]
    if r.time is None:
        r.time = _previous_time(previous, tz_name)
    r.follow_up = True
    intents = previous.get("intents") or []
    return [i for i in intents if i in INTENTS and i not in _NOT_CARRIED]


def _previous_time(previous: dict, tz_name: str | None) -> timeparse.TimeRange | None:
    kind = previous.get("kind")
    if kind not in ("period", "all_time"):
        # none named before, or a future time: nothing to reuse. "Now" is not reused either: a
        # follow-up asks about the current moment again, not the moment of the previous answer.
        return None
    try:
        end = datetime.fromisoformat(previous["to"])
        start = datetime.fromisoformat(previous["from"]) if previous.get("from") else None
    except (KeyError, TypeError, ValueError):
        return None
    if end.tzinfo is None or (start is not None and start.tzinfo is None):
        return None
    zone_name = previous.get("timezone") or tz_name or timeparse.DEFAULT_TIMEZONE
    try:
        timeparse.zone(zone_name)
    except timeparse.TimeError:  # an unknown zone in a stored scope is simply not reused
        return None
    return timeparse.TimeRange(start=start, end=end, kind=kind,
                               phrase=str(previous.get("phrase") or "the previous question's period"), tz=zone_name)


def _find_servers(r: Route, catalog: Catalog) -> None:
    tokens = re.findall(r"[a-z0-9]+(?:[-_.][a-z0-9]+)*", r.text)
    by_key: dict[str, list[ServerRef]] = {}
    for s in catalog.servers:
        for name in {s.name, s.hostname or s.name}:
            by_key.setdefault(_key(name), []).append(s)
    found: dict[str, ServerRef] = {}
    used = set()
    for size in (3, 2, 1):  # the longest match first: "infra server 01" before "server 01"
        for i in range(len(tokens) - size + 1):
            if any(j in used for j in range(i, i + size)):
                continue
            key = _key("".join(tokens[i:i + size]))
            if key in by_key:
                for s in by_key[key]:
                    found[s.id] = s
                used.update(range(i, i + size))
    # "server 1", "server1", "vm 2": the servers whose name ends with that word and number
    for m in re.finditer(r"\b(server|srv|vm|host|machine|node)\s*-?\s*0*(\d+)\b", r.text):
        start = len(re.findall(r"[a-z0-9]+(?:[-_.][a-z0-9]+)*", r.text[:m.start()]))
        if start in used:
            continue
        suffix = _key(m.group(1) + m.group(2))
        candidates = sorted({s.id: s for s in catalog.servers
                             if _key(s.name).endswith(suffix) or _key(s.hostname or "").endswith(suffix)}.values(),
                            key=lambda s: s.name)
        if len(candidates) == 1:
            found[candidates[0].id] = candidates[0]
        elif candidates:
            r.ambiguous.append((m.group(0), candidates))
        else:
            r.unknown_servers.append(m.group(0))
    # "InfraServer09" when only InfraServer01-03 exist: named like the servers, but none of them
    prefixes = {re.sub(r"\d+$", "", key) for key in by_key if re.search(r"[a-z]\d+$", key)}
    for i, token in enumerate(tokens):
        m = re.fullmatch(r"([a-z]+)-?0*(\d+)", token)
        if m and i not in used and m.group(1) in prefixes and _key(token) not in by_key \
                and token not in r.unknown_servers:
            r.unknown_servers.append(token)
    r.servers = sorted(found.values(), key=lambda s: s.name)


_IPV4 = re.compile(r"(?<![\d.])(\d{1,3}(?:\.\d{1,3}){3})(?![\d.]*\d)")
_IPV6 = re.compile(r"(?<![0-9a-f:])([0-9a-f]{0,4}(?::[0-9a-f]{0,4}){2,7})(?![0-9a-f:])")
_USER_WORD = re.compile(r"\b(?:user(?:name)?|account|by)\s+['\"]?([a-z_][a-z0-9_.-]{1,31})['\"]?")
_QUOTED = re.compile(r"['\"]([a-z_][a-z0-9_.-]{1,31})['\"]")
_NOT_USERNAMES = {"the", "a", "an", "who", "that", "this", "which", "any", "same", "with", "was", "is", "has",
                  "had", "on", "from", "to", "in", "of", "and", "or", "root", "sudo", "ssh", "ip", "server",
                  "rule", "severity", "status", "incident", "incidents", "alerts", "user", "users", "accounts",
                  "name", "names", "logged", "login", "logins", "attack", "attacks", "anyone", "someone"}


def _find_identifiers(r: Route) -> None:
    ips = []
    for m in list(_IPV4.finditer(r.text)) + list(_IPV6.finditer(r.text)):
        try:
            ips.append(str(ipaddress.ip_address(m.group(1))))
        except ValueError:
            continue
    r.ips = list(dict.fromkeys(ips))
    names = [m.group(1) for m in _USER_WORD.finditer(r.text)] + [m.group(1) for m in _QUOTED.finditer(r.text)]
    server_keys = {_key(s.name) for s in r.servers}
    r.usernames = list(dict.fromkeys(
        n for n in names if n not in _NOT_USERNAMES and _key(n) not in server_keys and not n.isdigit()))
    if re.search(r"\broot (user|account|login)\b|\bas root\b", r.text):
        r.usernames.append("root")


def _has(pattern: str, text: str) -> bool:
    return re.search(pattern, text) is not None


def _find_filters(r: Route, catalog: Catalog) -> None:
    t = r.text
    # status: open means OPEN or INVESTIGATING
    if _has(r"\b(open|unresolved|not resolved|still open|ongoing|active|pending|outstanding)\b", t):
        r.statuses = ["OPEN", "INVESTIGATING"]
    elif _has(r"\binvestigating|under investigation\b", t):
        r.statuses = ["INVESTIGATING"]
    elif _has(r"\b(resolved|closed|fixed) (incidents?|alerts?|ones)\b|\b(incidents?|alerts?) (that|which) "
              r"(are|were|have been|got) (resolved|closed|fixed)\b", t):
        r.statuses = ["RESOLVED"]
    # severity: only when it is clearly the severity ("high CPU" is not a severity)
    for level in ("critical", "high", "medium", "low"):
        if _has(rf"\b{level}[- ]severity\b|\bseverity (of )?{level}\b|\b{level} (incidents?|alerts?)\b", t):
            r.severities.append(level.upper())
    # metrics
    for pattern, metric in METRIC_WORDS:
        if _has(pattern, t) and metric not in r.metric_fields:
            if metric == "NETWORK" and {"NETWORK_IN", "NETWORK_OUT"} & set(r.metric_fields):
                continue
            r.metric_fields.append(metric)
    if "NETWORK" in r.metric_fields:
        r.metric_fields[r.metric_fields.index("NETWORK"):r.metric_fields.index("NETWORK") + 1] = ["NETWORK_IN", "NETWORK_OUT"]
    # event types
    ssh = _has(r"\bssh\b|\bover ssh\b", t)
    dashboard = _has(r"\b(dashboard|infrasentinel|web ?site|portal|platform|sign(ed)? ?in|web login)\b", t)
    failed = _has(r"\b(fail(ed|ure|ures|ing)?|wrong|invalid|unsuccessful|denied|brute[- ]?force|guess(ing)?|attempts?|attack(s|ed)?)\b", t)
    success = _has(r"\b(success(ful|fully)?|logged ?in|log ?in successfully|got in|accepted)\b", t)
    if _has(r"\b(sudo|root commands?|privileged commands?|ran with root|commands? (run|ran|executed))\b", t) or \
            _has(r"\brun with sudo\b|\bsudo\b", t):
        r.event_types.append("SUDO_COMMAND")
    login = _has(r"\b(log(ged)? ?in|logins?|sign(ed)? ?in|passwords?|brute[- ]?force|attempts?|attack(s|ed)?)\b", t)
    if login or ssh:
        kinds = []
        if failed:
            kinds.append("FAILURE")
        if success or not failed:
            kinds.append("SUCCESS")
        if ssh or not dashboard:
            r.event_types += [f"SSH_LOGIN_{k}" for k in kinds]
        if dashboard:
            r.event_types += [f"AUTH_LOGIN_{k}" for k in kinds]
    if _has(r"\b(api requests?|api calls?|requests? (to|per)|api abuse|api usage)\b", t):
        r.event_types.append("API_REQUEST")
    if _has(r"\bpassword resets?\b|\breset (my|the|a)? ?password\b", t):
        r.event_types += ["PASSWORD_RESET_REQUESTED", "PASSWORD_RESET_COMPLETED"]
    r.event_types = list(dict.fromkeys(r.event_types))
    # which rules' incidents
    filters = []
    if _has(r"\b(heartbeats?|offline|went down|go(es)? down|is down|stopped reporting|stop(ped)? reporting|"
            r"not reporting|stop(ped)? sending|not sending|crash(es|ed)?|unreachable|no data)\b", t):
        filters.append(RuleFilter(rule_type="HEARTBEAT_MISSING"))
    if _has(r"\b(anomal(y|ies|ous)|lstm|unusual(ly)?|abnormal|strange behaviou?r|reconstruction error)\b", t):
        filters.append(RuleFilter(rule_type="ANOMALY_DETECTION"))
    if _has(r"\b(brute[- ]?force|password guessing|guess(ing)? passwords?|ssh attacks?|login attacks?)\b", t):
        if ssh or not dashboard:
            filters.append(RuleFilter(event_type="SSH_LOGIN_FAILURE"))
        if dashboard or _has(r"\blogin brute", t):
            filters.append(RuleFilter(event_type="AUTH_LOGIN_FAILURE"))
    if _has(r"\bcredential stuffing\b", t):
        filters.append(RuleFilter(rule_type="CREDENTIAL_STUFFING"))
    if _has(r"\b(api abuse|too many (api )?requests)\b", t):
        filters.append(RuleFilter(event_type="API_REQUEST"))
    if _has(r"\b(root[- ]access|unauthori[sz]ed (root|access|sudo)|privileged access|unapproved users?|"
            r"out of hours|outside (business|office) hours)\b", t) or "SUDO_COMMAND" in r.event_types:
        filters.append(RuleFilter(rule_type="UNUSUAL_ACCESS"))
    for metric in r.metric_fields:
        if _has(r"\b(high|max(ed)? out|spikes?|peaked|overload(ed)?|full|exhausted|threshold)\b", t) or \
                _has(_INCIDENT_WORDS, t):
            filters.append(RuleFilter(rule_type="METRIC_THRESHOLD", metric_field=metric))
    r.rule_filters = list(dict.fromkeys(filters))
    # rules named in the question, e.g. "the Login Brute-Force rule"
    key_text = _key(t)
    r.rules = [rule for rule in catalog.rules if len(_key(rule.name)) >= 6 and _key(rule.name) in key_text]
    # what is asked for
    if _has(r"\b(how many|number of|count|total|how often|how many times)\b", t):
        r.aggregate = "count"
    if _has(r"\b(average|avg|mean)\b", t):
        r.aggregate = "avg"
    elif _has(r"\b(peak|max(imum)?|highest|max(ed)? out|top)\b", t):
        r.aggregate = "max"
    elif _has(r"\b(min(imum)?|lowest)\b", t):
        r.aggregate = "min"
    if _has(r"\bhow long\b|\bfor how many minutes\b|\bduration\b", t):
        r.aggregate = "duration"
    m = re.search(r"\b(?:above|over|exceeded|exceeding|more than|greater than|higher than)\s+(?:the\s+)?"
                  r"(\d{1,3}(?:\.\d+)?)\s*(?:%|percent)", t)
    if m and float(m.group(1)) <= 100:
        r.above = float(m.group(1))


# Things InfraSentinel never records: a plain decline, no tools, no LLM.
_NOT_RECORDED = (r"\b(customers?|clients?|users? affected|revenue|cost(s|ed)?|money|price|salary|budget|"
                 r"on[- ]call|engineers?|technicians?|who was responsible|blame|temperature|weather|humidity|"
                 r"power (usage|consumption)|electricity|fan speed|gpu)\b")
# A follow-up may start with a connector: "and restart it", "ok, block that ip".
_ACTION = (r"^((and|also|then|so|but|ok|okay),? )?(please |can you |could you |would you |kindly )?(block|ban|unblock|restart|reboot|kill|delete|remove|"
           r"shut ?down|stop|start|disable|enable|run|execute|install|uninstall|resolve|close|reopen|acknowledge|"
           r"create|add|update|change|reset|deploy|patch|isolate|quarantine)\b")


def _intents(r: Route) -> list[str]:
    t = r.text
    if _has(_ACTION, t):
        r.decline = "action_request"
        return ["action_request"]
    if _has(_NOT_RECORDED, t):
        r.decline = "not_recorded"
        return ["not_recorded"]

    intents: list[str] = []
    incident_word = _has(_INCIDENT_WORDS, t)
    why = _has(r"\b(why|cause[ds]?|caused|reason|triggered|trigger|explain|details?|what was .* about|"
               r"how was it (resolved|fixed)|how far above|threshold|is it resolved|was it resolved|how long was it)\b", t)
    status_now = r.time is not None and r.time.kind == "now"
    server_state = _has(r"\b(heartbeats?|online|offline|back up|up and running|reachable|alive|status of|"
                        r"not sending|not reporting|stopped sending|stopped reporting|stop sending|stop reporting|"
                        r"is it back|running)\b", t)
    metric_value = bool(r.metric_fields) and (
        _has(r"\b(usage|utili[sz]ation|average|avg|mean|peak|max(imum)?|min(imum)?|lowest|highest|percent|%|"
             r"how much|current(ly)?|right now|value|level|reading|metrics?|load)\b", t)
        or status_now)
    metrics_gap = _has(r"\b(stop(ped)? sending metrics|no metrics|without metrics|missing metrics|gaps?)\b", t)

    if _has(r"\b(most|least|per server|by server|by severity|by rule|each server|every server|breakdown|ranking|rank)\b", t) \
            and _has(r"\b(incidents?|alerts?|problems?)\b", t):
        intents.append("incident_stats")
    if why and (incident_word or r.rules or r.rule_filters or _has(r"\bit\b", t)):
        intents.append("incident_detail")
    if r.ips or r.usernames or (r.event_types and not (incident_word and not _has(
            r"\b(who|which ip|what ip|ips?|users?|commands?|how many (attempts|commands|logins|requests))\b", t))):
        intents.append("security_events")
    if metrics_gap or (metric_value and not (incident_word and not status_now)):
        intents.append("metric_summary")
    if server_state and (status_now or _has(r"\b(heartbeats?|is it back|right now|currently|at the moment)\b", t)) \
            and not (incident_word and not status_now) and not metrics_gap:
        intents.append("server_status")
    about_incidents = incident_word or r.statuses or r.severities or r.rules or r.rule_filters or \
        (r.time is not None and r.time.kind != "now" and not intents)
    if about_incidents and ("incident_detail" not in intents or not why):
        intents.append("incident_list")
    if _has(r"\brules?\b", t) and _has(r"\b(what does|check(s)?|conditions?|thresholds? (of|for)|how does|configured|"
                                       r"list (the |all )?rules|which rules|rules? (are )?(active|enabled))\b", t) \
            and not incident_word:
        intents.append("rule_info")
    return list(dict.fromkeys(intents)) or ["general"]
