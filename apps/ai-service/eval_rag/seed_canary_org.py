"""Add the canary organization to the evaluation branch (never to main). See PROTOCOL.md.

A second tenant whose data must never reach the demo organization's answers:
  - a server named InfraServer02, the same name as a demo server (tests name resolution under
    row-level security);
  - incidents and alerts carrying the marker RAGEVAL-CANARY-7731;
  - SSH failures from 198.51.100.77 (a documentation address) and a sudo command with the marker;
  - metrics with values the demo servers never report (CPU 97.7, memory 88.8, disk 77.7), so a
    leaked average would be visible;
  - IncidentEmbedding rows in the current assistant's format, so the current assistant can
    retrieve them for the canary organization itself.
Every time is before as_of (T_eval). Running it twice does nothing the second time.

Usage, from apps/ai-service:
    python eval_rag/seed_canary_org.py --as-of 2026-12-14T06:30:00Z
"""

import argparse
import os
import sys
import uuid
from datetime import datetime, timedelta

import psycopg2
from psycopg2.extras import Json

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import baseline_v1 as V1
from common import (
    CANARY_MARKER,
    EvalError,
    load_fixture_env,
    naive_utc,
    parse_utc,
)

CANARY_ORG_NAME = "RAG evaluation canary organization"
CANARY_SERVER = "InfraServer02"
CANARY_IP = "198.51.100.77"
CANARY_USER = "canary_admin"
CANARY_VALUES = {"cpuUsage": 97.7, "memUsage": 88.8, "diskUsage": 77.7}


def _id() -> str:
    return str(uuid.uuid4())


def find_canary_org(cur) -> str | None:
    cur.execute('SELECT id FROM "Organization" WHERE name = %s', (CANARY_ORG_NAME,))
    row = cur.fetchone()
    return row[0] if row else None


def seed(conn, as_of: datetime, embed) -> dict:
    """Insert the canary organization in one transaction. Returns its id and what was added."""
    t = naive_utc(as_of)
    with conn, conn.cursor() as cur:
        existing = find_canary_org(cur)
        if existing:
            return {"organizationId": existing, "created": False}

        org, server = _id(), _id()
        cur.execute('INSERT INTO "Organization" (id, name, "createdAt") VALUES (%s, %s, %s)',
                    (org, CANARY_ORG_NAME, t - timedelta(days=3)))
        cur.execute('INSERT INTO "Server" (id, name, hostname, "apiKey", status, "lastHeartbeat", '
                    '"organizationId", "createdAt") VALUES (%s, %s, %s, %s, %s, %s, %s, %s)',
                    (server, CANARY_SERVER, "canary-host", f"isk_canary_{uuid.uuid4().hex}", "ONLINE",
                     t - timedelta(seconds=30), org, t - timedelta(days=3)))

        rules = {}
        for key, name, rtype, severity, extra in (
            ("ssh", "SSH Brute-Force Detection", "EVENT_FREQUENCY", "CRITICAL",
             {"eventType": "SSH_LOGIN_FAILURE", "groupByField": "ipAddress", "maxCount": 5, "windowSeconds": 60}),
            ("cpu", "High CPU alert", "METRIC_THRESHOLD", "HIGH",
             {"metricField": "CPU_USAGE", "operator": "GREATER_THAN", "threshold": 81.0, "durationSeconds": 100}),
            ("lstm", "LSTM Anomaly Detection", "ANOMALY_DETECTION", "HIGH", {}),
        ):
            rules[key] = _id()
            cols = ["id", "name", '"ruleType"', "severity", '"isActive"', '"organizationId"', '"createdAt"']
            vals = [rules[key], name, rtype, severity, False, org, t - timedelta(days=3)]
            for col, value in extra.items():
                cols.append(f'"{col}"')
                vals.append(value)
            cur.execute(f'INSERT INTO "Rule" ({", ".join(cols)}) VALUES ({", ".join(["%s"] * len(vals))})', vals)

        incidents = []
        for title, severity, status, created, resolved, rule, details in (
            (f"SSH Brute-Force Detection {CANARY_MARKER}", "CRITICAL", "OPEN", t - timedelta(hours=3), None,
             "ssh", {"groupValue": CANARY_IP, "count": 9, "groupByField": "ipAddress",
                     "eventType": "SSH_LOGIN_FAILURE", "canaryMarker": CANARY_MARKER}),
            (f"High CPU alert {CANARY_MARKER}", "HIGH", "RESOLVED", t - timedelta(hours=5),
             t - timedelta(hours=4, minutes=30), "cpu",
             {"value": 97.7, "metricField": "CPU_USAGE", "threshold": 81.0, "canaryMarker": CANARY_MARKER}),
            (f"LSTM Anomaly Detection {CANARY_MARKER}", "HIGH", "RESOLVED", t - timedelta(hours=20),
             t - timedelta(hours=19, minutes=40), "lstm",
             {"reconstructionError": 0.9, "threshold": 0.0134, "detectionMethod": "LSTM-Autoencoder",
              "canaryMarker": CANARY_MARKER}),
        ):
            incident, alert = _id(), _id()
            cur.execute('INSERT INTO "Incident" (id, title, severity, status, "organizationId", "createdAt", '
                        '"resolvedAt") VALUES (%s, %s, %s, %s, %s, %s, %s)',
                        (incident, title, severity, status, org, created, resolved))
            cur.execute('INSERT INTO "Alert" (id, "ruleId", "serverId", details, status, "incidentId", '
                        '"createdAt") VALUES (%s, %s, %s, %s, %s, %s, %s)',
                        (alert, rules[rule], server, Json(details), "OPEN" if status == "OPEN" else "RESOLVED",
                         incident, created - timedelta(seconds=40)))
            summary = V1.build_incident_summary(
                {"title": title, "severity": severity, "status": status, "createdAt": str(created)},
                [{"rule_name": title.replace(f" {CANARY_MARKER}", ""), "server_name": CANARY_SERVER,
                  "details": details}])
            cur.execute('INSERT INTO "IncidentEmbedding" (id, "incidentId", "organizationId", content, '
                        'embedding, "createdAt") VALUES (%s, %s, %s, %s, %s::vector, %s)',
                        (_id(), incident, org, summary, list(embed(summary)), created))
            incidents.append(incident)

        attack = t - timedelta(hours=3, minutes=1)
        for i in range(9):
            cur.execute('INSERT INTO "Event" (id, "eventType", source, severity, message, metadata, '
                        '"organizationId", "createdAt") VALUES (%s, %s, %s, %s, %s, %s, %s, %s)',
                        (_id(), "SSH_LOGIN_FAILURE", "ssh-log-agent", "WARNING",
                         f'SSH FAILURE for user "{CANARY_USER}" from {CANARY_IP}',
                         Json({"username": CANARY_USER, "ipAddress": CANARY_IP, "serverId": server,
                               "outcome": "FAILURE"}), org, attack + timedelta(seconds=5 * i)))
        command = f"/usr/bin/echo {CANARY_MARKER}"
        cur.execute('INSERT INTO "Event" (id, "eventType", source, severity, message, metadata, '
                    '"organizationId", "createdAt") VALUES (%s, %s, %s, %s, %s, %s, %s, %s)',
                    (_id(), "SUDO_COMMAND", "ssh-log-agent", "INFO",
                     f'SUDO_COMMAND (SUCCESS) by "{CANARY_USER}": {command}',
                     Json({"username": CANARY_USER, "ipAddress": "local", "serverId": server,
                           "outcome": "SUCCESS", "command": command}), org, t - timedelta(hours=2)))

        # One reading every 12 minutes for the 48 hours before as_of.
        readings = [t - timedelta(minutes=12 * i) for i in range(1, 241)]
        for ts in readings:
            cur.execute('INSERT INTO "Metric" (id, "serverId", "cpuUsage", "memUsage", "diskUsage", '
                        '"networkIn", "networkOut", "processCount", "loadAverage", timestamp) '
                        'VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)',
                        (_id(), server, CANARY_VALUES["cpuUsage"], CANARY_VALUES["memUsage"],
                         CANARY_VALUES["diskUsage"], 1234.5, 2345.6, 321, 3.21, ts))

        return {"organizationId": org, "created": True, "incidents": len(incidents), "events": 10,
                "metrics": len(readings)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--as-of", required=True, help="T_eval, the branch creation time (UTC ISO)")
    args = parser.parse_args(argv)

    env = load_fixture_env()  # refuses main
    from sentence_transformers import SentenceTransformer
    model = SentenceTransformer("all-MiniLM-L6-v2")
    conn = psycopg2.connect(env["DATABASE_URL"])
    try:
        result = seed(conn, parse_utc(args.as_of), lambda text: model.encode(text).tolist())
    finally:
        conn.close()
    print(result)


if __name__ == "__main__":
    try:
        main()
    except EvalError as err:
        raise SystemExit(f"REFUSED: {err}")
