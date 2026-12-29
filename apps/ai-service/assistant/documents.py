"""The assistant's knowledge documents: one per incident (with its alerts), one per rule, and the
chunks of the shared runbooks. They are stored in "KnowledgeDocument" by the indexer
(assistant/indexer.py) and searched by the new pipeline (D37).

Every document is redacted when it is built, before it is embedded or stored: emails are masked
and secrets replaced (assistant/redact.py). IP addresses and usernames are kept, because they are
what an investigation is about, and they also go into `identifiers` for exact matching.
"""

import hashlib
import ipaddress
import json
import re
from dataclasses import dataclass, field
from datetime import datetime

from assistant.redact import redact

# Bump DOC_VERSION when the text a builder produces changes: every document is then re-embedded
# once on the next sync, because its hash changes.
DOC_VERSION = 1
EMBEDDING_MODEL = "all-MiniLM-L6-v2"

INCIDENT, RULE, RUNBOOK = "INCIDENT", "RULE", "RUNBOOK"


@dataclass
class Document:
    organization_id: str | None  # None only for shared runbooks
    source_type: str
    source_id: str
    title: str
    content: str
    chunk_index: int = 0
    server_ids: list[str] = field(default_factory=list)
    rule_types: list[str] = field(default_factory=list)
    identifiers: list[str] = field(default_factory=list)
    severity: str | None = None
    status: str | None = None
    occurred_at: datetime | None = None

    @property
    def content_hash(self) -> str:
        """Changes when the text, the builder version or the embedding model changes."""
        text = "\n".join([str(DOC_VERSION), EMBEDDING_MODEL, self.title, self.content])
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    @property
    def key(self) -> tuple[str, str, int]:
        return self.source_type, self.source_id, self.chunk_index


# --- identifiers ---------------------------------------------------------------------------------

_IPV4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
_IPV6_CANDIDATE = re.compile(r"(?<![0-9A-Za-z:])[0-9A-Fa-f:]*:[0-9A-Fa-f:]+(?![0-9A-Za-z:])")
USERNAME_KEYS = ("username", "user")


def ip_addresses(text: str) -> list[str]:
    """Valid IPv4 and IPv6 addresses in the text, normalised (e.g. 2001:db8::1)."""
    found = []
    for candidate in _IPV4.findall(text) + _IPV6_CANDIDATE.findall(text):
        try:
            address = ipaddress.ip_address(candidate)
        except ValueError:
            continue
        if isinstance(address, ipaddress.IPv6Address) and candidate.count(":") < 2:
            continue
        found.append(address.compressed)
    return found


def _usernames(details: dict) -> list[str]:
    names = [details.get(k) for k in USERNAME_KEYS]
    if details.get("groupByField") in USERNAME_KEYS:
        names.append(details.get("groupValue"))
    return [n.strip().lower() for n in names if isinstance(n, str) and n.strip()]


def _unique(values) -> list[str]:
    return sorted({v for v in values if v})


# --- incidents -----------------------------------------------------------------------------------

# Keys in alert details that only help the platform itself, not a person reading the incident.
_SKIPPED_DETAIL_KEYS = {"eventId", "lastSeenAt", "autoResolvedAt"}
_DETAIL_ORDER = ("username", "groupByField", "groupValue", "eventType", "count", "command", "reason",
                 "outcome", "email", "ipAddresses", "distinctIpCount", "totalFailures", "metricField",
                 "value", "threshold", "reconstructionError", "detectionMethod", "lastHeartbeat",
                 "secondsSinceLastHeartbeat", "lastEventAt")


def utc_minute(value) -> str:
    """2026-12-13 11:37 UTC (the database stores UTC without a zone)."""
    if value is None:
        return "unknown time"
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return value.strftime("%Y-%m-%d %H:%M UTC")


def _value_text(value) -> str:
    if isinstance(value, float):
        return f"{value:.4g}"
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def details_text(details) -> str:
    """Alert details as 'key value; key value', known keys first, platform-only keys left out."""
    if not isinstance(details, dict):
        return _value_text(details) if details else ""
    keys = [k for k in _DETAIL_ORDER if k in details]
    keys += sorted(k for k in details if k not in _DETAIL_ORDER)
    return "; ".join(f"{k} {_value_text(details[k])}" for k in keys
                     if k not in _SKIPPED_DETAIL_KEYS and details[k] not in (None, "", [], {}))


def incident_document(incident: dict, alerts: list[dict]) -> Document:
    """incident: id, organizationId, title, severity, status, createdAt, resolvedAt.
    alerts (in time order): ruleName, ruleType, serverId, serverName, details, createdAt."""
    servers = _unique(a.get("serverName") for a in alerts)
    rule_names = _unique(a.get("ruleName") for a in alerts)
    resolved = f", resolved {utc_minute(incident['resolvedAt'])}" if incident.get("resolvedAt") else ""
    header = (f"Incident \"{incident['title']}\", severity {incident['severity']}, "
              f"status {incident['status']}, opened {utc_minute(incident['createdAt'])}{resolved}.")
    summary = (f"Servers: {', '.join(servers) if servers else 'none named'}. "
               f"Rules: {', '.join(rule_names) if rule_names else 'none'}. Alerts: {len(alerts)}.")
    lines = [header, summary]
    for alert in alerts:
        server = f" on server {alert['serverName']}" if alert.get("serverName") else ""
        text = details_text(alert.get("details"))
        lines.append(f"- {utc_minute(alert.get('createdAt'))}: rule \"{alert.get('ruleName')}\" "
                     f"({alert.get('ruleType')}){server}" + (f": {text}" if text else ""))
    content = redact("\n".join(lines))
    title = redact(incident["title"])
    identifiers = ip_addresses(content)
    for alert in alerts:
        if isinstance(alert.get("details"), dict):
            identifiers += _usernames(alert["details"])
    return Document(
        organization_id=incident["organizationId"], source_type=INCIDENT, source_id=incident["id"],
        title=title, content=content,
        server_ids=_unique(a.get("serverId") for a in alerts),
        rule_types=_unique(a.get("ruleType") for a in alerts),
        identifiers=_unique(redact(i) for i in identifiers),
        severity=incident["severity"], status=incident["status"], occurred_at=incident["createdAt"],
    )


# --- rules ---------------------------------------------------------------------------------------

def _rule_condition(rule: dict) -> str:
    kind = rule["ruleType"]
    if kind == "METRIC_THRESHOLD":
        sustained = f" sustained for {rule['durationSeconds']} s" if rule.get("durationSeconds") else ""
        return (f"Raises an alert when {rule.get('metricField')} is {rule.get('operator')} "
                f"{_value_text(rule.get('threshold'))}{sustained} on a server.")
    if kind == "EVENT_FREQUENCY":
        return (f"Raises an alert when more than {rule.get('maxCount')} {rule.get('eventType')} events "
                f"with the same {rule.get('groupByField')} occur within {rule.get('windowSeconds')} s.")
    if kind == "HEARTBEAT_MISSING":
        seconds = rule.get("durationSeconds")
        return ("Raises an alert when a server has sent no heartbeat"
                + (f" for {seconds} s." if seconds else " for the configured time."))
    if kind == "CREDENTIAL_STUFFING":
        return (f"Raises an alert when one account has failed logins from several IP addresses "
                f"(at least {rule.get('maxCount')} within {rule.get('windowSeconds')} s) followed by a "
                f"successful login.")
    if kind == "ANOMALY_DETECTION":
        return ("Raises an alert when the LSTM autoencoder's reconstruction error for a server's "
                "recent metrics is above its threshold.")
    if kind == "UNUSUAL_ACCESS":
        parts = []
        if rule.get("approvedUsernames"):
            parts.append(f"by a user not in the approved list ({rule['approvedUsernames']})")
        if rule.get("businessHourStartUTC") is not None and rule.get("businessHourEndUTC") is not None:
            parts.append(f"outside business hours {rule['businessHourStartUTC']:02d}:00-"
                         f"{rule['businessHourEndUTC']:02d}:00 UTC")
        return "Raises an alert for each sudo command " + (" or ".join(parts) or "that matches the rule") + "."
    return "Raises alerts of this type."


def rule_document(rule: dict) -> Document:
    """rule: the Rule row (id, organizationId, name, ruleType, isActive, severity and its settings)."""
    state = "active" if rule.get("isActive") else "inactive"
    content = redact(f"Rule \"{rule['name']}\" ({rule['ruleType']}), severity {rule.get('severity')}, {state}. "
                     f"{_rule_condition(rule)}")
    approved = [u.strip().lower() for u in (rule.get("approvedUsernames") or "").split(",") if u.strip()]
    return Document(
        organization_id=rule["organizationId"], source_type=RULE, source_id=rule["id"],
        title=redact(rule["name"]), content=content, rule_types=[rule["ruleType"]],
        identifiers=_unique(approved), severity=rule.get("severity"), status=state.upper(),
    )


# --- runbooks ------------------------------------------------------------------------------------

def runbook_documents(slug: str, markdown: str) -> list[Document]:
    """One shared document per '## ' section of a runbook (the text before the first section is
    the introduction). The title names the runbook and the section."""
    lines = markdown.replace("\r\n", "\n").strip().split("\n")
    name = lines[0].lstrip("# ").strip() if lines and lines[0].startswith("# ") else slug
    body = lines[1:] if lines and lines[0].startswith("# ") else lines
    sections: list[tuple[str, list[str]]] = [("Overview", [])]
    for line in body:
        if line.startswith("## "):
            sections.append((line[3:].strip(), []))
        else:
            sections[-1][1].append(line)
    docs = []
    for heading, text in sections:
        text = "\n".join(text).strip()
        if not text:
            continue
        docs.append(Document(
            organization_id=None, source_type=RUNBOOK, source_id=slug, chunk_index=len(docs),
            title=redact(f"{name}: {heading}"), content=redact(text),
            identifiers=_unique(ip_addresses(text)),
        ))
    return docs
