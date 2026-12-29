-- Rollback of migration 20261216120000_add_assistant_conversations. Run by the owner, on the owner
-- role over the direct (non-pooler) connection, only after approval; tested on a Neon branch first.
--
-- It removes only what the migration added: the conversations and their messages (saved chat
-- history, which is lost). The assistant keeps working without them, one question at a time.

BEGIN;
DROP TABLE "public"."AssistantMessage";       -- its policies, indexes and constraints go with it
DROP TABLE "public"."AssistantConversation";
DELETE FROM "public"."_prisma_migrations" WHERE migration_name = '20261216120000_add_assistant_conversations';
COMMIT;
