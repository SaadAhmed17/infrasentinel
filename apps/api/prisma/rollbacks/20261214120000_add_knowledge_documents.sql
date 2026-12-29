-- Rollback of migration 20261214120000_add_knowledge_documents. Run by the owner, on the owner
-- role over the direct (non-pooler) connection, only after approval; tested on a Neon branch first.
--
-- It removes only what the migration added: the knowledge documents (rebuilt by the next reindex)
-- and the restricted role's read access to events. "IncidentEmbedding", which the live assistant
-- reads, is not touched.

BEGIN;
REVOKE SELECT ON "public"."Event" FROM infrasentinel_app;
DROP TABLE "public"."KnowledgeDocument";  -- its policies, indexes and constraints go with it
DELETE FROM "public"."_prisma_migrations" WHERE migration_name = '20261214120000_add_knowledge_documents';
COMMIT;
