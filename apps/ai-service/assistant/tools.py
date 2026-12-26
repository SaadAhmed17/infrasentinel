"""Read-only database tools of the new pipeline (R3): incidents, events, metrics, server status and
rules, plus the organization's catalog of servers and rules for the router.

Safety (D42):
- Every tool is a fixed SQL template written here. Values from the question (server ids, IPs,
  usernames, times, statuses) are only ever psycopg2 parameters; column names come only from the
  fixed maps below. There is no text-to-SQL and the LLM never chooses a tool.
- The tools a question needs run as ONE statement (one round trip): their parts are CTEs, returned
  together with json_build_object. The statement runs read-only (transaction_read_only), with the
  statement timeout of assistant/db.py, on the restricted role with the organization set, so
  row-level security limits every table; each part also filters by organization explicitly.
- Times are parameters (as_of), never the database's NOW(), so the evaluation can fix the clock.
- Every part has a LIMIT, and time windows are clipped (the result says so).

Numbers come from SQL: counts, averages, maxima, gaps and durations are computed here, and the
model is told to copy them, not to calculate (assistant/prompt.py).

Calculated items of D46 (derived=True; configuration C4.2), in the same statement:
- events: the gap at each change of event type on a server (the last event of one type, the next of
  another), the newest CHANGE_LIMIT;
- an incident's alerts: the alert's value against its threshold; for a metric-threshold alert, the
  peak and the time the server's readings were really beyond the threshold; for a heartbeat alert,
  the gap in the server's metrics around it (an estimate of the down time: no heartbeat history is
  kept);
- incidents found by an IP get their alert details.
A value is compared only when the alert holds a JSON number, so other text can never break the
statement, and metrics are read only for a server of the organization.
"""

from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone

import psycopg2

from assistant.router import Catalog, Route, RuleRef, ServerRef

READ_ONLY = "SET LOCAL transaction_read_only = on; "

ROW_LIMIT = 20  # rows a list returns (the counts are always exact)
GROUP_LIMIT = 10  # entries per grouped count
DETAIL_INCIDENTS = 3
DETAIL_EVENTS = 10
EVENT_CONTEXT = timedelta(minutes=15)  # events around an incident's alerts
COMMAND_CHARS = 200  # a sudo command line is cut to this length (it is attacker-controlled text)

EVENTS_DEFAULT = timedelta(hours=24)
EVENTS_MAX = timedelta(days=90)
EVENTS_MAX_FILTERED = timedelta(days=365)  # with an IP or a username the query is selective
METRICS_DEFAULT = timedelta(hours=1)
METRICS_NOW = timedelta(minutes=10)
METRICS_MAX = timedelta(days=31)
GAP_SECONDS = 60  # no reading for longer than this is a gap (a server is OFFLINE after 60 s)
STALE_STATUS_SECONDS = 90  # ONLINE with an older heartbeat: the status is not being updated
CHANGE_LIMIT = 3  # gaps between event types sent (D46)
BEYOND_BEFORE = timedelta(minutes=10)  # readings read before an alert, besides the rule's duration (D46)
BEYOND_LONGEST = timedelta(hours=6)  # readings read after an alert, at most (D46)

# Metric fields (router) to "Metric" columns. Never built from user text.
METRIC_COLUMNS = {
    "CPU_USAGE": "cpuUsage", "MEM_USAGE": "memUsage", "DISK_USAGE": "diskUsage",
    "NETWORK_IN": "networkIn", "NETWORK_OUT": "networkOut", "DISK_READ_RATE": "diskReadRate",
    "DISK_WRITE_RATE": "diskWriteRate", "PROCESS_COUNT": "processCount", "LOAD_AVERAGE": "loadAverage",
}
DEFAULT_METRICS = ("CPU_USAGE", "MEM_USAGE", "DISK_USAGE")
EVENT_TYPES = ("SSH_LOGIN_FAILURE", "SSH_LOGIN_SUCCESS", "SUDO_COMMAND", "AUTH_LOGIN_FAILURE",
               "AUTH_LOGIN_SUCCESS", "API_REQUEST", "PASSWORD_RESET_REQUESTED", "PASSWORD_RESET_COMPLETED",
               "AUTH_EMAIL_VERIFIED")
STATUSES = ("OPEN", "INVESTIGATING", "RESOLVED")
SEVERITIES = ("LOW", "MEDIUM", "HIGH", "CRITICAL")
RULE_TYPES = ("METRIC_THRESHOLD", "EVENT_FREQUENCY", "HEARTBEAT_MISSING", "CREDENTIAL_STUFFING",
              "ANOMALY_DETECTION", "UNUSUAL_ACCESS")

# Result states, stated by the answer (assistant/prompt.py).
OK, NONE_FOUND, NOT_VISIBLE, NO_READINGS = "ok", "none_found", "not_visible", "no_readings"


@dataclass
class ToolResult:
    tool: str
    status: str
    scope: dict  # what was searched: window, servers, filters, whether the window was clipped
    data: dict | list = field(default_factory=dict)


class _Part:
    """One tool's share of the statement: CTEs, the expression returned under its name, parameters."""

    def __init__(self, name: str, expr: str, params: dict, ctes: list[str] | None = None, uses_events=False,
                 scope: dict | None = None):
        self.name, self.expr, self.params, self.ctes = name, expr, params, ctes or []
        self.uses_events, self.scope = uses_events, scope or {}


Part = _Part  # for callers that add their own part to the statement (assistant/pipeline.py)


# --- catalog (for the router) ---------------------------------------------------------------------

CATALOG_SQL = READ_ONLY + """SELECT json_build_object(
  'servers', (SELECT coalesce(json_agg(json_build_object('id', s.id, 'name', s.name, 'hostname', s.hostname)
                                       ORDER BY s.name), '[]')
              FROM "Server" s WHERE s."organizationId" = %(org)s),
  'rules', (SELECT coalesce(json_agg(json_build_object('id', r.id, 'name', r.name, 'ruleType', r."ruleType",
                                     'eventType', r."eventType", 'metricField', r."metricField") ORDER BY r.name), '[]')
            FROM "Rule" r WHERE r."organizationId" = %(org)s AND r."deletedAt" IS NULL))"""


def load_catalog(fetch, org_id: str) -> Catalog:
    """fetch(sql, params) -> rows. The organization's servers and live rules."""
    data = fetch(CATALOG_SQL, {"org": org_id})[0][0]
    return Catalog(
        servers=tuple(ServerRef(s["id"], s["name"], s.get("hostname")) for s in data["servers"]),
        rules=tuple(RuleRef(r["id"], r["name"], r["ruleType"], r.get("eventType"), r.get("metricField"))
                    for r in data["rules"]))


# --- helpers ----------------------------------------------------------------------------------------

def _naive(dt: datetime | None) -> datetime | None:
    return None if dt is None else dt.astimezone(timezone.utc).replace(tzinfo=None)


def _iso(dt: datetime | None) -> str | None:
    return None if dt is None else dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _window(route: Route, as_of: datetime, default: timedelta, longest: timedelta,
            now_window: timedelta | None = None) -> tuple[datetime, datetime, dict]:
    """(start, end, scope) for a tool that must have a bounded window."""
    t = route.time
    end = as_of
    if t is None:
        start, how = as_of - default, f"default: the last {_span(default)}"
    elif t.kind == "now":
        start, how = as_of - (now_window or default), f"now: the last {_span(now_window or default)}"
    elif t.kind == "all_time":
        start, how = as_of - longest, "all time"
    else:
        start, end, how = t.start, min(t.end, as_of), t.label()
    clipped = end - start > longest
    if clipped:
        start = end - longest
    return start, end, {"from": _iso(start), "to": _iso(end), "asked": how, "clipped": clipped,
                        "limit": _span(longest) if clipped else None}


def _span(delta: timedelta) -> str:
    seconds = int(delta.total_seconds())
    for unit, size in (("day", 86400), ("hour", 3600), ("minute", 60)):
        if seconds % size == 0 and seconds >= size:
            n = seconds // size
            return f"{n} {unit}{'s' if n != 1 else ''}"
    return f"{seconds} seconds"


def _ids(values) -> tuple[bool, list[str]]:
    """(all, ids): no ids given means no filter."""
    values = [v for v in values if v]
    return (not values, values)


# --- incidents ----------------------------------------------------------------------------------------

def _incident_filters(route: Route, as_of: datetime, p: str) -> tuple[str, dict, dict]:
    """The WHERE clause shared by incident list, stats and detail, its parameters and its scope."""
    t = route.time
    start = end = None
    if t is not None and t.kind == "period":
        start, end = t.start, min(t.end, as_of)
    statuses = [s for s in route.statuses if s in STATUSES]
    severities = [s for s in route.severities if s in SEVERITIES]
    servers_all, servers = _ids(s.id for s in route.servers)
    rule_ids = [r.id for r in route.rules]
    params = {f"{p}asof": _naive(as_of), f"{p}start": _naive(start), f"{p}end": _naive(end),
              f"{p}st_all": not statuses, f"{p}st": statuses, f"{p}sev_all": not severities, f"{p}sev": severities,
              f"{p}srv_all": servers_all, f"{p}srv": servers, f"{p}rule_ids": rule_ids,
              f"{p}ip_all": not route.ips, f"{p}ip_like": [f"%{ip}%" for ip in route.ips]}
    rule_terms = [f'r.id = ANY(%({p}rule_ids)s::text[])']
    for n, f in enumerate(route.rule_filters):
        params[f"{p}rf{n}_type"] = f.rule_type if f.rule_type in RULE_TYPES else None
        params[f"{p}rf{n}_event"] = f.event_type if f.event_type in EVENT_TYPES else None
        params[f"{p}rf{n}_metric"] = f.metric_field if f.metric_field in METRIC_COLUMNS else None
        rule_terms.append(
            f'((%({p}rf{n}_type)s::text IS NULL OR r."ruleType"::text = %({p}rf{n}_type)s) '
            f'AND (%({p}rf{n}_event)s::text IS NULL OR r."eventType" = %({p}rf{n}_event)s) '
            f'AND (%({p}rf{n}_metric)s::text IS NULL OR r."metricField"::text = %({p}rf{n}_metric)s))')
    any_rule = bool(rule_ids or route.rule_filters)
    params[f"{p}rule_all"] = not any_rule
    where = f"""i."organizationId" = %(org)s AND i."createdAt" <= %({p}asof)s
      AND (%({p}start)s::timestamp IS NULL OR i."createdAt" >= %({p}start)s)
      AND (%({p}end)s::timestamp IS NULL OR i."createdAt" < %({p}end)s)
      AND (%({p}st_all)s OR i.status::text = ANY(%({p}st)s::text[]))
      AND (%({p}sev_all)s OR i.severity::text = ANY(%({p}sev)s::text[]))
      AND (%({p}srv_all)s OR EXISTS (SELECT 1 FROM "Alert" a WHERE a."incidentId" = i.id
                                     AND a."serverId" = ANY(%({p}srv)s::text[])))
      AND (%({p}rule_all)s OR EXISTS (SELECT 1 FROM "Alert" a JOIN "Rule" r ON r.id = a."ruleId"
                                      WHERE a."incidentId" = i.id AND ({' OR '.join(rule_terms)})))
      AND (%({p}ip_all)s OR EXISTS (SELECT 1 FROM "Alert" a WHERE a."incidentId" = i.id
                                    AND a.details::text LIKE ANY(%({p}ip_like)s::text[])))"""
    scope = {"from": _iso(start), "to": _iso(end) if end else _iso(as_of),
             "asked": t.label() if t is not None else "all incidents up to now",
             "statuses": statuses, "severities": severities, "servers": [s.name for s in route.servers],
             "rules": [r.name for r in route.rules],
             "ruleKinds": [{k: v for k, v in vars(f).items() if v} for f in route.rule_filters], "ips": route.ips}
    return where, params, scope


_INCIDENT_ROW = """json_build_object('id', i.id, 'title', i.title, 'severity', i.severity, 'status', i.status,
  'createdAt', i."createdAt", 'resolvedAt', i."resolvedAt",
  'durationMinutes', CASE WHEN i."resolvedAt" IS NOT NULL
                          THEN round((extract(epoch FROM i."resolvedAt" - i."createdAt") / 60)::numeric, 1) END,
  'servers', (SELECT coalesce(json_agg(DISTINCT s.name), '[]') FROM "Alert" a JOIN "Server" s ON s.id = a."serverId"
              WHERE a."incidentId" = i.id),
  'rules', (SELECT coalesce(json_agg(DISTINCT r.name), '[]') FROM "Alert" a JOIN "Rule" r ON r.id = a."ruleId"
            WHERE a."incidentId" = i.id))"""


def _list_fields(sel: str) -> list[str]:
    """The exact count, the count per status and the newest ROW_LIMIT rows of an incident selection."""
    return [
        f"'total', (SELECT count(*) FROM {sel})",
        ("'byStatus', (SELECT coalesce(json_object_agg(status, n), '{}') FROM "
         f"(SELECT status::text, count(*) n FROM {sel} GROUP BY 1) x)"),
        (f"'rows', (SELECT coalesce(json_agg({_INCIDENT_ROW} ORDER BY i.\"createdAt\" DESC), '[]') FROM "
         f"(SELECT * FROM {sel} ORDER BY \"createdAt\" DESC LIMIT {ROW_LIMIT}) i)"),
    ]


def _number(key: str) -> str:
    """An alert detail as a float, only when it is a JSON number (otherwise NULL, never an error)."""
    return f"CASE WHEN jsonb_typeof(a.details->'{key}') = 'number' THEN (a.details->>'{key}')::float8 END"


_METRIC_VALUE = ("CASE r.\"metricField\"::text "
                 + " ".join(f"WHEN '{field}' THEN m.\"{column}\"::float8" for field, column in METRIC_COLUMNS.items())
                 + " END")

# Per alert (D46): the numbers the calculated fields use. own: the alert's server is the organization's.
_ALERT_NUMBERS = f"""LEFT JOIN LATERAL (SELECT
      coalesce({_number('value')}, {_number('reconstructionError')}) AS v,
      CASE WHEN {_number('value')} IS NOT NULL THEN 'value'
           WHEN {_number('reconstructionError')} IS NOT NULL THEN 'reconstructionError' END AS field,
      {_number('threshold')} AS th,
      coalesce({_number('threshold')}, r.threshold) AS limit_,
      coalesce(r.operator::text, 'GREATER_THAN') AS op,
      coalesce(s."organizationId" = %(org)s, false) AS own,
      a."createdAt" - make_interval(secs => r."durationSeconds") - %(in_before)s AS w_from,
      least(coalesce(i."resolvedAt", %(in_asof)s), a."createdAt" + %(in_longest)s, %(in_asof)s) AS w_to) n ON true"""

_ALERT_CALCULATED = f""",
  'margin', CASE WHEN n.v IS NOT NULL AND n.th IS NOT NULL THEN json_build_object(
      'field', n.field, 'value', n.v, 'threshold', n.th, 'difference', n.v - n.th,
      'ratio', CASE WHEN n.th <> 0 THEN round((n.v / n.th)::numeric, 2) END, 'operator', r.operator) END,
  'beyond', CASE WHEN r."ruleType" = 'METRIC_THRESHOLD' AND r."metricField" IS NOT NULL AND n.own THEN (
      SELECT json_build_object('metric', r."metricField", 'operator', n.op, 'threshold', n.limit_,
        'from', n.w_from, 'to', n.w_to, 'readings', count(*),
        'peak', round((CASE WHEN n.op = 'LESS_THAN' THEN min(z.v) ELSE max(z.v) END)::numeric, 2),
        'minutes', round(coalesce(sum(extract(epoch FROM z.nxt - z.t))
                                  FILTER (WHERE z.beyond AND z.nxt - z.t <= %(in_gap)s), 0)::numeric / 60, 1),
        'firstBeyond', min(z.t) FILTER (WHERE z.beyond), 'lastBeyond', max(z.t) FILTER (WHERE z.beyond))
      FROM (SELECT m."timestamp" AS t, {_METRIC_VALUE} AS v,
                   CASE WHEN n.op = 'LESS_THAN' THEN {_METRIC_VALUE} < n.limit_ ELSE {_METRIC_VALUE} > n.limit_ END
                     AS beyond,
                   lead(m."timestamp") OVER (ORDER BY m."timestamp") AS nxt
            FROM "Metric" m WHERE m."serverId" = a."serverId"
              AND m."timestamp" >= n.w_from AND m."timestamp" <= n.w_to) z) END,
  'metricGap', CASE WHEN r."ruleType" = 'HEARTBEAT_MISSING' AND n.own THEN (
      SELECT json_build_object('lastBefore', g.last_before, 'firstAfter', g.first_after,
        'minutes', CASE WHEN g.last_before IS NOT NULL THEN round(
            (extract(epoch FROM coalesce(g.first_after, %(in_asof)s) - g.last_before) / 60)::numeric, 1) END,
        'ongoing', g.first_after IS NULL)
      FROM (SELECT (SELECT max(m."timestamp") FROM "Metric" m
                    WHERE m."serverId" = a."serverId" AND m."timestamp" <= a."createdAt") AS last_before,
                   (SELECT min(m."timestamp") FROM "Metric" m WHERE m."serverId" = a."serverId"
                      AND m."timestamp" > a."createdAt" AND m."timestamp" <= %(in_asof)s) AS first_after) g) END"""


def _incidents_part(route: Route, as_of: datetime, with_events: bool, derived: bool = True) -> _Part:
    where, params, scope = _incident_filters(route, as_of, "in_")
    stats = "incident_stats" in route.intents
    asked_detail = "incident_detail" in route.intents
    detail = asked_detail or (derived and bool(route.ips))  # D46: an IP's incidents get their alerts
    ctes = [f"in_sel AS (SELECT i.* FROM \"Incident\" i WHERE {where})"]
    fields = _list_fields("in_sel")
    if stats:
        params["in_tz"] = route.time.tz if route.time is not None else "Asia/Karachi"
        for name, key, join in (
                ("byServer", "s.name", 'JOIN "Alert" a ON a."incidentId" = i.id JOIN "Server" s ON s.id = a."serverId"'),
                ("byRule", "r.name", 'JOIN "Alert" a ON a."incidentId" = i.id JOIN "Rule" r ON r.id = a."ruleId"'),
                ("bySeverity", "i.severity::text", ""),
                ("byDay", "((i.\"createdAt\" AT TIME ZONE 'UTC') AT TIME ZONE %(in_tz)s)::date::text", "")):
            fields.append(
                f"'{name}', (SELECT coalesce(json_agg(json_build_object('key', k, 'count', n) ORDER BY n DESC, k), '[]') "
                f"FROM (SELECT {key} AS k, count(DISTINCT i.id) AS n FROM in_sel i {join} GROUP BY 1 "
                f"ORDER BY 2 DESC, 1 LIMIT {GROUP_LIMIT if name != 'byDay' else 31}) x)")
    if detail:
        events = ""
        if with_events and asked_detail:
            params["in_ctx"] = EVENT_CONTEXT
            events = f""",
            'events', (SELECT coalesce(json_agg(e ORDER BY e."time"), '[]') FROM (
              SELECT e.id, e."createdAt" AS "time", e."eventType" AS type, sv.name AS server,
                     e.metadata->>'username' AS username, e.metadata->>'ipAddress' AS ip,
                     left(e.metadata->>'command', {COMMAND_CHARS}) AS command
              FROM "Event" e JOIN "Server" sv ON sv.id = e.metadata->>'serverId'
              WHERE e."organizationId" = %(org)s
                AND e."eventType" IN ('SSH_LOGIN_FAILURE', 'SSH_LOGIN_SUCCESS', 'SUDO_COMMAND')
                AND e.metadata->>'serverId' IN (SELECT a."serverId" FROM "Alert" a WHERE a."incidentId" = i.id)
                AND e."createdAt" BETWEEN i."createdAt" - %(in_ctx)s AND i."createdAt" + %(in_ctx)s
                AND e."createdAt" <= %(in_asof)s
              ORDER BY e."createdAt" DESC LIMIT {DETAIL_EVENTS}) e)"""
        calculated, numbers = "", ""
        if derived:
            calculated, numbers = _ALERT_CALCULATED, " " + _ALERT_NUMBERS
            params.update(in_asof=_naive(as_of), in_before=BEYOND_BEFORE, in_longest=BEYOND_LONGEST,
                          in_gap=timedelta(seconds=GAP_SECONDS))
        fields.append(
            "'detail', (SELECT coalesce(json_agg(json_build_object("
            "'incident', " + _INCIDENT_ROW + ","
            "'alerts', (SELECT coalesce(json_agg(json_build_object('id', a.id, 'time', a.\"createdAt\", "
            "'rule', r.name, 'ruleType', r.\"ruleType\", 'server', s.name, 'details', a.details" + calculated + ") "
            "ORDER BY a.\"createdAt\"), '[]') FROM \"Alert\" a JOIN \"Rule\" r ON r.id = a.\"ruleId\" "
            "LEFT JOIN \"Server\" s ON s.id = a.\"serverId\"" + numbers + " WHERE a.\"incidentId\" = i.id)"
            + events + ") ORDER BY i.\"createdAt\" DESC), '[]') FROM "
            f"(SELECT * FROM in_sel ORDER BY \"createdAt\" DESC LIMIT {DETAIL_INCIDENTS}) i)")
    return _Part("incidents", "json_build_object(" + ", ".join(fields) + ")", params, ctes, uses_events=asked_detail,
                 scope=scope)


UNRESOLVED = ("OPEN", "INVESTIGATING")


def _open_incidents_part(route: Route, as_of: datetime) -> _Part:
    """Every unresolved incident at the question time, of any age (D45): a general question (no
    specific rule matched) would otherwise see the open incidents only if the search ranked them
    high. The same filters, organization check and statement as the incidents tool, with the status
    fixed to OPEN or INVESTIGATING; a server named in the question still narrows it."""
    where, params, scope = _incident_filters(replace(route, statuses=list(UNRESOLVED)), as_of, "oi_")
    scope["asked"] = "unresolved incidents at the question time (any period)"
    ctes = [f"oi_sel AS (SELECT i.* FROM \"Incident\" i WHERE {where})"]
    return _Part("open_incidents", "json_build_object(" + ", ".join(_list_fields("oi_sel")) + ")", params, ctes,
                 scope=scope)


# --- events -----------------------------------------------------------------------------------------

# D46: at each change of event type on a server, the last event of one type and the next of another.
_EVENT_CHANGES = f"""'changes', (SELECT coalesce(json_agg(json_build_object(
      'fromId', x.prev_id, 'fromType', x.prev_type, 'fromTime', x.prev_time, 'fromUser', x.prev_user,
      'fromIp', x.prev_ip, 'toId', x.id, 'toType', x."eventType", 'toTime', x."createdAt", 'toUser', x.who,
      'toIp', x.ip, 'server', sv.name,
      'seconds', floor(extract(epoch FROM x."createdAt" - x.prev_time))::bigint,
      'minutes', round((extract(epoch FROM x."createdAt" - x.prev_time) / 60)::numeric, 1))
      ORDER BY x."createdAt" DESC), '[]')
    FROM (SELECT * FROM (
            SELECT ev.id, ev."createdAt", ev."eventType", ev.metadata->>'serverId' AS server_id,
                   coalesce(ev.metadata->>'username', ev.metadata->>'email') AS who, ev.metadata->>'ipAddress' AS ip,
                   lag(ev.id) OVER w AS prev_id, lag(ev."eventType") OVER w AS prev_type,
                   lag(ev."createdAt") OVER w AS prev_time,
                   lag(coalesce(ev.metadata->>'username', ev.metadata->>'email')) OVER w AS prev_user,
                   lag(ev.metadata->>'ipAddress') OVER w AS prev_ip
            FROM ev WINDOW w AS (PARTITION BY ev.metadata->>'serverId' ORDER BY ev."createdAt", ev.id)) y
          WHERE y.prev_type IS NOT NULL AND y.prev_type <> y."eventType"
          ORDER BY y."createdAt" DESC LIMIT {CHANGE_LIMIT}) x
    LEFT JOIN "Server" sv ON sv.id = x.server_id AND sv."organizationId" = %(org)s)"""


def _events_part(route: Route, as_of: datetime, derived: bool = True) -> _Part:
    selective = bool(route.ips or route.usernames)
    start, end, scope = _window(route, as_of, EVENTS_DEFAULT, EVENTS_MAX_FILTERED if selective else EVENTS_MAX,
                                now_window=timedelta(hours=1))
    types = [t for t in route.event_types if t in EVENT_TYPES]
    servers_all, servers = _ids(s.id for s in route.servers)
    params = {"ev_start": _naive(start), "ev_end": _naive(end), "ev_types_all": not types, "ev_types": types,
              "ev_users_all": not route.usernames, "ev_users": [u.lower() for u in route.usernames],
              "ev_ips_all": not route.ips, "ev_ips": route.ips, "ev_srv_all": servers_all, "ev_srv": servers}
    cte = """ev AS (
      SELECT e.id, e."createdAt", e."eventType", e.metadata FROM "Event" e
      WHERE e."organizationId" = %(org)s AND e."createdAt" >= %(ev_start)s AND e."createdAt" <= %(ev_end)s
        AND (%(ev_types_all)s OR e."eventType" = ANY(%(ev_types)s::text[]))
        AND (%(ev_users_all)s OR lower(e.metadata->>'username') = ANY(%(ev_users)s::text[]))
        AND (%(ev_ips_all)s OR e.metadata->>'ipAddress' = ANY(%(ev_ips)s::text[]))
        AND (%(ev_srv_all)s OR e.metadata->>'serverId' = ANY(%(ev_srv)s::text[])))"""

    def grouped(name: str, key: str, join: str = "") -> str:
        return (f"'{name}', (SELECT coalesce(json_agg(json_build_object('key', k, 'count', n, 'first', f, 'last', l) "
                f"ORDER BY n DESC, k), '[]') FROM (SELECT {key} AS k, count(*) AS n, min(ev.\"createdAt\") AS f, "
                f"max(ev.\"createdAt\") AS l FROM ev {join} GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT {GROUP_LIMIT}) x)")

    server_join = 'LEFT JOIN "Server" sv ON sv.id = ev.metadata->>\'serverId\''
    expr = ("json_build_object('total', (SELECT count(*) FROM ev), "
            + grouped("byType", 'ev."eventType"') + ", "
            + grouped("byUser", "coalesce(ev.metadata->>'username', ev.metadata->>'email')") + ", "
            + grouped("byIp", "ev.metadata->>'ipAddress'") + ", "
            + grouped("byServer", "sv.name", server_join) + ", "
            + "'rows', (SELECT coalesce(json_agg(x ORDER BY x.\"time\" DESC), '[]') FROM ("
            + "SELECT ev.id, ev.\"createdAt\" AS \"time\", ev.\"eventType\" AS type, sv.name AS server, "
            + "ev.metadata->>'username' AS username, ev.metadata->>'email' AS email, "
            + "ev.metadata->>'ipAddress' AS ip, ev.metadata->>'outcome' AS outcome, "
            + f"left(ev.metadata->>'command', {COMMAND_CHARS}) AS command, "
            + "ev.metadata->>'method' AS method, ev.metadata->>'path' AS path "
            + f"FROM ev {server_join} ORDER BY ev.\"createdAt\" DESC LIMIT {ROW_LIMIT}) x)"
            + (", " + _EVENT_CHANGES if derived else "") + ")")
    scope.update(types=types, usernames=route.usernames, ips=route.ips, servers=[s.name for s in route.servers])
    return _Part("events", expr, params, [cte], uses_events=True, scope=scope)


# --- metrics ----------------------------------------------------------------------------------------

def _metrics_part(route: Route, as_of: datetime) -> _Part:
    start, end, scope = _window(route, as_of, METRICS_DEFAULT, METRICS_MAX, now_window=METRICS_NOW)
    fields = [f for f in route.metric_fields if f in METRIC_COLUMNS] or list(DEFAULT_METRICS)
    servers_all, servers = _ids(s.id for s in route.servers)
    params = {"mt_start": _naive(start), "mt_end": _naive(end), "mt_asof": _naive(as_of),
              "mt_all": servers_all, "mt_ids": servers, "mt_gap": timedelta(seconds=GAP_SECONDS)}
    columns = ", ".join(f'm."{METRIC_COLUMNS[f]}" AS "{f}"' for f in fields)
    ctes = [
        """mt_srv AS (SELECT s.id, s.name FROM "Server" s WHERE s."organizationId" = %(org)s
                      AND (%(mt_all)s OR s.id = ANY(%(mt_ids)s::text[])))""",
        f"""mt AS (SELECT m."serverId", m."timestamp", {columns} FROM "Metric" m JOIN mt_srv ON mt_srv.id = m."serverId"
                  WHERE m."timestamp" >= %(mt_start)s AND m."timestamp" <= %(mt_end)s)""",
        """mt_edges AS (SELECT "serverId", "timestamp" FROM mt
                        UNION ALL SELECT id, %(mt_start)s::timestamp FROM mt_srv
                        UNION ALL SELECT id, %(mt_end)s::timestamp FROM mt_srv)""",
        """mt_gaps AS (SELECT "serverId", "timestamp" AS gap_from,
                              lead("timestamp") OVER (PARTITION BY "serverId" ORDER BY "timestamp") AS gap_to
                       FROM mt_edges)""",
    ]
    stats = ", ".join(
        f"""'{f}', json_build_object('avg', round(avg(mt."{f}")::numeric, 2), 'max', round(max(mt."{f}")::numeric, 2),
                                     'min', round(min(mt."{f}")::numeric, 2))""" for f in fields)
    latest = ", ".join(f"'{f}', round(m.\"{METRIC_COLUMNS[f]}\"::numeric, 2)" for f in fields)
    above = "NULL"
    if route.above is not None:
        params["mt_above"] = route.above
        first = fields[0]
        above = f"""(SELECT json_build_object('metric', '{first}', 'threshold', %(mt_above)s::float,
                       'minutes', round(coalesce(sum(extract(epoch FROM z.nxt - z."timestamp")), 0)::numeric / 60, 1),
                       'firstAbove', min(z."timestamp"), 'lastAbove', max(z."timestamp"))
                    FROM (SELECT mt."timestamp", mt."{first}" AS v,
                                 lead(mt."timestamp") OVER (ORDER BY mt."timestamp") AS nxt
                          FROM mt WHERE mt."serverId" = s.id) z
                    WHERE z.v > %(mt_above)s AND z.nxt - z."timestamp" <= %(mt_gap)s)"""
    expr = f"""(SELECT coalesce(json_agg(json_build_object(
        'serverId', s.id, 'server', s.name,
        'readings', (SELECT count(*) FROM mt WHERE mt."serverId" = s.id),
        'firstReading', (SELECT min(mt."timestamp") FROM mt WHERE mt."serverId" = s.id),
        'lastReading', (SELECT max(mt."timestamp") FROM mt WHERE mt."serverId" = s.id),
        'stats', (SELECT json_build_object({stats}) FROM mt WHERE mt."serverId" = s.id),
        'above', {above},
        'gapMinutes', (SELECT round(coalesce(sum(extract(epoch FROM g.gap_to - g.gap_from)), 0)::numeric / 60, 1)
                       FROM mt_gaps g WHERE g."serverId" = s.id AND g.gap_to - g.gap_from > %(mt_gap)s),
        'gaps', (SELECT coalesce(json_agg(json_build_object('from', g.gap_from, 'to', g.gap_to,
                         'minutes', round((extract(epoch FROM g.gap_to - g.gap_from) / 60)::numeric, 1))
                         ORDER BY g.gap_from), '[]')
                 FROM (SELECT * FROM mt_gaps g WHERE g."serverId" = s.id AND g.gap_to - g.gap_from > %(mt_gap)s
                       ORDER BY g.gap_to - g.gap_from DESC LIMIT 5) g),
        'latest', (SELECT json_build_object('time', m."timestamp", {latest}) FROM "Metric" m
                   WHERE m."serverId" = s.id AND m."timestamp" <= %(mt_asof)s ORDER BY m."timestamp" DESC LIMIT 1)
      ) ORDER BY s.name), '[]') FROM mt_srv s)"""
    scope.update(metrics=fields, servers=[s.name for s in route.servers] or "all", gapSeconds=GAP_SECONDS,
                 above=route.above)
    return _Part("metrics", expr, params, ctes, scope=scope)


# --- server status and rules --------------------------------------------------------------------------

def _servers_part(route: Route, as_of: datetime) -> _Part:
    servers_all, servers = _ids(s.id for s in route.servers)
    params = {"ss_asof": _naive(as_of), "ss_all": servers_all, "ss_ids": servers}
    expr = """(SELECT coalesce(json_agg(json_build_object(
        'id', s.id, 'name', s.name, 'status', s.status, 'lastHeartbeat', s."lastHeartbeat",
        'secondsSinceHeartbeat', CASE WHEN s."lastHeartbeat" IS NOT NULL
                                      THEN floor(extract(epoch FROM %(ss_asof)s - s."lastHeartbeat"))::bigint END,
        'openHeartbeatIncidents', (SELECT coalesce(json_agg(DISTINCT i.id), '[]') FROM "Alert" a
                                   JOIN "Incident" i ON i.id = a."incidentId" JOIN "Rule" r ON r.id = a."ruleId"
                                   WHERE a."serverId" = s.id AND i.status <> 'RESOLVED'
                                     AND r."ruleType" = 'HEARTBEAT_MISSING' AND i."createdAt" <= %(ss_asof)s)
      ) ORDER BY s.name), '[]')
      FROM "Server" s WHERE s."organizationId" = %(org)s AND (%(ss_all)s OR s.id = ANY(%(ss_ids)s::text[])))"""
    return _Part("server_status", expr, params, scope={
        "at": _iso(as_of), "servers": [s.name for s in route.servers] or "all", "staleAfterSeconds": STALE_STATUS_SECONDS})


def _rules_part(route: Route) -> _Part:
    ids = [r.id for r in route.rules]
    kinds = sorted({f.rule_type for f in route.rule_filters if f.rule_type in RULE_TYPES})
    params = {"ru_ids": ids, "ru_kinds": kinds, "ru_all": not ids and not kinds}
    expr = """(SELECT coalesce(json_agg(json_build_object('id', r.id, 'name', r.name, 'ruleType', r."ruleType",
        'severity', r.severity, 'isActive', r."isActive", 'metricField', r."metricField", 'operator', r.operator,
        'threshold', r.threshold, 'durationSeconds', r."durationSeconds", 'eventType', r."eventType",
        'groupByField', r."groupByField", 'maxCount', r."maxCount", 'windowSeconds', r."windowSeconds",
        'approvedUsernames', r."approvedUsernames", 'businessHourStartUTC', r."businessHourStartUTC",
        'businessHourEndUTC', r."businessHourEndUTC") ORDER BY r.name), '[]')
      FROM (SELECT * FROM "Rule" r WHERE r."organizationId" = %(org)s AND r."deletedAt" IS NULL
              AND (%(ru_all)s OR r.id = ANY(%(ru_ids)s::text[]) OR r."ruleType"::text = ANY(%(ru_kinds)s::text[]))
            ORDER BY r.name LIMIT 50) r)"""
    return _Part("rules", expr, params, scope={"rules": [r.name for r in route.rules] or "all live rules", "kinds": kinds})


# --- planning and running -----------------------------------------------------------------------------

def plan(route: Route, open_incidents: bool = True) -> list[str]:
    """The tools a route needs, in evidence order. open_incidents: a general route also lists every
    unresolved incident (D45); off only to reproduce the C4 run, which predates it."""
    if route.decline or route.ambiguous or (route.unknown_servers and not route.servers):
        return []
    tools = []
    intents = set(route.intents)
    if "server_status" in intents or intents == {"general"}:
        tools.append("server_status")
    if open_incidents and intents == {"general"}:
        tools.append("open_incidents")
    if intents & {"incident_list", "incident_stats", "incident_detail"}:
        tools.append("incidents")
    if "security_events" in intents:
        tools.append("events")
    if "metric_summary" in intents:
        tools.append("metrics")
    if "rule_info" in intents:
        tools.append("rules")
    return tools


def build(route: Route, org_id: str, as_of: datetime, tools: list[str], with_events: bool = True,
          extra: tuple[_Part, ...] = (), derived: bool = True) -> tuple[str, dict, list[_Part]]:
    """One statement for the tools, plus any extra parts (the pipeline's incident search).
    derived: the calculated items of D46; False reproduces C4 and C4.1, which predate them."""
    parts = []
    for name in tools:
        if name == "incidents":
            parts.append(_incidents_part(route, as_of, with_events, derived))
        elif name == "open_incidents":
            parts.append(_open_incidents_part(route, as_of))
        elif name == "events" and with_events:
            parts.append(_events_part(route, as_of, derived))
        elif name == "metrics":
            parts.append(_metrics_part(route, as_of))
        elif name == "server_status":
            parts.append(_servers_part(route, as_of))
        elif name == "rules":
            parts.append(_rules_part(route))
    parts += extra
    params = {"org": org_id}
    ctes = []
    for part in parts:
        params.update(part.params)
        ctes += part.ctes
    body = "SELECT json_build_object(" + ", ".join(f"'{p.name}', {p.expr}" for p in parts) + ")"
    sql = READ_ONLY + (("WITH " + ",\n".join(ctes) + "\n") if ctes else "") + body
    return sql, params, parts


def run(route: Route, org_id: str, as_of: datetime, fetch, tools: list[str] | None = None,
        extra: tuple[_Part, ...] = (), derived: bool = True) -> list[ToolResult]:
    """Run the planned tools in one statement. fetch(sql, params) -> rows, on the restricted role with
    the organization set (pipeline) or a test connection. If the role may not read "Event" (a
    database without the R2 grant), the statement is sent again without the event parts, and those
    results say "not visible" instead of failing the question.
    Extra parts ride in the same statement; their results come back as ToolResult(name, "ok", {}, data).
    derived: the calculated items of D46 (build)."""
    tools = plan(route) if tools is None else tools
    if not tools and not extra:
        return []
    if as_of.tzinfo is None:
        raise ValueError("as_of must be timezone-aware")
    events_visible = True
    sql, params, parts = build(route, org_id, as_of, tools, extra=extra, derived=derived)
    try:
        data = fetch(sql, params)[0][0]
    except psycopg2.errors.InsufficientPrivilege:
        if not any(p.uses_events for p in parts):
            raise
        events_visible = False
        sql, params, parts = build(route, org_id, as_of, tools, with_events=False, extra=extra, derived=derived)
        data = fetch(sql, params)[0][0] if parts else {}
    extra_names = {p.name for p in extra}
    results = [ToolResult(p.name, OK, {}, data.get(p.name)) if p.name in extra_names
               else _result(p.name, p.scope, data.get(p.name)) for p in parts]
    if not events_visible and "events" in tools:
        results.append(ToolResult("events", NOT_VISIBLE, {"reason": "the assistant may not read security events here"}, {}))
    return results


def _result(name: str, scope: dict, data) -> ToolResult:
    if name in ("incidents", "open_incidents", "events"):
        status = OK if data["total"] else NONE_FOUND
    elif name == "metrics":
        status = OK if any(s["readings"] for s in data) else (NO_READINGS if data else NONE_FOUND)
    else:
        status = OK if data else NONE_FOUND
    if name == "server_status":
        for s in data:
            seconds = s.get("secondsSinceHeartbeat")
            s["statusStale"] = s["status"] == "ONLINE" and (seconds is None or seconds > STALE_STATUS_SECONDS)
            s["offlineSince"] = s["lastHeartbeat"] if s["status"] == "OFFLINE" else None
    return ToolResult(name, status, scope, data)
