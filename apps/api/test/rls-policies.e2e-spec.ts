/**
 * Row-level security checked in the database itself, with raw SQL as the restricted role
 * infrasentinel_app (no API code in between). Runs with the cross-tenant suite against the Neon
 * test branch only (see rls-test-env.ts), and only once .env.rls-test has the restricted role's
 * DATABASE_URL; before that it is skipped.
 */
import { Prisma, PrismaClient } from '@prisma/client';
import { TenantPrismaService } from '../src/prisma/tenant-prisma.service';
import { describeKnowledgeAndEventIsolation } from './helpers/knowledge-rls';

const hasRestrictedRole = process.env.CROSS_TENANT_RESTRICTED_ROLE === '1';
const describeIfRole = hasRestrictedRole ? describe : describe.skip;

const runId = `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
const system = new PrismaClient({
  datasourceUrl: process.env.SYSTEM_DATABASE_URL,
});
const restricted = new PrismaClient({
  datasourceUrl: process.env.DATABASE_URL,
});

interface Seeded {
  org: string;
  server: string;
  rule: string;
  incident: string;
  alert: string;
}
const seeded: Record<'A' | 'B', Seeded> = {} as Record<'A' | 'B', Seeded>;

/** Run one SQL query as the restricted role, with the organization set for that transaction only. */
async function asOrg<T = unknown[]>(
  orgId: string | null,
  sql: Prisma.Sql,
): Promise<T> {
  if (orgId === null) return restricted.$queryRaw<T>(sql);
  const [, rows] = await restricted.$transaction([
    restricted.$executeRaw`SELECT set_config('app.current_org_id', ${orgId}, true)`,
    restricted.$queryRaw<T>(sql),
  ]);
  return rows;
}

async function execAsOrg(
  orgId: string | null,
  sql: Prisma.Sql,
): Promise<number> {
  if (orgId === null) return restricted.$executeRaw(sql);
  const [, count] = await restricted.$transaction([
    restricted.$executeRaw`SELECT set_config('app.current_org_id', ${orgId}, true)`,
    restricted.$executeRaw(sql),
  ]);
  return count;
}

async function seedOrg(label: 'A' | 'B'): Promise<Seeded> {
  const org = await system.organization.create({
    data: { name: `RLS policy test ${label} ${runId}` },
  });
  await system.user.create({
    data: {
      email: `rls-policy-${label.toLowerCase()}-${runId}@example.test`,
      passwordHash: 'not-a-real-hash',
      organizationId: org.id,
      role: 'OWNER',
    },
  });
  const server = await system.server.create({
    data: {
      name: `policy-server-${label}`,
      apiKey: `isk_policy_${label}_${runId}`,
      organizationId: org.id,
    },
  });
  await system.metric.create({
    data: { serverId: server.id, cpuUsage: 1, memUsage: 2, diskUsage: 3 },
  });
  const rule = await system.rule.create({
    data: {
      name: `policy-rule-${label}`,
      ruleType: 'HEARTBEAT_MISSING',
      isActive: false,
      organizationId: org.id,
    },
  });
  const incident = await system.incident.create({
    data: {
      title: `policy-incident-${label}`,
      severity: 'LOW',
      organizationId: org.id,
    },
  });
  const alert = await system.alert.create({
    data: {
      ruleId: rule.id,
      serverId: server.id,
      incidentId: incident.id,
      details: {},
    },
  });
  await system.invitation.create({
    data: {
      email: `rls-policy-invite-${label.toLowerCase()}-${runId}@example.test`,
      role: 'VIEWER',
      token: `policy-${label}-${runId}`,
      organizationId: org.id,
      expiresAt: new Date(Date.now() + 86_400_000),
    },
  });
  await system.$executeRaw`
    INSERT INTO "IncidentEmbedding" (id, "incidentId", "organizationId", content, embedding)
    VALUES (gen_random_uuid()::text, ${incident.id}, ${org.id}, 'policy test',
            array_fill(0.1::real, ARRAY[384])::vector)`;
  return {
    org: org.id,
    server: server.id,
    rule: rule.id,
    incident: incident.id,
    alert: alert.id,
  };
}

const TENANT_TABLES = [
  'Organization',
  'User',
  'Server',
  'Metric',
  'Rule',
  'Alert',
  'Incident',
  'Invitation',
  'IncidentEmbedding',
];

describeIfRole('row-level security policies (restricted role)', () => {
  beforeAll(async () => {
    seeded.A = await seedOrg('A');
    seeded.B = await seedOrg('B');
  }, 300_000);

  afterAll(async () => {
    const orgIds = [seeded.A?.org, seeded.B?.org].filter(Boolean);
    const inOrgs = { organizationId: { in: orgIds } };
    await system.incidentEmbedding.deleteMany({ where: inOrgs });
    await system.alert.deleteMany({ where: { rule: inOrgs } });
    await system.incident.deleteMany({ where: inOrgs });
    await system.metric.deleteMany({ where: { server: inOrgs } });
    await system.invitation.deleteMany({ where: inOrgs });
    await system.rule.deleteMany({ where: inOrgs });
    await system.server.deleteMany({ where: inOrgs });
    await system.user.deleteMany({ where: inOrgs });
    await system.organization.deleteMany({ where: { id: { in: orgIds } } });
    await system.$disconnect();
    await restricted.$disconnect();
  }, 300_000);

  it('without an organization set, every tenant table looks empty', async () => {
    for (const table of TENANT_TABLES) {
      const rows = await asOrg<{ n: number }[]>(
        null,
        Prisma.sql`SELECT count(*)::int AS n FROM ${Prisma.raw(`"${table}"`)}`,
      );
      expect({ table, n: rows[0].n }).toEqual({ table, n: 0 });
    }
  });

  // "Event" is readable since 20261214120000_add_knowledge_documents, for the current
  // organization only (describeKnowledgeAndEventIsolation below).
  it('tables for trusted code only cannot be read at all', async () => {
    for (const table of ['EmailToken', '_prisma_migrations']) {
      await expect(
        asOrg(
          seeded.A.org,
          Prisma.sql`SELECT count(*) FROM ${Prisma.raw(`"${table}"`)}`,
        ),
      ).rejects.toThrow(/permission denied/);
    }
  });

  it("with organization A set, queries with no WHERE clause return only A's rows", async () => {
    const A = seeded.A;
    const orgCols = [
      'User',
      'Server',
      'Rule',
      'Incident',
      'Invitation',
      'IncidentEmbedding',
    ];
    for (const table of orgCols) {
      const rows = await asOrg<{ organizationId: string }[]>(
        A.org,
        Prisma.sql`SELECT "organizationId" FROM ${Prisma.raw(`"${table}"`)}`,
      );
      expect(rows.length).toBeGreaterThan(0);
      expect({
        table,
        orgs: [...new Set(rows.map((r) => r.organizationId))],
      }).toEqual({ table, orgs: [A.org] });
    }
    expect(
      await asOrg(A.org, Prisma.sql`SELECT id FROM "Organization"`),
    ).toEqual([{ id: A.org }]);
    expect(
      await asOrg(A.org, Prisma.sql`SELECT DISTINCT "serverId" FROM "Metric"`),
    ).toEqual([{ serverId: A.server }]);
    expect(await asOrg(A.org, Prisma.sql`SELECT id FROM "Alert"`)).toEqual([
      { id: A.alert },
    ]);
  });

  it('rows cannot be created in, or moved into, another organization', async () => {
    const { A, B } = seeded;
    await expect(
      execAsOrg(
        A.org,
        Prisma.sql`INSERT INTO "Server" (id, name, "apiKey", "organizationId")
                   VALUES (gen_random_uuid()::text, 'planted', ${`isk_planted_${runId}`}, ${B.org})`,
      ),
    ).rejects.toThrow(/row-level security/);
    await expect(
      execAsOrg(
        A.org,
        Prisma.sql`UPDATE "Rule" SET "organizationId" = ${B.org} WHERE id = ${A.rule}`,
      ),
    ).rejects.toThrow(/row-level security/);
    await expect(
      execAsOrg(
        A.org,
        Prisma.sql`INSERT INTO "Metric" (id, "serverId", "cpuUsage", "memUsage", "diskUsage")
                   VALUES (gen_random_uuid()::text, ${B.server}, 1, 1, 1)`,
      ),
    ).rejects.toThrow(/row-level security/);
  });

  it("another organization's rows cannot be changed or deleted", async () => {
    const { A, B } = seeded;
    expect(
      await execAsOrg(
        A.org,
        Prisma.sql`UPDATE "Server" SET name = 'taken over' WHERE id = ${B.server}`,
      ),
    ).toBe(0);
    expect(
      await execAsOrg(
        A.org,
        Prisma.sql`DELETE FROM "Alert" WHERE id = ${B.alert}`,
      ),
    ).toBe(0);
    expect(
      await execAsOrg(
        A.org,
        Prisma.sql`UPDATE "Incident" SET status = 'RESOLVED' WHERE id = ${B.incident}`,
      ),
    ).toBe(0);
    const server = await system.server.findUniqueOrThrow({
      where: { id: B.server },
    });
    const alert = await system.alert.findUnique({ where: { id: B.alert } });
    const incident = await system.incident.findUniqueOrThrow({
      where: { id: B.incident },
    });
    expect(server.name).toBe('policy-server-B');
    expect(alert).not.toBeNull();
    expect(incident.status).toBe('OPEN');
  });

  it('the organization setting ends with its transaction (safe with pooled connections)', async () => {
    await asOrg(seeded.A.org, Prisma.sql`SELECT 1`);
    const rows = await restricted.$queryRaw<
      { org: string | null }[]
    >`SELECT NULLIF(current_setting('app.current_org_id', true), '') AS org`;
    expect(rows[0].org).toBeNull();
    const servers = await restricted.$queryRaw<
      { n: number }[]
    >`SELECT count(*)::int AS n FROM "Server"`;
    expect(servers[0].n).toBe(0);
  });

  it('the restricted role cannot switch row-level security off or change tables', async () => {
    await expect(
      restricted.$transaction([
        restricted.$executeRaw`SET LOCAL row_security = off`,
        restricted.$queryRaw`SELECT count(*) FROM "Server"`,
      ]),
    ).rejects.toThrow(/row-level security/);
    await expect(
      restricted.$executeRaw`ALTER TABLE "Server" DISABLE ROW LEVEL SECURITY`,
    ).rejects.toThrow(/must be owner/);
    await expect(
      restricted.$executeRaw`DROP POLICY tenant_isolation ON "Server"`,
    ).rejects.toThrow(/must be owner/);
  });

  it('the API tenant client sets the organization only with the restricted role; rolled back to the owner it runs queries directly and row-level security is off', async () => {
    const { A, B } = seeded;
    const both = { id: { in: [A.server, B.server] } };
    const saved = { ...process.env };
    const clientWith = (databaseUrl: string | undefined) => {
      process.env.DATABASE_URL = databaseUrl;
      return new TenantPrismaService();
    };
    const restrictedClient = clientWith(saved.DATABASE_URL);
    const rolledBack = clientWith(saved.SYSTEM_DATABASE_URL); // DATABASE_URL back on the owner
    process.env = saved;
    try {
      const wrapRestricted = jest.spyOn(restrictedClient, '$transaction');
      const wrapRolledBack = jest.spyOn(rolledBack, '$transaction');

      expect(restrictedClient.rowLevelSecurity).toBe(true);
      expect(
        await restrictedClient
          .forOrg(A.org)
          .server.findMany({ where: both, select: { id: true } }),
      ).toEqual([{ id: A.server }]);
      expect(wrapRestricted).toHaveBeenCalledTimes(1);

      expect(rolledBack.rowLevelSecurity).toBe(false);
      const ownerRows = await rolledBack
        .forOrg(A.org)
        .server.findMany({ where: both, select: { id: true } });
      expect(ownerRows.map((r) => r.id).sort()).toEqual(
        [A.server, B.server].sort(),
      );
      expect(wrapRolledBack).not.toHaveBeenCalled();
    } finally {
      await restrictedClient.$disconnect();
      await rolledBack.$disconnect();
    }
  });

  describeKnowledgeAndEventIsolation({
    system,
    trusted: (run) => run(system),
    asOrg,
    execAsOrg,
    orgs: () => ({ A: seeded.A.org, B: seeded.B.org }),
    runId,
  });
});

// Keeps Jest from failing with "no tests" before the restricted role exists.
if (!hasRestrictedRole) {
  it.skip('row-level security policy tests need the restricted role in .env.rls-test', () => {});
}
