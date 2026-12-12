-- Row-level security for tenant isolation (D33 in docs/TECHNICAL_DECISIONS.md).
--
-- The policies apply only to the restricted role infrasentinel_app, which signed-in requests use.
-- PostgreSQL never applies row-level security to a table's owner or to a role with BYPASSRLS, and
-- the current owner role (neondb_owner) is both. So pointing DATABASE_URL back at the owner role
-- switches row-level security off at once, without undoing this migration.
--
-- Each request sets its organization with set_config('app.current_org_id', <id>, true) inside the
-- same transaction as its query (local to the transaction, so it is safe with Neon's pooled
-- connections). Without it, app_current_org_id() is NULL and every policy matches no rows.

-- 1. The restricted role. It is created without login: the owner then sets its password in the
--    Neon SQL Editor (ALTER ROLE infrasentinel_app WITH LOGIN PASSWORD '...'), so no password is
--    ever stored in git. It owns nothing and cannot bypass row-level security.
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'infrasentinel_app') THEN
    CREATE ROLE infrasentinel_app NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
  END IF;
END
$$;

-- 2. Only the access that signed-in requests and the assistant need. Nothing on "EmailToken",
--    "Event" or "_prisma_migrations": those are used only by trusted (system) code.
GRANT USAGE ON SCHEMA public TO infrasentinel_app;
GRANT SELECT, UPDATE                 ON "public"."Organization"      TO infrasentinel_app;
GRANT SELECT, UPDATE                 ON "public"."User"              TO infrasentinel_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON "public"."Server"            TO infrasentinel_app;
GRANT SELECT, INSERT, DELETE         ON "public"."Metric"            TO infrasentinel_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON "public"."Rule"              TO infrasentinel_app;
GRANT SELECT, UPDATE, DELETE         ON "public"."Alert"             TO infrasentinel_app;
GRANT SELECT, UPDATE                 ON "public"."Incident"          TO infrasentinel_app;
GRANT SELECT, INSERT                 ON "public"."Invitation"        TO infrasentinel_app;
GRANT SELECT, INSERT, UPDATE         ON "public"."IncidentEmbedding" TO infrasentinel_app;

-- 3. The organization of the current transaction, or NULL when none is set.
CREATE OR REPLACE FUNCTION public.app_current_org_id() RETURNS text
  LANGUAGE sql STABLE PARALLEL SAFE
  AS $$ SELECT NULLIF(current_setting('app.current_org_id', true), '') $$;

-- 4. Policies. USING decides which rows can be read, updated or deleted; WITH CHECK decides which
--    rows can be written, so no row can be created in, or moved into, another organization.
ALTER TABLE "public"."Organization" ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON "public"."Organization" FOR ALL TO infrasentinel_app
  USING ("id" = public.app_current_org_id())
  WITH CHECK ("id" = public.app_current_org_id());

ALTER TABLE "public"."User" ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON "public"."User" FOR ALL TO infrasentinel_app
  USING ("organizationId" = public.app_current_org_id())
  WITH CHECK ("organizationId" = public.app_current_org_id());

ALTER TABLE "public"."Server" ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON "public"."Server" FOR ALL TO infrasentinel_app
  USING ("organizationId" = public.app_current_org_id())
  WITH CHECK ("organizationId" = public.app_current_org_id());

ALTER TABLE "public"."Rule" ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON "public"."Rule" FOR ALL TO infrasentinel_app
  USING ("organizationId" = public.app_current_org_id())
  WITH CHECK ("organizationId" = public.app_current_org_id());

ALTER TABLE "public"."Incident" ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON "public"."Incident" FOR ALL TO infrasentinel_app
  USING ("organizationId" = public.app_current_org_id())
  WITH CHECK ("organizationId" = public.app_current_org_id());

ALTER TABLE "public"."Invitation" ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON "public"."Invitation" FOR ALL TO infrasentinel_app
  USING ("organizationId" = public.app_current_org_id())
  WITH CHECK ("organizationId" = public.app_current_org_id());

ALTER TABLE "public"."IncidentEmbedding" ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON "public"."IncidentEmbedding" FOR ALL TO infrasentinel_app
  USING ("organizationId" = public.app_current_org_id())
  WITH CHECK ("organizationId" = public.app_current_org_id());

ALTER TABLE "public"."Event" ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON "public"."Event" FOR ALL TO infrasentinel_app
  USING ("organizationId" = public.app_current_org_id())
  WITH CHECK ("organizationId" = public.app_current_org_id());

-- A metric belongs to the organization of its server.
ALTER TABLE "public"."Metric" ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON "public"."Metric" FOR ALL TO infrasentinel_app
  USING (EXISTS (SELECT 1 FROM "public"."Server" s
                 WHERE s."id" = "Metric"."serverId" AND s."organizationId" = public.app_current_org_id()))
  WITH CHECK (EXISTS (SELECT 1 FROM "public"."Server" s
                      WHERE s."id" = "Metric"."serverId" AND s."organizationId" = public.app_current_org_id()));

-- An alert belongs to the organization of its rule; its server, if any, must be in the same one.
ALTER TABLE "public"."Alert" ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON "public"."Alert" FOR ALL TO infrasentinel_app
  USING (EXISTS (SELECT 1 FROM "public"."Rule" r
                 WHERE r."id" = "Alert"."ruleId" AND r."organizationId" = public.app_current_org_id()))
  WITH CHECK (
    EXISTS (SELECT 1 FROM "public"."Rule" r
            WHERE r."id" = "Alert"."ruleId" AND r."organizationId" = public.app_current_org_id())
    AND ("Alert"."serverId" IS NULL OR EXISTS (
          SELECT 1 FROM "public"."Server" s
          WHERE s."id" = "Alert"."serverId" AND s."organizationId" = public.app_current_org_id())));

-- Email links are for trusted code only: row-level security on, no policy, no grant.
ALTER TABLE "public"."EmailToken" ENABLE ROW LEVEL SECURITY;
