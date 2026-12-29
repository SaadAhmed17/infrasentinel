"""
Cross-tenant isolation of the RAG assistant (rag.py) against a real database: the Neon test
branch used to build row-level security, never the main database. Organization A's questions
and reindexing must never read or embed organization B's incidents.

Needs apps/api/.env.rls-test (git-ignored), as for the API's cross-tenant suite:
    SYSTEM_DATABASE_URL  trusted connection to the rls-test branch (used to add and remove test data)
    DATABASE_URL         optional: the restricted role, once it exists (used by rag.py if set)
    PROTECTED_DB_HOST    the main database's host; any URL pointing at it is refused
It runs only when RLS_BRANCH_TESTS=1 is set, so a plain `pytest` never connects to a cloud
database; without it, or without that file, the database tests are skipped. The embedding model
and Groq are replaced by fakes, so it needs no model download and makes no LLM call.

Run from apps/ai-service with the venv active, after checking the file's hosts:
    RLS_BRANCH_TESTS=1 python -m unittest tests.test_rag_tenant_isolation -v
"""

import os
import re
import sys
import types
import unittest
import uuid
from unittest import mock

import psycopg2
from psycopg2.extras import Json

AI_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, AI_DIR)
ENV_FILE = os.environ.get(
    "RLS_TEST_ENV_FILE", os.path.join(AI_DIR, "..", "api", ".env.rls-test"))


def _read_env_file(path):
    values = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            match = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$", line)
            if match and not line.lstrip().startswith("#"):
                values[match.group(1)] = re.sub(r"^(['\"])(.*)\1$", r"\2", match.group(2))
    return values


def _host(url):
    match = re.search(r"@([^/?:]+)", url or "")
    return match.group(1) if match else ""


def _opted_in():
    return os.environ.get("RLS_BRANCH_TESTS") == "1"


def _load_test_db():
    """(system_url, rag_url) for the test branch, or None to skip. Raises if a URL is the main DB."""
    if not _opted_in() or not os.path.exists(ENV_FILE):
        return None
    env = _read_env_file(ENV_FILE)
    system_url, protected = env.get("SYSTEM_DATABASE_URL"), env.get("PROTECTED_DB_HOST")
    if not system_url or not protected:
        raise RuntimeError(".env.rls-test must set SYSTEM_DATABASE_URL and PROTECTED_DB_HOST")
    rag_url = env.get("DATABASE_URL") or system_url
    # Compare Neon endpoints, so main's pooler and direct hosts are both refused.
    def endpoint(host):
        return host.lower().split(".")[0].removesuffix("-pooler")

    for url in (system_url, rag_url):
        if not _host(url) or endpoint(_host(url)) == endpoint(protected):
            raise RuntimeError("Refusing to run: a URL in .env.rls-test points at the main database")
    return system_url, rag_url


def _import_rag():
    """Import rag.py with a fake embedding model: every text maps to the same unit vector."""
    fake = types.ModuleType("sentence_transformers")
    vector = [1.0] + [0.0] * 383
    fake.SentenceTransformer = lambda _name: mock.Mock(
        encode=lambda t: [list(vector) for _ in t] if isinstance(t, list) else mock.Mock(tolist=lambda: list(vector)))
    saved = sys.modules.get("sentence_transformers")
    sys.modules["sentence_transformers"] = fake
    try:
        import rag
    finally:
        if saved is None:
            del sys.modules["sentence_transformers"]
        else:
            sys.modules["sentence_transformers"] = saved
    return rag


def test_the_test_branch_is_not_used_without_the_opt_in(tmp_path, monkeypatch):
    """Even with a settings file present, nothing is loaded (so nothing connects) unless
    RLS_BRANCH_TESTS=1 is set."""
    env_file = tmp_path / ".env.rls-test"
    env_file.write_text("PROTECTED_DB_HOST=ep-main-db.c-4.us-east-1.aws.neon.tech\n"
                        "SYSTEM_DATABASE_URL=postgresql://owner:pw@ep-test-branch.c-4.aws.neon.tech/neondb\n",
                        encoding="utf-8")
    monkeypatch.setattr(sys.modules[__name__], "ENV_FILE", str(env_file))
    for value in (None, "", "0", "true"):
        if value is None:
            monkeypatch.delenv("RLS_BRANCH_TESTS", raising=False)
        else:
            monkeypatch.setenv("RLS_BRANCH_TESTS", value)
        assert _load_test_db() is None, value
    monkeypatch.setenv("RLS_BRANCH_TESTS", "1")
    assert _load_test_db() is not None


def test_main_database_is_refused_through_its_pooler_or_direct_host(tmp_path, monkeypatch):
    """Both host forms of the protected (main) endpoint are refused, without connecting."""
    monkeypatch.setenv("RLS_BRANCH_TESTS", "1")
    main_pooler = "ep-main-db-pooler.c-4.us-east-1.aws.neon.tech"
    main_direct = "ep-main-db.c-4.us-east-1.aws.neon.tech"
    branch = "postgresql://owner:pw@ep-test-branch-pooler.c-4.us-east-1.aws.neon.tech/neondb"
    for protected, used in ((main_pooler, main_direct), (main_direct, main_pooler), (main_pooler, main_pooler)):
        env_file = tmp_path / ".env.rls-test"
        env_file.write_text(f"PROTECTED_DB_HOST={protected}\nSYSTEM_DATABASE_URL={branch}\n"
                            f"DATABASE_URL=postgresql://app:pw@{used}/neondb\n", encoding="utf-8")
        monkeypatch.setattr(sys.modules[__name__], "ENV_FILE", str(env_file))
        try:
            _load_test_db()
        except RuntimeError as error:
            assert "main database" in str(error)
        else:
            raise AssertionError(f"{used} was not refused (protected: {protected})")


TEST_DB = _load_test_db()


@unittest.skipIf(TEST_DB is None, "needs RLS_BRANCH_TESTS=1 and apps/api/.env.rls-test (test branch)")
class RagTenantIsolationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.system_url, cls.rag_url = TEST_DB
        cls.rag = _import_rag()
        cls.run_id = uuid.uuid4().hex[:8]
        cls.orgs = {}
        conn = psycopg2.connect(cls.system_url)
        try:
            with conn, conn.cursor() as cur:
                for label in ("A", "B"):
                    cls.orgs[label] = cls._seed_org(cur, label)
        finally:
            conn.close()

    @classmethod
    def _seed_org(cls, cur, label):
        """One org with a switched-off rule, a server, an incident and its alert."""
        def insert(sql, params):
            cur.execute(sql, params)
            return cur.fetchone()[0]

        org = insert('INSERT INTO "Organization" (id, name) VALUES (gen_random_uuid()::text, %s) RETURNING id',
                     (f"RAG isolation {label} {cls.run_id}",))
        server = insert('INSERT INTO "Server" (id, name, "apiKey", "organizationId") '
                        'VALUES (gen_random_uuid()::text, %s, %s, %s) RETURNING id',
                        (f"rag-server-{label}", f"isk_test_{uuid.uuid4().hex}", org))
        rule = insert('INSERT INTO "Rule" (id, name, "ruleType", severity, "isActive", "organizationId") '
                      "VALUES (gen_random_uuid()::text, %s, 'HEARTBEAT_MISSING', 'HIGH', false, %s) RETURNING id",
                      (f"rag-rule-{label}", org))
        incident = insert('INSERT INTO "Incident" (id, title, severity, "organizationId", "createdAt") '
                          "VALUES (gen_random_uuid()::text, %s, 'HIGH', %s, NOW() AT TIME ZONE 'UTC') RETURNING id",
                          (f"Secret incident of {label} {cls.run_id}", org))
        insert('INSERT INTO "Alert" (id, "ruleId", "serverId", "incidentId", details) '
               "VALUES (gen_random_uuid()::text, %s, %s, %s, %s) RETURNING id",
               (rule, server, incident, Json({"org": label})))
        # For the R3 tools: a heartbeat, a failed SSH login and a metric reading, marked with the org.
        # Times are stored as UTC without a zone, as Prisma writes them, whatever the session's zone.
        cur.execute("""UPDATE "Server" SET status = 'ONLINE', "lastHeartbeat" = NOW() AT TIME ZONE 'UTC'
                       WHERE id = %s""", (server,))
        insert("""INSERT INTO "Event" (id, "eventType", source, severity, message, metadata, "organizationId",
                  "createdAt") VALUES (gen_random_uuid()::text, 'SSH_LOGIN_FAILURE', 'ssh-log-agent', 'INFO',
                  'failed login', %s, %s, NOW() AT TIME ZONE 'UTC') RETURNING id""",
               (Json({"username": f"user-{label}-{cls.run_id}", "ipAddress": "192.0.2.10", "serverId": server}), org))
        insert("""INSERT INTO "Metric" (id, "serverId", "cpuUsage", "memUsage", "diskUsage", "timestamp")
                  VALUES (gen_random_uuid()::text, %s, %s, 50, 50, NOW() AT TIME ZONE 'UTC') RETURNING id""",
               (server, 11.0 if label == "A" else 99.0))
        return {"org": org, "incident": incident, "server": server}

    @classmethod
    def tearDownClass(cls):
        from assistant import db

        db.close_all()
        org_ids = [o["org"] for o in cls.orgs.values()]
        if not org_ids:
            return
        conn = psycopg2.connect(cls.system_url)
        try:
            with conn, conn.cursor() as cur:
                cur.execute('DELETE FROM "IncidentEmbedding" WHERE "organizationId" = ANY(%s)', (org_ids,))
                cur.execute('DELETE FROM "Event" WHERE "organizationId" = ANY(%s)', (org_ids,))
                cur.execute('DELETE FROM "Metric" WHERE "serverId" = ANY(%s)',
                            ([o["server"] for o in cls.orgs.values()],))
                cur.execute('DELETE FROM "Alert" a USING "Rule" r WHERE a."ruleId" = r.id '
                            'AND r."organizationId" = ANY(%s)', (org_ids,))
                for table in ("Incident", "Rule", "Server"):
                    cur.execute(f'DELETE FROM "{table}" WHERE "organizationId" = ANY(%s)', (org_ids,))
                cur.execute('DELETE FROM "Organization" WHERE id = ANY(%s)', (org_ids,))
        finally:
            conn.close()

    def setUp(self):
        # rag.py connects with RAG_DATABASE_URL when it is set (restricted role), else DATABASE_URL.
        for name in ("DATABASE_URL", "RAG_DATABASE_URL"):
            patcher = mock.patch.object(self.rag, name, self.rag_url, create=True)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _embedded(self):
        """incidentId -> organizationId of the test orgs' stored embeddings (trusted read)."""
        conn = psycopg2.connect(self.system_url)
        try:
            with conn.cursor() as cur:
                cur.execute('SELECT "incidentId", "organizationId" FROM "IncidentEmbedding" '
                            'WHERE "incidentId" = ANY(%s)',
                            ([o["incident"] for o in self.orgs.values()],))
                return dict(cur.fetchall())
        finally:
            conn.close()

    def test_1_indexing_another_orgs_incident_is_refused(self):
        a, b = self.orgs["A"], self.orgs["B"]
        result = self.rag.index_single_incident(b["incident"], a["org"])
        self.assertEqual(result["indexed"], False)
        self.assertNotIn(b["incident"], self._embedded())

    def test_2_reindexing_my_org_embeds_only_my_incidents(self):
        a, b = self.orgs["A"], self.orgs["B"]
        self.assertEqual(self.rag.reindex_organization(a["org"]), {"indexed": 1})
        self.assertEqual(self.rag.index_single_incident(b["incident"], b["org"])["indexed"], True)
        self.assertEqual(self._embedded(), {a["incident"]: a["org"], b["incident"]: b["org"]})

    def test_3_questions_see_only_my_incidents(self):
        a, b = self.orgs["A"], self.orgs["B"]
        self.rag.reindex_organization(a["org"])
        self.rag.index_single_incident(b["incident"], b["org"])

        prompts = []

        def fake_create(**kwargs):
            prompts.append(kwargs["messages"][-1]["content"])
            return mock.Mock(choices=[mock.Mock(message=mock.Mock(content="fake answer"))])

        fake_groq = mock.Mock()
        fake_groq.chat.completions.create.side_effect = fake_create
        with mock.patch.object(self.rag, "get_groq_client", return_value=fake_groq):
            result = self.rag.query_incidents(a["org"], "What happened?")

        self.assertEqual([s["incidentId"] for s in result["sources"]], [a["incident"]])
        self.assertIn(f"Secret incident of A {self.run_id}", prompts[0])
        self.assertNotIn(f"Secret incident of B {self.run_id}", prompts[0])

    def test_4_a_pooled_connection_carries_no_organization_to_the_next_question(self):
        """Connections are reused (assistant/db.py): after A's question, B's sees only B, and a
        connection back in the pool has no organization set and no open transaction."""
        from psycopg2 import extensions

        from assistant import db

        a, b = self.orgs["A"], self.orgs["B"]
        self.rag.reindex_organization(a["org"])
        self.rag.index_single_incident(b["incident"], b["org"])
        vector = [1.0] + [0.0] * 383
        self.assertEqual([r[0] for r in self.rag.retrieve_incidents(a["org"], vector)], [a["incident"]])
        self.assertEqual([r[0] for r in self.rag.retrieve_incidents(b["org"], vector)], [b["incident"]])

        conn = db._take(self.rag_url)
        try:
            self.assertEqual(conn.info.transaction_status, extensions.TRANSACTION_STATUS_IDLE)
            with conn.cursor() as cur:
                cur.execute("SELECT current_setting('app.current_org_id', true)")
                self.assertIn(cur.fetchone()[0], (None, ""))
                if self.rag_url != self.system_url:  # the restricted role: no setting, no rows
                    cur.execute('SELECT count(*) FROM "Incident" WHERE id = ANY(%s)',
                                ([a["incident"], b["incident"]],))
                    self.assertEqual(cur.fetchone()[0], 0)
        finally:
            db._release(self.rag_url, conn)

    def test_5_the_knowledge_store_is_written_and_read_only_within_the_organization(self):
        """KNOWLEDGE_STORE on (migration 20261214120000_add_knowledge_documents needed): A's reindex
        writes only A's documents, indexing B's incident under A writes nothing, and each
        organization reads only its own documents. Deleting the organizations in tearDownClass
        removes the documents too (ON DELETE CASCADE)."""
        a, b = self.orgs["A"], self.orgs["B"]
        with mock.patch.object(self.rag, "KNOWLEDGE_STORE", True):
            self.assertEqual(self.rag.reindex_organization(a["org"])["knowledge"],
                             {"embedded": 2, "unchanged": 0, "deleted": 0})  # A's incident and rule
            self.assertEqual(self.rag.index_single_incident(b["incident"], a["org"])["knowledge"],
                             {"embedded": 0, "unchanged": 0, "deleted": 0})
            self.rag.reindex_organization(b["org"])

        conn = psycopg2.connect(self.system_url)
        try:
            with conn.cursor() as cur:
                cur.execute('SELECT "organizationId", "sourceType" FROM "KnowledgeDocument" '
                            'WHERE "organizationId" = ANY(%s) ORDER BY 1, 2', ([a["org"], b["org"]],))
                stored = cur.fetchall()
        finally:
            conn.close()
        self.assertEqual(sorted(stored), sorted([(a["org"], "INCIDENT"), (a["org"], "RULE"),
                                                 (b["org"], "INCIDENT"), (b["org"], "RULE")]))

        if self.rag_url != self.system_url:  # read back as the restricted role, per organization
            from assistant import db
            for me, other in ((a, b), (b, a)):
                rows = db.fetch_all(self.rag_url, me["org"],
                                    'SELECT DISTINCT "organizationId" FROM "KnowledgeDocument" '
                                    'WHERE "organizationId" IS NOT NULL', {})
                self.assertEqual([r[0] for r in rows], [me["org"]])
                self.assertNotIn(other["org"], [r[0] for r in rows])

    def test_6_the_new_assistants_tools_read_only_my_organization(self):
        """R3: every tool (assistant/tools.py) and the new pipeline, through the service's connection
        (assistant/db.py), return only the asking organization's incidents, events, metrics,
        servers and rules. With the restricted role, asking for A's id while the connection is set
        to B returns none of A's rows either."""
        import json
        from datetime import datetime, timezone

        from assistant import db, llm, pipeline, tools
        from assistant.router import route

        a, b = self.orgs["A"], self.orgs["B"]
        as_of = datetime.now(timezone.utc)
        every_tool = ["incidents", "events", "metrics", "server_status", "rules"]

        def fetch_as(setting):
            return lambda sql, params: db.fetch_all(self.rag_url, setting, sql, params, scoped=True)

        def tool_text(org, setting):
            fetch = fetch_as(setting)
            r = route("what happened today?", tools.load_catalog(fetch, org), as_of, "Asia/Karachi")
            return json.dumps([res.__dict__ for res in tools.run(r, org, as_of, fetch, every_tool)], default=str)

        for me, other, label in ((a, b, "A"), (b, a, "B")):
            text = tool_text(me["org"], me["org"])
            mine, theirs = label, "B" if label == "A" else "A"
            self.assertIn(me["incident"], text)
            self.assertIn(me["server"], text)
            self.assertIn(f"rag-rule-{mine}", text)
            self.assertNotIn(other["incident"], text)
            self.assertNotIn(other["server"], text)
            self.assertNotIn(f"rag-rule-{theirs}", text)
            self.assertNotIn(f"user-{theirs}-{self.run_id}", text)
            self.assertNotIn(other["org"], text)

        if self.rag_url != self.system_url:  # the restricted role: the setting decides, not the parameter
            text = tool_text(a["org"], b["org"])
            self.assertNotIn(a["incident"], text)
            self.assertNotIn(a["server"], text)
            self.assertNotIn(f"user-A-{self.run_id}", text)

        self.rag.reindex_organization(a["org"])
        self.rag.index_single_incident(b["incident"], b["org"])
        prompts = []

        def complete(messages):
            prompts.append("\n".join(m["content"] for m in messages))
            return llm.Completion("fake answer", "stop", 1, 1)

        out = pipeline.answer(a["org"], "What happened today?", fetch=fetch_as(a["org"]),
                              embed=lambda _q: [1.0] + [0.0] * 383, complete=complete,
                              live_status=self.rag.with_live_status, as_of=as_of, tz_name="Asia/Karachi")
        self.assertEqual(len(prompts), 1)
        self.assertIn(f"Secret incident of A {self.run_id}", prompts[0])
        self.assertNotIn(f"Secret incident of B {self.run_id}", prompts[0])
        self.assertNotIn(b["server"], prompts[0])
        self.assertTrue(all(s["incidentId"] == a["incident"] for s in out["sources"]))


if __name__ == "__main__":
    unittest.main()
