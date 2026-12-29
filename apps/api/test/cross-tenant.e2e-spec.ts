/**
 * Cross-tenant isolation: a member of organization A must not be able to read or change
 * organization B's servers, metrics, rules, alerts, incidents, invitations, members or assistant
 * data through any endpoint. Runs only against the Neon test branch (see rls-test-env.ts):
 *
 *   pnpm --filter api test:cross-tenant
 *
 * It must pass before and after row-level security is enabled. Each run creates two fresh test
 * organizations through the API (plus alerts and incidents through the trusted connection, since
 * only the rule engine creates those) and deletes everything it created at the end.
 *
 * The assistant-conversation cases need migration 20261216120000_add_assistant_conversations on
 * the branch; their restricted-role checks run only when .env.rls-test has the restricted role.
 */
import { Test } from '@nestjs/testing';
import { ValidationPipe } from '@nestjs/common';
import {
  FastifyAdapter,
  NestFastifyApplication,
} from '@nestjs/platform-fastify';
import request from 'supertest';
import * as http from 'http';
import type { AddressInfo } from 'net';
import { Prisma, PrismaClient } from '@prisma/client';
import { SchedulerRegistry } from '@nestjs/schedule';
import { AppModule } from '../src/app.module';

interface Org {
  label: string;
  token: string;
  orgId: string;
  userId: string;
  serverId: string;
  apiKey: string;
  ruleId: string;
  incidentId: string;
  alertId: string;
}

const runId = `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
const system = new PrismaClient({
  datasourceUrl: process.env.SYSTEM_DATABASE_URL,
});
let app: NestFastifyApplication;
let fakeAi: http.Server;
/** Every request the API sent to the (fake) ai-service. */
const aiRequests: { path: string; body: Record<string, unknown> }[] = [];
const A = { label: 'A' } as Org;
const B = { label: 'B' } as Org;

const server = () => app.getHttpServer();
const auth = (org: Org) => ({ Authorization: `Bearer ${org.token}` });
const get = (org: Org, url: string) =>
  request(server()).get(url).set(auth(org));
const post = (org: Org, url: string, body: object = {}) =>
  request(server()).post(url).set(auth(org)).send(body);
const patch = (org: Org, url: string, body: object = {}) =>
  request(server()).patch(url).set(auth(org)).send(body);
const del = (org: Org, url: string) =>
  request(server()).delete(url).set(auth(org));

function claims(token: string): { sub: string; organizationId: string } {
  return JSON.parse(
    Buffer.from(token.split('.')[1], 'base64url').toString('utf8'),
  ) as { sub: string; organizationId: string };
}

function startFakeAiService(): Promise<string> {
  fakeAi = http.createServer((req, res) => {
    let raw = '';
    req.on('data', (chunk: Buffer) => (raw += chunk.toString()));
    req.on('end', () => {
      let body: Record<string, unknown> = {};
      try {
        body = JSON.parse(raw || '{}') as Record<string, unknown>;
      } catch {
        // not JSON: keep the empty body
      }
      aiRequests.push({ path: req.url ?? '', body });
      res.writeHead(200, { 'Content-Type': 'application/json' });
      // The scope names the asking organization, so a follow-up shows whose scope it was given.
      res.end(
        JSON.stringify({
          answer: 'fake answer',
          sources: [],
          indexed: 0,
          scope: { serverIds: [`scope-of-${String(body.organizationId)}`] },
        }),
      );
    });
  });
  return new Promise((resolve) =>
    fakeAi.listen(0, '127.0.0.1', () =>
      resolve(`http://127.0.0.1:${(fakeAi.address() as AddressInfo).port}`),
    ),
  );
}

async function createOrg(org: Org) {
  const signup = await request(server())
    .post('/auth/signup')
    .send({
      email: `rls-${org.label.toLowerCase()}-${runId}@example.test`,
      password: 'cross-tenant-test-1',
      organizationName: `Cross-tenant test ${org.label} ${runId}`,
    })
    .expect(201);
  org.token = (signup.body as { accessToken: string }).accessToken;
  ({ sub: org.userId, organizationId: org.orgId } = claims(org.token));

  const srv = await post(org, '/servers', {
    name: `server-${org.label}-${runId}`,
    hostname: `host-${org.label}`,
  }).expect(201);
  ({ id: org.serverId, apiKey: org.apiKey } = srv.body as {
    id: string;
    apiKey: string;
  });

  await request(server())
    .post('/agent/metrics')
    .set('x-api-key', org.apiKey)
    .send({ cpuUsage: 10, memUsage: 20, diskUsage: 30 })
    .expect(201);

  const rule = await post(org, '/rules', {
    name: `CPU high ${org.label}`,
    ruleType: 'METRIC_THRESHOLD',
    metricField: 'CPU_USAGE',
    operator: 'GREATER_THAN',
    threshold: 99,
    durationSeconds: 60,
    severity: 'HIGH',
  }).expect(201);
  org.ruleId = (rule.body as { id: string }).id;

  await post(org, '/organizations/invitations', {
    email: `rls-invite-${org.label.toLowerCase()}-${runId}@example.test`,
    role: 'VIEWER',
  }).expect(201);

  // Alerts and incidents are created only by the rule engine, so they are added directly.
  const incident = await system.incident.create({
    data: {
      title: `Incident of ${org.label} ${runId}`,
      severity: 'HIGH',
      organizationId: org.orgId,
    },
  });
  org.incidentId = incident.id;
  const alert = await system.alert.create({
    data: {
      ruleId: org.ruleId,
      serverId: org.serverId,
      incidentId: incident.id,
      details: { test: runId },
    },
  });
  org.alertId = alert.id;
}

async function deleteTestData() {
  const orgIds = [A.orgId, B.orgId].filter(Boolean);
  if (orgIds.length === 0) return;
  const inOrgs = { organizationId: { in: orgIds } };
  await system.incidentEmbedding.deleteMany({ where: inOrgs });
  await system.alert.deleteMany({ where: { rule: inOrgs } });
  await system.incident.deleteMany({ where: inOrgs });
  await system.metric.deleteMany({ where: { server: inOrgs } });
  await system.event.deleteMany({ where: inOrgs });
  await system.invitation.deleteMany({ where: inOrgs });
  await system.rule.deleteMany({ where: inOrgs });
  await system.server.deleteMany({ where: inOrgs });
  await system.user.deleteMany({ where: inOrgs }); // email tokens go with their user
  await system.organization.deleteMany({ where: { id: { in: orgIds } } });
}

beforeAll(async () => {
  process.env.AI_SERVICE_URL = await startFakeAiService();

  const moduleRef = await Test.createTestingModule({
    imports: [AppModule],
  }).compile();
  // The same adapter and validation settings as main.ts.
  app = moduleRef.createNestApplication<NestFastifyApplication>(
    new FastifyAdapter(),
    { logger: ['error'] },
  );
  app.useGlobalPipes(new ValidationPipe({ whitelist: true, transform: true }));
  await app.init();
  await app.getHttpAdapter().getInstance().ready();
  // The rule engine's scheduled jobs are not under test; stopping them keeps them from touching
  // the test data and from running while the app shuts down.
  app
    .get(SchedulerRegistry)
    .getCronJobs()
    .forEach((job) => void job.stop());

  await createOrg(A);
  await createOrg(B);
}, 300_000);

afterAll(async () => {
  try {
    await deleteTestData();
  } finally {
    await app?.close();
    await system.$disconnect();
    await new Promise((resolve) => fakeAi?.close(resolve));
  }
}, 300_000);

describe('servers', () => {
  it('the list shows only my servers', async () => {
    const res = await get(A, '/servers').expect(200);
    const ids = (res.body as { id: string }[]).map((s) => s.id);
    expect(ids).toEqual([A.serverId]);
  });

  it("another org's server cannot be read, renamed, deleted, re-keyed or scored", async () => {
    await get(A, `/servers/${B.serverId}/metrics`).expect(404);
    await get(A, `/servers/${B.serverId}/anomaly-score`).expect(404);
    await patch(A, `/servers/${B.serverId}`, { name: 'taken over' }).expect(
      404,
    );
    await del(A, `/servers/${B.serverId}`).expect(404);
    await post(A, `/servers/${B.serverId}/regenerate-key`).expect(404);

    const after = await system.server.findUniqueOrThrow({
      where: { id: B.serverId },
    });
    expect(after.name).toBe(`server-B-${runId}`);
    expect(after.apiKey).toBe(B.apiKey);
    expect(after.organizationId).toBe(B.orgId);
  });
});

describe('metrics', () => {
  it('my server metrics contain only my server', async () => {
    const res = await get(A, `/servers/${A.serverId}/metrics`).expect(200);
    const body = res.body as { metrics: { serverId: string }[] };
    expect(body.metrics.length).toBeGreaterThan(0);
    expect(new Set(body.metrics.map((m) => m.serverId))).toEqual(
      new Set([A.serverId]),
    );
  });

  it("an agent key writes only to its own server, even if the body names another org's server", async () => {
    const before = await system.metric.count({
      where: { serverId: B.serverId },
    });
    await request(server())
      .post('/agent/metrics')
      .set('x-api-key', A.apiKey)
      .send({ cpuUsage: 11, memUsage: 21, diskUsage: 31, serverId: B.serverId })
      .expect(201);
    expect(await system.metric.count({ where: { serverId: B.serverId } })).toBe(
      before,
    );
  });
});

describe('rules', () => {
  it('the list shows only my rules', async () => {
    const res = await get(A, '/rules').expect(200);
    expect((res.body as { id: string }[]).map((r) => r.id)).toEqual([A.ruleId]);
  });

  it("another org's rule cannot be edited, switched off or deleted", async () => {
    await patch(A, `/rules/${B.ruleId}`, { name: 'taken over' }).expect(404);
    await patch(A, `/rules/${B.ruleId}/toggle`, { isActive: false });
    await del(A, `/rules/${B.ruleId}`).expect(404);

    const after = await system.rule.findUniqueOrThrow({
      where: { id: B.ruleId },
    });
    expect(after.name).toBe('CPU high B');
    expect(after.isActive).toBe(true);
    expect(after.organizationId).toBe(B.orgId);
  });

  it('a rule cannot be moved into, or created in, another org', async () => {
    await patch(A, `/rules/${A.ruleId}`, { organizationId: B.orgId }).expect(
      200,
    );
    const moved = await system.rule.findUniqueOrThrow({
      where: { id: A.ruleId },
    });
    expect(moved.organizationId).toBe(A.orgId);

    const created = await post(A, '/rules', {
      name: `Planted ${runId}`,
      ruleType: 'HEARTBEAT_MISSING',
      durationSeconds: 300,
      severity: 'LOW',
      organizationId: B.orgId,
    }).expect(201);
    const planted = await system.rule.findUniqueOrThrow({
      where: { id: (created.body as { id: string }).id },
    });
    expect(planted.organizationId).toBe(A.orgId);
    await del(A, `/rules/${planted.id}`).expect(200);
  });
});

describe('incidents and alerts', () => {
  it('the incident list (also used by the alert bell) shows only my incidents and alerts', async () => {
    const res = await get(A, '/incidents').expect(200);
    const incidents = res.body as { id: string; alerts: { id: string }[] }[];
    expect(incidents.map((i) => i.id)).toEqual([A.incidentId]);
    expect(incidents.flatMap((i) => i.alerts.map((a) => a.id))).toEqual([
      A.alertId,
    ]);
  });

  it('the dashboard counts only my servers, incidents and alerts', async () => {
    const res = await get(A, '/incidents/dashboard-summary').expect(200);
    const body = res.body as {
      servers: { total: number };
      openIncidents: number;
      activeRules: number;
      recentAlerts: { id: string }[];
    };
    expect(body.servers.total).toBe(1);
    expect(body.openIncidents).toBe(1);
    expect(body.activeRules).toBe(1);
    expect(body.recentAlerts.map((a) => a.id)).toEqual([A.alertId]);
  });

  it("another org's incident cannot be resolved, and its alerts stay open", async () => {
    await patch(A, `/incidents/${B.incidentId}/status`, {
      status: 'RESOLVED',
    }).expect(404);

    const incident = await system.incident.findUniqueOrThrow({
      where: { id: B.incidentId },
    });
    const alert = await system.alert.findUniqueOrThrow({
      where: { id: B.alertId },
    });
    expect(incident.status).toBe('OPEN');
    expect(alert.status).toBe('OPEN');
  });
});

describe('organization, members and invitations', () => {
  it('"my organization" is always my own', async () => {
    const res = await get(A, '/organizations/me').expect(200);
    expect((res.body as { id: string }).id).toBe(A.orgId);
  });

  it('the member list shows only my members', async () => {
    const res = await get(A, '/organizations/members').expect(200);
    expect((res.body as { id: string }[]).map((m) => m.id)).toEqual([A.userId]);
  });

  it("another org's member's role cannot be changed", async () => {
    await patch(A, `/organizations/members/${B.userId}/role`, {
      role: 'VIEWER',
    }).expect(404);
    const user = await system.user.findUniqueOrThrow({
      where: { id: B.userId },
    });
    expect(user.role).toBe('OWNER');
  });

  it('renaming my organization changes only mine', async () => {
    await patch(A, '/organizations/settings', {
      name: `Renamed A ${runId}`,
      id: B.orgId,
      organizationId: B.orgId,
    }).expect(200);
    const orgB = await system.organization.findUniqueOrThrow({
      where: { id: B.orgId },
    });
    expect(orgB.name).toBe(`Cross-tenant test B ${runId}`);
  });

  it('the invitation list shows only my invitations', async () => {
    const res = await get(A, '/organizations/invitations').expect(200);
    const invitations = res.body as { organizationId: string }[];
    expect(invitations.length).toBe(1);
    expect(invitations.every((i) => i.organizationId === A.orgId)).toBe(true);
  });
});

describe('assistant', () => {
  it('questions and reindexing always use my organization, whatever the body says', async () => {
    aiRequests.length = 0;
    await post(A, '/rag/query', {
      question: 'What happened?',
      organizationId: B.orgId,
    }).expect(201);
    await post(A, '/rag/reindex', { organizationId: B.orgId }).expect(201);

    const sent = aiRequests.filter((r) => r.path.startsWith('/rag/'));
    expect(sent.map((r) => r.path)).toEqual(['/rag/query', '/rag/reindex']);
    expect(sent.every((r) => r.body.organizationId === A.orgId)).toBe(true);
  });
});

describe('assistant conversations', () => {
  const conv = { A: '', B: '' };
  const ask = (org: Org, body: Record<string, unknown>, token = org.token) =>
    request(server())
      .post('/rag/query')
      .set({ Authorization: `Bearer ${token}` })
      .send(body);
  const queries = () => aiRequests.filter((r) => r.path === '/rag/query');

  beforeAll(async () => {
    for (const org of [A, B]) {
      const res = await ask(org, {
        question: `What happened to ${org.label}?`,
      }).expect(201);
      conv[org.label as 'A' | 'B'] = (
        res.body as { conversationId: string }
      ).conversationId;
    }
  });

  it('each question is saved in a conversation of the asking organization and user', async () => {
    for (const org of [A, B]) {
      const id = conv[org.label as 'A' | 'B'];
      expect(id).toMatch(/^[0-9a-f-]{36}$/);
      const saved = await system.assistantConversation.findUniqueOrThrow({
        where: { id },
        include: { messages: true },
      });
      expect(saved.organizationId).toBe(org.orgId);
      expect(saved.userId).toBe(org.userId);
      expect(saved.messages.map((m) => m.organizationId)).toEqual([
        org.orgId,
        org.orgId,
      ]);
    }
  });

  it("my list shows only my conversations, and another org's can't be opened, continued or deleted", async () => {
    const list = await get(A, '/rag/conversations').expect(200);
    const ids = (list.body as { id: string }[]).map((c) => c.id);
    expect(ids).toContain(conv.A);
    expect(ids).not.toContain(conv.B);

    await get(A, `/rag/conversations/${conv.B}`).expect(404);
    const before = queries().length;
    await ask(A, { question: 'And then?', conversationId: conv.B }).expect(404);
    expect(queries().length).toBe(before); // refused before the AI service was asked
    await del(A, `/rag/conversations/${conv.B}`).expect(404);

    expect(
      await system.assistantMessage.count({
        where: { conversationId: conv.B },
      }),
    ).toBe(2);
  });

  it("another user of my own organization can't see, continue or delete my conversation", async () => {
    const invitation = await system.invitation.findFirstOrThrow({
      where: { organizationId: A.orgId, status: 'PENDING' },
    });
    const accepted = await request(server())
      .post('/auth/accept-invitation')
      .send({ token: invitation.token, password: 'cross-tenant-test-2' })
      .expect(200);
    const colleague = (accepted.body as { accessToken: string }).accessToken;
    expect(claims(colleague).organizationId).toBe(A.orgId);
    const asColleague = { Authorization: `Bearer ${colleague}` };

    const list = await request(server())
      .get('/rag/conversations')
      .set(asColleague)
      .expect(200);
    expect(list.body).toEqual([]);
    await request(server())
      .get(`/rag/conversations/${conv.A}`)
      .set(asColleague)
      .expect(404);
    await ask(
      A,
      { question: 'And then?', conversationId: conv.A },
      colleague,
    ).expect(404);
    await request(server())
      .delete(`/rag/conversations/${conv.A}`)
      .set(asColleague)
      .expect(404);
    expect(
      await system.assistantConversation.count({ where: { id: conv.A } }),
    ).toBe(1);
  });

  it('a follow-up gets only my own history and scope; history, scope and organization in the body are ignored', async () => {
    aiRequests.length = 0;
    await ask(A, {
      question: 'Is it back?',
      conversationId: conv.A,
      organizationId: B.orgId,
      history: [{ role: 'user', content: `asked by B ${runId}` }],
      previousScope: { serverIds: [B.serverId] },
    }).expect(201);

    const [sent] = queries();
    expect(sent.body.organizationId).toBe(A.orgId);
    expect(sent.body.previousScope).toEqual({
      serverIds: [`scope-of-${A.orgId}`],
    });
    const history = sent.body.history as { role: string; content: string }[];
    expect(history.map((m) => m.content)).toEqual([
      'What happened to A?',
      'fake answer',
    ]);
    expect(JSON.stringify(sent.body)).not.toContain(B.serverId);
  });

  describe('in the database, as the restricted role', () => {
    const restrictedIt =
      process.env.CROSS_TENANT_RESTRICTED_ROLE === '1' ? it : it.skip;
    let restricted: PrismaClient;

    beforeAll(() => {
      restricted = new PrismaClient({
        datasourceUrl: process.env.DATABASE_URL,
      });
    });

    afterAll(async () => {
      await restricted.$disconnect();
    });

    /** One statement as the restricted role, with the organization set for that transaction only. */
    async function asOrg<T>(
      orgId: string | null,
      run: (c: PrismaClient) => Prisma.PrismaPromise<T>,
    ): Promise<T> {
      if (orgId === null) return run(restricted);
      const [, result] = await restricted.$transaction([
        restricted.$executeRaw`SELECT set_config('app.current_org_id', ${orgId}, true)`,
        run(restricted),
      ]);
      return result;
    }

    restrictedIt(
      'an organization sees only its own conversations and messages; with none set, nothing',
      async () => {
        const convs = await asOrg<{ organizationId: string }[]>(
          A.orgId,
          (c) =>
            c.$queryRaw`SELECT DISTINCT "organizationId" FROM "AssistantConversation"`,
        );
        expect(convs).toEqual([{ organizationId: A.orgId }]);
        const msgs = await asOrg<{ organizationId: string }[]>(
          A.orgId,
          (c) =>
            c.$queryRaw`SELECT DISTINCT "organizationId" FROM "AssistantMessage"`,
        );
        expect(msgs).toEqual([{ organizationId: A.orgId }]);
        const none = await asOrg<{ n: number }[]>(
          null,
          (c) =>
            c.$queryRaw`SELECT (SELECT count(*) FROM "AssistantConversation")::int
              + (SELECT count(*) FROM "AssistantMessage")::int AS n`,
        );
        expect(none).toEqual([{ n: 0 }]);
      },
    );

    restrictedIt(
      "another organization's conversation can't be created, changed or deleted",
      async () => {
        await expect(
          asOrg(
            A.orgId,
            (c) => c.$executeRaw`INSERT INTO "AssistantConversation"
              ("id", "organizationId", "userId", "title", "updatedAt")
              VALUES (gen_random_uuid()::text, ${B.orgId}, ${B.userId}, 'x', now())`,
          ),
        ).rejects.toThrow(/row-level security/);
        expect(
          await asOrg(
            A.orgId,
            (c) => c.$executeRaw`UPDATE "AssistantConversation"
              SET "title" = 'taken' WHERE "id" = ${conv.B}`,
          ),
        ).toBe(0);
        expect(
          await asOrg(
            A.orgId,
            (c) =>
              c.$executeRaw`DELETE FROM "AssistantConversation" WHERE "id" = ${conv.B}`,
          ),
        ).toBe(0);
        const b = await system.assistantConversation.findUniqueOrThrow({
          where: { id: conv.B },
        });
        expect(b.title).toBe('What happened to B?');
      },
    );

    restrictedIt(
      "a message can't point at another organization's conversation, and messages are never edited",
      async () => {
        // Labelled with the caller's organization, the row passes the policy, but the two-column
        // key finds no conversation with that id in that organization.
        await expect(
          asOrg(
            A.orgId,
            (c) => c.$executeRaw`INSERT INTO "AssistantMessage"
              ("id", "conversationId", "organizationId", "role", "content")
              VALUES (gen_random_uuid()::text, ${conv.B}, ${A.orgId}, 'user', 'x')`,
          ),
        ).rejects.toThrow(/foreign key/);
        await expect(
          asOrg(
            A.orgId,
            (c) =>
              c.$executeRaw`UPDATE "AssistantMessage" SET "content" = 'changed'`,
          ),
        ).rejects.toThrow(/permission denied/);
        expect(
          await system.assistantMessage.count({
            where: { conversationId: conv.B },
          }),
        ).toBe(2);
      },
    );
  });
});
