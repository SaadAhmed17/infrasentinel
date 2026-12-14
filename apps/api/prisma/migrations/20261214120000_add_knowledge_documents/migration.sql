-- The assistant's knowledge store: one row per incident, rule or runbook chunk, written by the AI
-- service's indexer (D37 in docs/TECHNICAL_DECISIONS.md). The live assistant keeps reading
-- "IncidentEmbedding" until the new pipeline is switched on; nothing here changes that table.
-- Rollback: prisma/rollbacks/20261214120000_add_knowledge_documents.sql.

-- CreateTable
CREATE TABLE "public"."KnowledgeDocument" (
    "id" TEXT NOT NULL DEFAULT (gen_random_uuid())::text,
    "organizationId" TEXT,
    "sourceType" TEXT NOT NULL,
    "sourceId" TEXT NOT NULL,
    "chunkIndex" INTEGER NOT NULL DEFAULT 0,
    "title" TEXT NOT NULL,
    "content" TEXT NOT NULL,
    "contentHash" TEXT NOT NULL,
    "docVersion" INTEGER NOT NULL,
    "embeddingModel" TEXT NOT NULL,
    "embedding" vector(384) NOT NULL,
    "tsv" tsvector NOT NULL,
    "serverIds" TEXT[] DEFAULT ARRAY[]::TEXT[],
    "ruleTypes" TEXT[] DEFAULT ARRAY[]::TEXT[],
    "identifiers" TEXT[] DEFAULT ARRAY[]::TEXT[],
    "severity" TEXT,
    "status" TEXT,
    "occurredAt" TIMESTAMP(3),
    "indexedAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT "KnowledgeDocument_pkey" PRIMARY KEY ("id")
);

-- CreateIndex
CREATE INDEX "KnowledgeDocument_organizationId_sourceType_occurredAt_idx" ON "public"."KnowledgeDocument"("organizationId", "sourceType", "occurredAt");

-- CreateIndex
CREATE INDEX "KnowledgeDocument_tsv_idx" ON "public"."KnowledgeDocument" USING GIN ("tsv");

-- CreateIndex
CREATE INDEX "KnowledgeDocument_identifiers_idx" ON "public"."KnowledgeDocument" USING GIN ("identifiers");

-- CreateIndex
CREATE INDEX "KnowledgeDocument_serverIds_idx" ON "public"."KnowledgeDocument" USING GIN ("serverIds");

-- CreateIndex
CREATE UNIQUE INDEX "KnowledgeDocument_sourceType_sourceId_chunkIndex_key" ON "public"."KnowledgeDocument"("sourceType", "sourceId", "chunkIndex");

-- AddForeignKey
ALTER TABLE "public"."KnowledgeDocument" ADD CONSTRAINT "KnowledgeDocument_organizationId_fkey" FOREIGN KEY ("organizationId") REFERENCES "public"."Organization"("id") ON DELETE CASCADE ON UPDATE CASCADE;

-- Not modelled by Prisma -------------------------------------------------------------------------

-- Only these sources, and a row is shared (no organization) exactly when it is a runbook: tenant
-- data can never be stored as a shared row, even by a bug in trusted code.
ALTER TABLE "public"."KnowledgeDocument"
  ADD CONSTRAINT "KnowledgeDocument_sourceType_check"
    CHECK ("sourceType" IN ('INCIDENT', 'RULE', 'RUNBOOK')),
  ADD CONSTRAINT "KnowledgeDocument_shared_only_runbooks_check"
    CHECK (("sourceType" = 'RUNBOOK') = ("organizationId" IS NULL));

-- No vector index: nearest-neighbour search is an exact scan, which is always correct and takes
-- under 1 ms at this size. An HNSW index was tested on the rls-test branch and dropped: without
-- hnsw.iterative_scan, a filtered search (e.g. rules only) returned fewer than k rows. Add one in
-- its own migration only if the table grows to tens of thousands of rows, together with
-- hnsw.iterative_scan in the retrieval code.

-- Row-level security for the restricted role (as in 20261212200100_enable_row_level_security).
-- An organization reads its own rows and the shared runbooks. It writes only its own rows: an
-- insert with no organization fails WITH CHECK, and shared rows are invisible to UPDATE and
-- DELETE, so the restricted role can never change a shared row. Runbooks are written by trusted
-- code on the owner connection.
ALTER TABLE "public"."KnowledgeDocument" ENABLE ROW LEVEL SECURITY;
CREATE POLICY kd_read ON "public"."KnowledgeDocument" FOR SELECT TO infrasentinel_app
  USING ("organizationId" = public.app_current_org_id() OR "organizationId" IS NULL);
CREATE POLICY kd_insert ON "public"."KnowledgeDocument" FOR INSERT TO infrasentinel_app
  WITH CHECK ("organizationId" = public.app_current_org_id());
CREATE POLICY kd_update ON "public"."KnowledgeDocument" FOR UPDATE TO infrasentinel_app
  USING ("organizationId" = public.app_current_org_id())
  WITH CHECK ("organizationId" = public.app_current_org_id());
CREATE POLICY kd_delete ON "public"."KnowledgeDocument" FOR DELETE TO infrasentinel_app
  USING ("organizationId" = public.app_current_org_id());
GRANT SELECT, INSERT, UPDATE, DELETE ON "public"."KnowledgeDocument" TO infrasentinel_app;

-- The assistant may read events (for the structured tools of the next phase). The policy
-- tenant_isolation on "Event" already limits it to the current organization's events, so events
-- with no organization stay invisible. No write access: events are written by trusted code only.
GRANT SELECT ON "public"."Event" TO infrasentinel_app;
