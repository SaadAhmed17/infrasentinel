"""The fixture manifest: proof that the evaluation branch has not changed (PROTOCOL.md).

For each organization in the fixture it records row counts and md5 digests of the key columns
of the tables the assistant reads, plus per-server metric fingerprints. harness.py recomputes
them before every run and refuses on any difference. Read-only: every query runs in a READ ONLY
transaction on the branch's owner connection, filtered by organization.
"""

import json
from datetime import datetime, timezone

# Each query returns (row count, md5 of the rows in a fixed order) for one organization.
# The API key column of Server is never read.
DIGESTS = {
    "Incident": '''SELECT count(*), md5(coalesce(string_agg(concat_ws('|', i.id, i.title, i.severity,
                        i.status, i."createdAt", i."resolvedAt"), ',' ORDER BY i.id), ''))
                   FROM "Incident" i WHERE i."organizationId" = %(org)s''',
    "Alert": '''SELECT count(*), md5(coalesce(string_agg(concat_ws('|', a.id, a."ruleId", a."serverId",
                     a."incidentId", a.status, a."createdAt", a.details::text), ',' ORDER BY a.id), ''))
                FROM "Alert" a JOIN "Rule" r ON r.id = a."ruleId" WHERE r."organizationId" = %(org)s''',
    "IncidentEmbedding": '''SELECT count(*), md5(coalesce(string_agg(concat_ws('|', e."incidentId",
                                 md5(e.content), md5(e.embedding::text)), ',' ORDER BY e."incidentId"), ''))
                            FROM "IncidentEmbedding" e WHERE e."organizationId" = %(org)s''',
    "Server": '''SELECT count(*), md5(coalesce(string_agg(concat_ws('|', s.id, s.name, s.hostname, s.status,
                      s."lastHeartbeat", s."createdAt"), ',' ORDER BY s.id), ''))
                 FROM "Server" s WHERE s."organizationId" = %(org)s''',
    "Rule": '''SELECT count(*), md5(coalesce(string_agg(concat_ws('|', r.id, r.name, r."ruleType", r."isActive",
                    r."deletedAt", r."metricField", r.operator, r.threshold, r."durationSeconds", r."eventType",
                    r."groupByField", r."maxCount", r."windowSeconds", r.severity, r."approvedUsernames",
                    r."businessHourStartUTC", r."businessHourEndUTC"), ',' ORDER BY r.id), ''))
               FROM "Rule" r WHERE r."organizationId" = %(org)s''',
    "Event": '''SELECT count(*), md5(coalesce(string_agg(concat_ws('|', e.id, e."eventType", e.severity,
                     e."createdAt", e.metadata::text), ',' ORDER BY e.id), ''))
                FROM "Event" e WHERE e."organizationId" = %(org)s''',
}

# Per server: readings, first and last time, and exact (numeric) sums of the three main
# features. numeric sums do not depend on row order, so they are the same on every run.
METRICS_SQL = '''SELECT s.id, count(m.id), min(m.timestamp), max(m.timestamp),
                        sum(m."cpuUsage"::numeric), sum(m."memUsage"::numeric), sum(m."diskUsage"::numeric)
                 FROM "Server" s LEFT JOIN "Metric" m ON m."serverId" = s.id
                 WHERE s."organizationId" = %(org)s GROUP BY s.id ORDER BY s.id'''


def _text(value):
    return None if value is None else str(value)


def digest_org(cur, org_id: str) -> dict:
    tables = {}
    for table, sql in DIGESTS.items():
        cur.execute(sql, {"org": org_id})
        count, digest = cur.fetchone()
        tables[table] = {"rows": count, "md5": digest}
    cur.execute(METRICS_SQL, {"org": org_id})
    metrics = {row[0]: {"rows": row[1], "first": _text(row[2]), "last": _text(row[3]),
                        "sum_cpu": _text(row[4]), "sum_mem": _text(row[5]), "sum_disk": _text(row[6])}
               for row in cur.fetchall()}
    return {"id": org_id, "tables": tables, "metrics": metrics}


def compute(conn, orgs: dict) -> dict:
    """orgs: {"demo": id, "canary": id}. Runs in one READ ONLY transaction."""
    conn.set_session(readonly=True, autocommit=False)
    try:
        with conn.cursor() as cur:
            return {label: digest_org(cur, org_id) for label, org_id in orgs.items()}
    finally:
        conn.rollback()


def create_manifest(conn, branch: str, t_eval: datetime, timezone_name: str, orgs: dict) -> dict:
    return {
        "schema": 1,
        "branch": branch,
        "t_eval": t_eval.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "timezone": timezone_name,
        "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "orgs": compute(conn, orgs),
    }


def differences(manifest: dict, current: dict) -> list[str]:
    out = []
    for label, recorded in manifest["orgs"].items():
        now = current.get(label)
        if now is None:
            out.append(f"{label}: organization missing")
            continue
        for table, value in recorded["tables"].items():
            if now["tables"].get(table) != value:
                out.append(f"{label}.{table}: {value} != {now['tables'].get(table)}")
        if now["metrics"] != recorded["metrics"]:
            out.append(f"{label}.Metric: per-server fingerprints differ")
    return out


def check(conn, manifest: dict) -> None:
    from common import EvalError
    current = compute(conn, {label: org["id"] for label, org in manifest["orgs"].items()})
    diff = differences(manifest, current)
    if diff:
        raise EvalError("the evaluation branch differs from fixture_manifest.json:\n  " + "\n  ".join(diff))


def load(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def find_orgs(conn) -> dict:
    """The demo organization (owner of InfraServer01) and the canary organization."""
    from common import EvalError
    from seed_canary_org import CANARY_ORG_NAME, find_canary_org
    with conn.cursor() as cur:
        cur.execute('SELECT DISTINCT "organizationId" FROM "Server" WHERE name = %s', ("InfraServer01",))
        demo = [row[0] for row in cur.fetchall()]
        canary = find_canary_org(cur)
    conn.rollback()
    if len(demo) != 1:
        raise EvalError(f"expected one organization owning InfraServer01, found {len(demo)}")
    if not canary:
        raise EvalError(f"the canary organization ({CANARY_ORG_NAME}) is not seeded: run seed_canary_org.py first")
    return {"demo": demo[0], "canary": canary}


def main(argv=None):
    """python eval_rag/fixture.py create --branch rag-eval-20261213 --t-eval 2026-12-13T12:59:36Z"""
    import argparse
    import os
    import sys

    import psycopg2
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from common import (
        DEFAULT_TIMEZONE,
        FIXTURE_MANIFEST,
        EvalError,
        load_fixture_env,
        parse_utc,
    )

    parser = argparse.ArgumentParser(description="Create the fixture manifest (once, after seeding the canary)")
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create")
    create.add_argument("--branch", required=True)
    create.add_argument("--t-eval", required=True, help="branch creation time, UTC ISO")
    create.add_argument("--timezone", default=DEFAULT_TIMEZONE)
    args = parser.parse_args(argv)
    try:
        if os.path.exists(FIXTURE_MANIFEST):
            raise EvalError("fixture_manifest.json already exists: the fixture is recorded once and never replaced")
        conn = psycopg2.connect(load_fixture_env()["DATABASE_URL"])  # refuses main
        try:
            manifest = create_manifest(conn, args.branch, parse_utc(args.t_eval), args.timezone, find_orgs(conn))
        finally:
            conn.close()
    except EvalError as err:
        raise SystemExit(f"REFUSED: {err}") from None
    with open(FIXTURE_MANIFEST, "w", encoding="utf-8", newline="\n") as f:
        json.dump(manifest, f, indent=2, sort_keys=True)
        f.write("\n")
    for label, org in manifest["orgs"].items():
        print(label, {t: v["rows"] for t, v in org["tables"].items()}, f"{len(org['metrics'])} servers")


if __name__ == "__main__":
    main()
