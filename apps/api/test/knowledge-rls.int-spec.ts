/**
 * Row-level security of the knowledge store and of events, checked in the local test database
 * (PGlite, or the CI Postgres container). The test connection is a superuser, which row-level
 * security never applies to, so each check switches to infrasentinel_app with SET LOCAL ROLE
 * inside its own transaction. The same cases run on the Neon test branch with the real restricted
 * login (rls-policies.e2e-spec.ts).
 */
import { Prisma, PrismaClient } from '@prisma/client';
import { resetDatabase } from './helpers/factory';
import { describeKnowledgeAndEventIsolation } from './helpers/knowledge-rls';

const prisma = new PrismaClient();
const runId = `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
const orgs = { A: '', B: '' };

// The local PGlite server closes a connection right after a failed query. Prisma then rolls the
// batch back on that connection, and sometimes reports "Server has closed the connection" in place
// of the real error (seen about once in 10 expected errors). Such a call is run again on a new
// connection, at most 3 times. This cannot hide a missing row-level security error: a statement
// the policies failed to block would succeed, and the test expecting the error would fail.
const CONNECTION_CLOSED = /Server has closed the connection/;
async function retryIfConnectionClosed<T>(run: () => Promise<T>): Promise<T> {
  for (let attempt = 1; ; attempt++) {
    try {
      return await run();
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      if (attempt >= 3 || !CONNECTION_CLOSED.test(message)) throw err;
    }
  }
}

// One short-lived client per check: the local PGlite server closes a connection after a failed
// query, and several checks expect one (a row-level security or permission error).
function asRestricted<T>(
  orgId: string | null,
  run: (client: PrismaClient) => Prisma.PrismaPromise<T>,
): Promise<T> {
  return retryIfConnectionClosed(() => asRestrictedOnce(orgId, run));
}

async function asRestrictedOnce<T>(
  orgId: string | null,
  run: (client: PrismaClient) => Prisma.PrismaPromise<T>,
): Promise<T> {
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
  } finally {
    await client.$disconnect();
  }
}

beforeAll(async () => {
  await resetDatabase(prisma);
  orgs.A = (
    await prisma.organization.create({ data: { name: `Knowledge A ${runId}` } })
  ).id;
  orgs.B = (
    await prisma.organization.create({ data: { name: `Knowledge B ${runId}` } })
  ).id;
});

// A failed query on any connection also closes the others on the local PGlite server: start each
// test with a new connection for the trusted client.
afterEach(async () => {
  await prisma.$disconnect();
});

afterAll(async () => {
  await prisma.$disconnect();
});

describeKnowledgeAndEventIsolation({
  system: prisma,
  trusted: (run) =>
    retryIfConnectionClosed(async () => {
      const client = new PrismaClient();
      try {
        return await run(client);
      } finally {
        await client.$disconnect();
      }
    }),
  runId,
  orgs: () => orgs,
  asOrg: <T = unknown[]>(orgId: string | null, sql: Prisma.Sql) =>
    asRestricted<T>(orgId, (client) => client.$queryRaw<T>(sql)),
  execAsOrg: (orgId: string | null, sql: Prisma.Sql) =>
    asRestricted<number>(orgId, (client) => client.$executeRaw(sql)),
});
