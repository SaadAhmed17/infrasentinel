-- The assistant's conversations, for follow-up questions (R5, D39 in docs/TECHNICAL_DECISIONS.md).
-- Each conversation belongs to one user in one organization. Row-level security limits every row to
-- the organization; the API also checks that the conversation is the signed-in user's own, so
-- another user of the same organization gets 404. Messages keep what the assistant searched (scope)
-- so a follow-up can reuse it; earlier answers are never used as evidence.
-- Nothing else changes: the assistant works without these tables when no conversation is sent.
-- Rollback: prisma/rollbacks/20261216120000_add_assistant_conversations.sql.

-- CreateTable
CREATE TABLE "public"."AssistantConversation" (
    "id" TEXT NOT NULL,
    "organizationId" TEXT NOT NULL,
    "userId" TEXT NOT NULL,
    "title" TEXT NOT NULL,
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
    "updatedAt" TIMESTAMP(3) NOT NULL,

    CONSTRAINT "AssistantConversation_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "public"."AssistantMessage" (
    "id" TEXT NOT NULL,
    "conversationId" TEXT NOT NULL,
    "organizationId" TEXT NOT NULL,
    "role" TEXT NOT NULL,
    "content" TEXT NOT NULL,
    "scope" JSONB,
    "citations" JSONB,
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT "AssistantMessage_pkey" PRIMARY KEY ("id")
);

-- CreateIndex
CREATE INDEX "AssistantConversation_organizationId_userId_updatedAt_idx" ON "public"."AssistantConversation"("organizationId", "userId", "updatedAt");

-- CreateIndex
CREATE UNIQUE INDEX "AssistantConversation_id_organizationId_key" ON "public"."AssistantConversation"("id", "organizationId");

-- CreateIndex
CREATE INDEX "AssistantMessage_conversationId_createdAt_idx" ON "public"."AssistantMessage"("conversationId", "createdAt");

-- CreateIndex
CREATE INDEX "AssistantMessage_organizationId_idx" ON "public"."AssistantMessage"("organizationId");

-- AddForeignKey
ALTER TABLE "public"."AssistantConversation" ADD CONSTRAINT "AssistantConversation_organizationId_fkey" FOREIGN KEY ("organizationId") REFERENCES "public"."Organization"("id") ON DELETE CASCADE ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "public"."AssistantConversation" ADD CONSTRAINT "AssistantConversation_userId_fkey" FOREIGN KEY ("userId") REFERENCES "public"."User"("id") ON DELETE CASCADE ON UPDATE CASCADE;

-- AddForeignKey
ALTER TABLE "public"."AssistantMessage" ADD CONSTRAINT "AssistantMessage_conversationId_organizationId_fkey" FOREIGN KEY ("conversationId", "organizationId") REFERENCES "public"."AssistantConversation"("id", "organizationId") ON DELETE CASCADE ON UPDATE CASCADE;


-- Only the two roles a message can have.
ALTER TABLE "public"."AssistantMessage" ADD CONSTRAINT "AssistantMessage_role_check"
  CHECK ("role" IN ('user', 'assistant'));

-- Row-level security for the restricted role (as in 20261212200100_enable_row_level_security).
-- The two-column foreign key above also keeps a message in its conversation's organization: the
-- policy checks the message's organization, and the key checks that the conversation is in it.
ALTER TABLE "public"."AssistantConversation" ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON "public"."AssistantConversation" FOR ALL TO infrasentinel_app
  USING ("organizationId" = public.app_current_org_id())
  WITH CHECK ("organizationId" = public.app_current_org_id());

ALTER TABLE "public"."AssistantMessage" ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON "public"."AssistantMessage" FOR ALL TO infrasentinel_app
  USING ("organizationId" = public.app_current_org_id())
  WITH CHECK ("organizationId" = public.app_current_org_id());

-- Messages are never edited; a conversation's title and time are.
GRANT SELECT, INSERT, UPDATE, DELETE ON "public"."AssistantConversation" TO infrasentinel_app;
GRANT SELECT, INSERT, DELETE         ON "public"."AssistantMessage"      TO infrasentinel_app;
