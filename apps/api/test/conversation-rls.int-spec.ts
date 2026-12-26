/**
 * Row-level security of the assistant's conversations (R5), checked in the local test database
 * (PGlite, or the CI Postgres container). As in knowledge-rls.int-spec.ts, the test connection is a
 * superuser, so each check switches to infrasentinel_app with SET LOCAL ROLE inside its own
 * transaction, with the organization set the way TenantPrismaService sets it.
 */
import { Prisma, PrismaClient } from '@prisma/client';
import { resetDatabase } from './helpers/factory';
import { TenantPrismaService } from '../src/prisma/tenant-prisma.service';

const prisma = new PrismaClient();
const runId = `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
const ids = { orgA: '', orgB: '', userA: '', userB: '', convA: '', convB: '' };

// The local PGlite server closes a connection after a failed query, and Prisma may then report
// "Server has closed the connection" instead of the real error (knowledge-rls.int-spec.ts). Such a
// call is retried on a new connection; a statement the policies failed to block would still succeed
// and fail the test.
const CONNECTION_CLOSED = /Server has closed the connection/;

async function asOrg<T>(
  orgId: string | null,
  run: (client: PrismaClient) => Prisma.PrismaPromise<T>,
): Promise<T> {
  for (let attempt = 1; ; attempt++) {
    const client = new PrismaClient();
    try {
      const steps: Prisma.PrismaPromise<unknown>[] = [
        client.$executeRaw`SET LOCAL ROLE infrasentinel_app`,
      ];
      if (orgId !== null) {
        steps.push(
          client.$executeRaw`SELECT set_config('app.current_org_id', ${orgId}, true)`,
        );
      }
      const results = await client.$transaction([...steps, run(client)]);
      return results[results.length - 1] as T;
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      if (attempt >= 3 || !CONNECTION_CLOSED.test(message)) throw err;
    } finally {
      await client.$disconnect();
    }
  }
}

async function retryClosedConnection<T>(run: () => Promise<T>): Promise<T> {
  for (let attempt = 1; ; attempt++) {
    try {
      return await run();
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      if (attempt >= 3 || !CONNECTION_CLOSED.test(message)) throw err;
    }
  }
}

const count = (orgId: string | null, table: 'conv' | 'msg') =>
  asOrg<{ n: number }[]>(orgId, (c) =>
    table === 'conv'
      ? c.$queryRaw`SELECT count(*)::int AS n FROM "AssistantConversation"`
      : c.$queryRaw`SELECT count(*)::int AS n FROM "AssistantMessage"`,
  ).then((rows) => rows[0].n);

beforeAll(async () => {
  await resetDatabase(prisma);
  for (const side of ['A', 'B'] as const) {
    const org = await prisma.organization.create({
      data: { name: `Conversations ${side} ${runId}` },
    });
    const user = await prisma.user.create({
      data: {
        email: `conv.${side.toLowerCase()}.${runId}@example.com`,
        passwordHash: 'not-a-real-hash',
        organizationId: org.id,
      },
    });
    const conv = await prisma.assistantConversation.create({
      data: {
        organizationId: org.id,
        userId: user.id,
        title: `Question of ${side}`,
        // the messages take the conversation's organization (the two-column key)
        messages: {
          create: [
            { role: 'user', content: `asked by ${side}` },
            {
              role: 'assistant',
              content: `answer for ${side}`,
              scope: { servers: [`${side}-web-01`] },
            },
          ],
        },
      },
    });
    ids[`org${side}`] = org.id;
    ids[`user${side}`] = user.id;
    ids[`conv${side}`] = conv.id;
  }
});

afterEach(async () => {
  await prisma.$disconnect();
});

afterAll(async () => {
  await prisma.$disconnect();
});

describe('assistant conversations (restricted role)', () => {
  it('an organization sees only its own conversations and messages', async () => {
    expect(await count(ids.orgA, 'conv')).toBe(1);
    expect(await count(ids.orgA, 'msg')).toBe(2);
    const titles = await asOrg<{ title: string }[]>(
      ids.orgA,
      (c) => c.$queryRaw`SELECT title FROM "AssistantConversation"`,
    );
    expect(titles).toEqual([{ title: 'Question of A' }]);
  });

  it('transactionForOrg sets the organization for its own queries only', async () => {
    // The test connection is a superuser (row-level security off), so the transaction path is
    // switched on here and the queries take the restricted role, as on the real database.
    // Only the database calls are retried, on a new client, and only for the PGlite closed-connection
    // error (as in asOrg); the assertions below run once, outside the retry.
    const { seen, after } = await retryClosedConnection(async () => {
      const tenant = new TenantPrismaService();
      Object.defineProperty(tenant, 'rowLevelSecurity', { value: true });
      try {
        const seen = await tenant.transactionForOrg(ids.orgA, async (db) => {
          await db.$executeRaw`SET LOCAL ROLE infrasentinel_app`;
          const titles = await db.$queryRaw<
            { title: string }[]
          >`SELECT title FROM "AssistantConversation"`;
          const messages = await db.$queryRaw<
            { n: number }[]
          >`SELECT count(*)::int AS n FROM "AssistantMessage"`;
          return { titles, messages: messages[0].n };
        });
        const after = await tenant.$queryRaw<
          { org: string | null; who: string }[]
        >`SELECT current_setting('app.current_org_id', true) AS org, current_user::text AS who`;
        return { seen, after };
      } finally {
        await tenant.$disconnect();
      }
    });
    expect(seen).toEqual({
      titles: [{ title: 'Question of A' }],
      messages: 2,
    });
    expect(after[0].org ?? '').toBe('');
    expect(after[0].who).not.toBe('infrasentinel_app');
  });

  it('without an organization nothing is visible', async () => {
    expect(await count(null, 'conv')).toBe(0);
    expect(await count(null, 'msg')).toBe(0);
  });

  it("another organization's conversation can't be created, changed or deleted", async () => {
    await expect(
      asOrg(
        ids.orgA,
        (c) => c.$executeRaw`INSERT INTO "AssistantConversation"
          ("id", "organizationId", "userId", "title", "updatedAt")
          VALUES (${`conv-x-${runId}`}, ${ids.orgB}, ${ids.userB}, 'x', now())`,
      ),
    ).rejects.toThrow(/row-level security/);
    expect(
      await asOrg(
        ids.orgA,
        (
          c,
        ) => c.$executeRaw`UPDATE "AssistantConversation" SET "title" = 'taken'
          WHERE "id" = ${ids.convB}`,
      ),
    ).toBe(0);
    expect(
      await asOrg(
        ids.orgA,
        (c) =>
          c.$executeRaw`DELETE FROM "AssistantConversation" WHERE "id" = ${ids.convB}`,
      ),
    ).toBe(0);
    expect(await count(ids.orgB, 'conv')).toBe(1);
  });

  it("a message can't be added to another organization's conversation", async () => {
    // Labelled with the caller's organization, the row passes the policy, but the two-column key
    // finds no conversation with that id in that organization.
    await expect(
      asOrg(
        ids.orgA,
        (c) => c.$executeRaw`INSERT INTO "AssistantMessage"
          ("id", "conversationId", "organizationId", "role", "content")
          VALUES (${`msg-x-${runId}`}, ${ids.convB}, ${ids.orgA}, 'user', 'x')`,
      ),
    ).rejects.toThrow(/foreign key/);
    expect(await count(ids.orgB, 'msg')).toBe(2);
  });

  it('a message has only the user or assistant role, and is never edited', async () => {
    await expect(
      asOrg(
        ids.orgA,
        (c) => c.$executeRaw`INSERT INTO "AssistantMessage"
          ("id", "conversationId", "organizationId", "role", "content")
          VALUES (${`msg-s-${runId}`}, ${ids.convA}, ${ids.orgA}, 'system', 'x')`,
      ),
    ).rejects.toThrow(/AssistantMessage_role_check/);
    await expect(
      asOrg(
        ids.orgA,
        (c) =>
          c.$executeRaw`UPDATE "AssistantMessage" SET "content" = 'changed'`,
      ),
    ).rejects.toThrow(/permission denied/);
  });

  it("deleting a user deletes that user's conversations and messages", async () => {
    const user = await prisma.user.create({
      data: {
        email: `conv.gone.${runId}@example.com`,
        passwordHash: 'not-a-real-hash',
        organizationId: ids.orgA,
      },
    });
    await prisma.assistantConversation.create({
      data: {
        organizationId: ids.orgA,
        userId: user.id,
        title: 'to be removed',
        messages: {
          create: [{ role: 'user', content: 'q' }],
        },
      },
    });
    await prisma.user.delete({ where: { id: user.id } });
    expect(
      await prisma.assistantConversation.count({ where: { userId: user.id } }),
    ).toBe(0);
    expect(
      await prisma.assistantMessage.count({
        where: { organizationId: ids.orgA },
      }),
    ).toBe(2);
  });
});
