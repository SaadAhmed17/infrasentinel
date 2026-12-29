-- Indexes on the organization and link columns that tenant filters use: the API's own
-- WHERE "organizationId" = ... and the row-level security policies (next migration).
-- All these tables are small (at most a few hundred rows), so building the indexes is instant.

-- CreateIndex
CREATE INDEX "Server_organizationId_idx" ON "public"."Server"("organizationId");

-- CreateIndex
CREATE INDEX "Rule_organizationId_idx" ON "public"."Rule"("organizationId");

-- CreateIndex
CREATE INDEX "Alert_ruleId_idx" ON "public"."Alert"("ruleId");

-- CreateIndex
CREATE INDEX "Alert_incidentId_idx" ON "public"."Alert"("incidentId");

-- CreateIndex
CREATE INDEX "Alert_serverId_idx" ON "public"."Alert"("serverId");

-- CreateIndex
CREATE INDEX "Incident_organizationId_idx" ON "public"."Incident"("organizationId");

-- CreateIndex
CREATE INDEX "Invitation_organizationId_idx" ON "public"."Invitation"("organizationId");

-- CreateIndex
CREATE INDEX "User_organizationId_idx" ON "public"."User"("organizationId");
