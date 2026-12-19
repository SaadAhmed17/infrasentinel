"""Tool results turned into evidence items for the prompt (R3).

Every record the tools return becomes its own item with its record type and id (INCIDENT, EVENT,
SERVER, RULE), so the evaluation can score retrieval and answers can cite records. Counts, averages,
gaps and other numbers computed by the database become CALCULATED items, which name what they cover
but are not records; the evaluation leaves them out of the Recall/MRR ranking (PROTOCOL.md amendment
of 2026-12-14).

All text is redacted (emails masked, secrets removed), control characters are stripped, and long
values are cut. The text is still untrusted: a sudo command or a username was typed on a monitored
server, so assistant/prompt.py wraps every item as untrusted data.

Times are shown in the user's timezone with UTC in brackets: "2026-12-13 16:41 PKT (11:41 UTC)".
"""

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from assistant.documents import details_text, rule_document
from assistant.redact import redact
from assistant.tools import GAP_SECONDS, NONE_FOUND, NOT_VISIBLE, ToolResult

INCIDENT, EVENT, SERVER, RULE, CALCULATED = "INCIDENT", "EVENT", "SERVER", "RULE", "CALCULATED"
RUNBOOK = "RUNBOOK"  # a part of a shared runbook, found by the hybrid search (assistant/context.py)
ITEM_CHARS = 600  # one item's text is cut to this length, marked "[truncated]"
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


@dataclass
class Evidence:
    id: str  # E1, E2, ... in prompt order
    type: str
    source_id: str | None  # the record's id; None for CALCULATED
    source: str  # the tool, or "search" for the incident search
    label: str
    text: str
    covers: list[str] = field(default_factory=list)  # CALCULATED: ids of the records it summarises

    @property
    def calculated(self) -> bool:
        return self.type == CALCULATED

    def key(self) -> tuple[str, str] | None:
        """(type, id) for retrieval scoring; None for CALCULATED items (not ranked)."""
        return None if self.calculated else (self.type, self.source_id)


def clean(text) -> str:
    text = _CONTROL.sub(" ", redact(str(text)) if text is not None else "")
    return text if len(text) <= ITEM_CHARS else text[:ITEM_CHARS - 12].rstrip() + " [truncated]"


def when(value, tz: str) -> str:
    """A stored UTC time as '2026-12-13 16:41 PKT (11:41 UTC)'."""
    if value in (None, ""):
        return "unknown time"
    dt = datetime.fromisoformat(str(value).replace(" UTC", "").replace("Z", ""))
    dt = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    local = dt.astimezone(ZoneInfo(tz))
    return f"{local.strftime('%Y-%m-%d %H:%M %Z')} ({dt.strftime('%H:%M')} UTC)"


def _scope_text(scope: dict, tz: str) -> str:
    parts = []
    if scope.get("asked"):
        parts.append(f"period: {scope['asked']}")
    if scope.get("from") and scope.get("to"):
        parts.append(f"searched {when(scope['from'], tz)} to {when(scope['to'], tz)}")
    if scope.get("clipped"):
        parts.append(f"the period was shortened to the last {scope['limit']} (the limit for this search)")
    for key in ("servers", "statuses", "severities", "rules", "types", "usernames", "ips", "metrics"):
        value = scope.get(key)
        if value and value != "all":
            parts.append(f"{key}: {', '.join(value) if isinstance(value, list) else value}")
    kinds = scope.get("ruleKinds")
    if kinds:
        parts.append("rule kinds: " + ", ".join("/".join(str(v) for v in k.values()) for k in kinds))
    return "; ".join(parts)


def _counts(entries: list[dict], tz: str, times: bool = False) -> str:
    out = []
    for e in entries:
        text = f"{e['key'] if e['key'] is not None else 'none'} {e['count']}"
        if times and e.get("first"):
            text += f" (first {when(e['first'], tz)}, last {when(e['last'], tz)})"
        out.append(text)
    return ", ".join(out) or "none"


def build(results: list[ToolResult], tz: str) -> list[Evidence]:
    """Evidence items in prompt order: for each tool, its calculated summary, then its records."""
    items: list[Evidence] = []

    def add(type_, source_id, source, label, text, covers=()):
        items.append(Evidence("", type_, source_id, source, clean(label), clean(text), list(covers)))

    for res in results:
        scope = _scope_text(res.scope, tz)
        if res.status == NOT_VISIBLE:
            add(CALCULATED, None, res.tool, f"{res.tool}: not visible",
                f"Not visible: the assistant cannot read {res.tool.replace('_', ' ')} here "
                f"({res.scope.get('reason', 'no access')}). Say that this data cannot be seen, not that there is none.")
            continue
        if res.tool == "incidents":
            _incidents(res, scope, tz, add)
        elif res.tool == "open_incidents":
            _incidents(res, scope, tz, add, title="Unresolved incidents")
        elif res.tool == "events":
            _events(res, scope, tz, add)
        elif res.tool == "metrics":
            _metrics(res, scope, tz, add)
        elif res.tool == "server_status":
            _servers(res, tz, add)
        elif res.tool == "rules":
            for rule in res.data:
                doc = rule_document({**rule, "organizationId": None})
                add(RULE, rule["id"], "rules", f"Rule {rule['name']}", doc.content)
            if not res.data:
                add(CALCULATED, None, "rules", "Rules: none found", "None found: no live rule matches.")
    for n, item in enumerate(items, start=1):
        item.id = f"E{n}"
    return items


def _unit(field: str) -> str:
    return "" if field in ("PROCESS_COUNT", "LOAD_AVERAGE", "NETWORK_IN", "NETWORK_OUT", "DISK_READ_RATE",
                           "DISK_WRITE_RATE") else " %"


def _num(value) -> str:
    """A number as stored, without float noise and never in scientific notation:
    0.012986000000000001 -> 0.012986, 81.0 -> 81, 9.2e-05 -> 0.000092."""
    text = format(float(value), ".10g")
    if "e" in text:
        text = f"{float(value):.12f}".rstrip("0").rstrip(".")
    return text


def _alert_items(alert: dict, incident_id: str, tz: str, add) -> None:
    """D46: the calculated items of one alert (tools.py, derived=True), each naming what it is."""
    server = alert.get("server")
    at = f"the alert at {when(alert['time'], tz)} (rule {alert['rule']}{f' on {server}' if server else ''})"
    margin = alert.get("margin")
    if margin:
        difference = float(margin["difference"])
        side = "above" if difference > 0 else "below" if difference < 0 else "equal to"
        text = (f"Calculated by the database from {at}: {margin['field']} {_num(margin['value'])} against the "
                f"threshold {_num(margin['threshold'])}: "
                + (f"{_num(abs(difference))} {side} the threshold" if difference else "equal to the threshold"))
        if margin.get("ratio") is not None:
            text += f", {_num(margin['ratio'])} times the threshold"
        add(CALCULATED, None, "incidents", "Alert value against threshold", text + ".", [incident_id])
    beyond = alert.get("beyond")
    if beyond:
        metric, unit = beyond["metric"], _unit(beyond["metric"])
        side = "below" if beyond["operator"] == "LESS_THAN" else "above"
        limit = f"the threshold {_num(beyond['threshold'])}{unit}"
        text = (f"Calculated by the database from the {metric} readings on {server} from {when(beyond['from'], tz)} "
                f"to {when(beyond['to'], tz)}: ")
        if not beyond["readings"]:
            text += "no readings were received in this period."
        else:
            text += f"{'lowest' if side == 'below' else 'peak'} {beyond['peak']}{unit}; "
            if beyond.get("firstBeyond"):
                text += (f"{side} {limit} for {beyond['minutes']} minutes in total, first reading {side} at "
                         f"{when(beyond['firstBeyond'], tz)}, last at {when(beyond['lastBeyond'], tz)}.")
            else:
                text += f"no reading was {side} {limit}."
            text += (f" This is the time the readings were {side} the threshold, not how long the incident was "
                     f"open. Each reading counts until the next (at most {GAP_SECONDS} s later), so it is accurate to "
                     "about one reading interval.")
        add(CALCULATED, None, "incidents", f"Time beyond threshold {server}", text, [incident_id])
    gap = alert.get("metricGap")
    if gap:
        text = "Estimated from missing metrics, not a measured outage: "
        if gap.get("lastBefore") is None:
            text += f"{server} sent no metrics before this alert, so the down time cannot be estimated."
        else:
            minutes = float(gap["minutes"])
            longer = (f" (about {minutes / 1440:.1f} days)" if minutes >= 1440
                      else f" (about {minutes / 60:.1f} hours)" if minutes >= 60 else "")
            if gap.get("ongoing"):
                text += (f"{server} sent no metrics from {when(gap['lastBefore'], tz)} up to the question time: "
                         f"{gap['minutes']} minutes so far{longer}")
            else:
                text += (f"{server} sent no metrics from {when(gap['lastBefore'], tz)} to "
                         f"{when(gap['firstAfter'], tz)}: {gap['minutes']} minutes{longer}")
            text += (f", around the heartbeat alert at {when(alert['time'], tz)}. InfraSentinel keeps no heartbeat "
                     "history, so this gap in metrics is the closest record of how long the server was down.")
        add(CALCULATED, None, "incidents", f"Down time estimate {server}", text, [incident_id])



def _incidents(res: ToolResult, scope: str, tz: str, add, title: str = "Incident counts") -> None:
    """The incidents tool, or the unresolved incidents of a general question (source open_incidents)."""
    d = res.data
    statuses = ", ".join(f"{k} {v}" for k, v in sorted(d["byStatus"].items())) or "none"
    summary = f"Calculated by the database: {d['total']} incident(s) match ({statuses}). {scope}."
    if res.status == NONE_FOUND:
        summary = f"None found: no incident matches. {scope}."
    for name, label in (("byServer", "per server"), ("byRule", "per rule"), ("bySeverity", "per severity"),
                        ("byDay", "per day")):
        if name in d:
            summary += f" Incidents {label}: {_counts(d[name], tz)}."
    if d["total"] > len(d["rows"]):
        summary += f" Only the newest {len(d['rows'])} are listed."
    add(CALCULATED, None, res.tool, title, summary, [r["id"] for r in d["rows"]])
    details = {x["incident"]["id"]: x for x in d.get("detail", [])}
    seen_events = set()
    for row in d["rows"]:
        text = _incident_text(row, tz)
        extra = details.get(row["id"])
        if extra:
            for alert in extra["alerts"]:
                server = f" on {alert['server']}" if alert.get("server") else ""
                text += (f" Alert {when(alert['time'], tz)}: rule {alert['rule']} ({alert['ruleType']}){server}: "
                         f"{details_text(alert.get('details'))}.")
        add(INCIDENT, row["id"], res.tool, f"Incident {row['title']}", text)
        for alert in (extra or {}).get("alerts", []):
            _alert_items(alert, row["id"], tz, add)
        for event in (extra or {}).get("events", []):
            if event["id"] not in seen_events:
                seen_events.add(event["id"])
                add(EVENT, event["id"], res.tool, f"Event {event['type']}",
                    "Around this incident: " + _event_text(event, tz))


def _incident_text(row: dict, tz: str) -> str:
    text = (f"Incident \"{row['title']}\", severity {row['severity']}, status {row['status']}, "
            f"opened {when(row['createdAt'], tz)}")
    if row.get("resolvedAt"):
        text += f", resolved {when(row['resolvedAt'], tz)} after {row['durationMinutes']} minutes (calculated)"
    servers, rules = ", ".join(row.get("servers") or []) or "none", ", ".join(row.get("rules") or []) or "none"
    return text + f". Servers: {servers}. Rules: {rules}."


def _event_text(e: dict, tz: str) -> str:
    parts = [when(e["time"], tz), e["type"]]
    if e.get("server"):
        parts.append(f"on {e['server']}")
    if e.get("username"):
        parts.append(f"user {e['username']}")
    if e.get("email"):
        parts.append(f"account {e['email']}")
    if e.get("ip"):
        parts.append(f"from {e['ip']}")
    if e.get("outcome"):
        parts.append(f"outcome {e['outcome']}")
    if e.get("method") or e.get("path"):
        parts.append(f"request {e.get('method') or ''} {e.get('path') or ''}".strip())
    text = ", ".join(parts)
    if e.get("command"):
        text += f"; command: {e['command']}"
    return text


def _events(res: ToolResult, scope: str, tz: str, add) -> None:
    d = res.data
    if res.status == NONE_FOUND:
        summary = f"None found: no security event matches. {scope}."
    else:
        summary = (f"Calculated by the database: {d['total']} security event(s) match. {scope}. "
                   f"By type: {_counts(d['byType'], tz, times=True)}. By user: {_counts(d['byUser'], tz)}. "
                   f"By IP: {_counts(d['byIp'], tz, times=True)}. By server: {_counts(d['byServer'], tz)}.")
        if d["total"] > len(d["rows"]):
            summary += f" Only the newest {len(d['rows'])} are listed."
    if any(t.startswith("AUTH_") for t in res.scope.get("types", [])):
        summary += (" Sign-in attempts for accounts that do not exist are not linked to any organization, "
                    "so they cannot be seen here.")
    add(CALCULATED, None, "events", "Security event counts", summary, [r["id"] for r in d.get("rows", [])])
    for change in d.get("changes", []):  # D46
        add(CALCULATED, None, "events", "Gap between event types",
            f"Calculated by the database: on {change.get('server') or 'events with no server'}, {change['toType']} at "
            f"{when(change['toTime'], tz)}{_who(change.get('toUser'), change.get('toIp'))} came {change['minutes']} "
            f"minutes ({change['seconds']} seconds) after the last {change['fromType']} before it, at "
            f"{when(change['fromTime'], tz)}{_who(change.get('fromUser'), change.get('fromIp'))}.",
            [change["fromId"], change["toId"]])
    for row in d.get("rows", []):
        add(EVENT, row["id"], "events", f"Event {row['type']}", _event_text(row, tz))


def _who(user, ip) -> str:
    parts = [f"user {user}" if user else "", f"from {ip}" if ip else ""]
    return f" ({', '.join(p for p in parts if p)})" if any(parts) else ""


def _metrics(res: ToolResult, scope: str, tz: str, add) -> None:
    unit = _unit
    for server in res.data:
        if not server["readings"]:
            text = f"No readings: no metrics were received from {server['server']} in this period. {scope}."
            if server.get("latest"):
                text += f" Its last reading before then was at {when(server['latest']['time'], tz)}."
            else:
                text += " It has never sent a reading."
            add(CALCULATED, None, "metrics", f"Metrics {server['server']}", text, [server["serverId"]])
            continue
        stats = "; ".join(
            f"{f} average {v['avg']}{unit(f)}, maximum {v['max']}{unit(f)}, minimum {v['min']}{unit(f)}"
            for f, v in (server["stats"] or {}).items())
        text = (f"Calculated by the database for {server['server']}: {server['readings']} readings from "
                f"{when(server['firstReading'], tz)} to {when(server['lastReading'], tz)}. {stats}. {scope}.")
        above = server.get("above")
        if above:
            text += (f" Time with {above['metric']} above {above['threshold']}{unit(above['metric'])}: "
                     f"{above['minutes']} minutes")
            text += (f" (first {when(above['firstAbove'], tz)}, last {when(above['lastAbove'], tz)})."
                     if above.get("firstAbove") else ".")
        if server["gaps"]:
            gaps = ", ".join(f"{when(g['from'], tz)} to {when(g['to'], tz)} ({g['minutes']} minutes)"
                             for g in server["gaps"])
            text += (f" Gaps with no metrics longer than {res.scope['gapSeconds']} s: {server['gapMinutes']} "
                     f"minutes in total; longest: {gaps}.")
        else:
            text += f" No gap without metrics longer than {res.scope['gapSeconds']} s."
        latest = server.get("latest")
        if latest:
            values = ", ".join(f"{k} {v}{unit(k)}" for k, v in latest.items() if k != "time")
            text += f" Latest reading at {when(latest['time'], tz)}: {values}."
        add(CALCULATED, None, "metrics", f"Metrics {server['server']}", text, [server["serverId"]])
    if res.status == NONE_FOUND:
        add(CALCULATED, None, "metrics", "Metrics: no server", "None found: no matching server.")


def _servers(res: ToolResult, tz: str, add) -> None:
    add(CALCULATED, None, "server_status", "Server status",
        f"Server status as of {when(res.scope['at'], tz)}. InfraSentinel keeps only each server's last "
        "heartbeat, not a history: past outages appear as heartbeat incidents and as gaps in metrics.",
        [s["id"] for s in res.data])
    for s in res.data:
        text = f"Server {s['name']}: stored status {s['status']}"
        if s.get("lastHeartbeat"):
            text += (f", last heartbeat {when(s['lastHeartbeat'], tz)}, {s['secondsSinceHeartbeat']} seconds "
                     f"before the time above (calculated)")
        else:
            text += ", it has never sent a heartbeat"
        if s.get("offlineSince"):
            text += f", offline since its last heartbeat at {when(s['offlineSince'], tz)}"
        if s.get("statusStale"):
            text += (f". The stored status says ONLINE, but the last heartbeat is older than "
                     f"{res.scope['staleAfterSeconds']} s: the status is not being updated, so the server may be "
                     f"down or the platform may have stopped checking")
        if s.get("openHeartbeatIncidents"):
            text += f". Open heartbeat incidents: {len(s['openHeartbeatIncidents'])}"
        add(SERVER, s["id"], "server_status", f"Server {s['name']}", text + ".")


def search_items(rows: list[tuple], start: int, live_status) -> list[Evidence]:
    """Incidents found by the current assistant's search (rag.retrieve_incidents rows: id, content,
    title, severity, status, distance), as INCIDENT items numbered after the tools' items.
    live_status(content, status) puts the incident's current status into its stored summary."""
    return [Evidence(f"E{start + n}", INCIDENT, row[0], "search", clean(f"Incident {row[2]}"),
                     clean(live_status(row[1], row[4])))
            for n, row in enumerate(rows, start=1)]
