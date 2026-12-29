/**
 * Row-level security of "KnowledgeDocument" and the restricted role's read access to "Event"
 * (migration 20261214120000_add_knowledge_documents), as raw SQL run as infrasentinel_app.
 *
 * The same cases run twice: locally on PGlite / the CI Postgres container (the test connection is
 * a superuser that switches with SET LOCAL ROLE, knowledge-rls.int-spec.ts) and on the Neon test
 * branch with the real restricted login (rls-policies.e2e-spec.ts).
 */
import { Prisma, PrismaClient } from '@prisma/client';

/** Runs one query as the restricted role, with the organization set (or none) for that transaction. */
export type AsOrg = <T = unknown[]>(
  orgId: string | null,
  sql: Prisma.Sql,
) => Promise<T>;
/** Runs one statement as the restricted role and returns the number of rows it changed. */
export type ExecAsOrg = (
  orgId: string | null,
  sql: Prisma.Sql,
) => Promise<number>;

export interface KnowledgeRlsContext {
  system: PrismaClient; // trusted connection (table owner or superuser)
  /** Runs trusted code that is expected to fail (PGlite needs a fresh connection for it). */
  trusted: <T>(run: (client: PrismaClient) => Promise<T>) => Promise<T>;
  asOrg: AsOrg;
  execAsOrg: ExecAsOrg;
  orgs: () => { A: string; B: string };
  runId: string;
}

interface Doc {
  org: string | null;
  sourceType: 'INCIDENT' | 'RULE' | 'RUNBOOK';
  sourceId: string;
}

async function insertDocument(system: PrismaClient, doc: Doc): Promise<void> {
  await system.$executeRaw`
    INSERT INTO "KnowledgeDocument" ("organizationId", "sourceType", "sourceId", title, content,
      "contentHash", "docVersion", "embeddingModel", embedding, tsv)
    VALUES (${doc.org}, ${doc.sourceType}, ${doc.sourceId}, ${doc.sourceId}, 'knowledge rls test',
      'hash', 1, 'test-model', array_fill(0.1::real, ARRAY[384])::vector,
      to_tsvector('english', 'knowledge rls test'))`;
}

export function describeKnowledgeAndEventIsolation(
  ctx: KnowledgeRlsContext,
): void {
  const { system, trusted, asOrg, execAsOrg, runId } = ctx;
  const ids = {
    docA: `kd-incident-A-${runId}`,
    docB: `kd-incident-B-${runId}`,
    runbook: `kd-runbook-${runId}`,
    eventA: '',
    eventB: '',
    eventNone: '',
  };

  describe('knowledge documents and events (restricted role)', () => {
    beforeAll(async () => {
      const { A, B } = ctx.orgs();
      await insertDocument(system, {
        org: A,
        sourceType: 'INCIDENT',
        sourceId: ids.docA,
      });
      await insertDocument(system, {
        org: B,
        sourceType: 'INCIDENT',
        sourceId: ids.docB,
      });
      await insertDocument(system, {
        org: null,
        sourceType: 'RUNBOOK',
        sourceId: ids.runbook,
      });
      const event = (organizationId: string | null) =>
        system.event.create({
          data: {
            eventType: 'SSH_LOGIN_FAILURE',
            source: 'knowledge-rls-test',
            message: `knowledge rls test ${runId}`,
            metadata: {},
            organizationId,
          },
        });
      ids.eventA = (await event(A)).id;
      ids.eventB = (await event(B)).id;
      ids.eventNone = (await event(null)).id;
    }, 120_000);

    afterAll(async () => {
      await system.$executeRaw`DELETE FROM "KnowledgeDocument" WHERE "sourceId" IN (${ids.docA}, ${ids.docB}, ${ids.runbook})`;
      await system.event.deleteMany({
        where: {
          id: { in: [ids.eventA, ids.eventB, ids.eventNone].filter(Boolean) },
        },
      });
    }, 120_000);

    const mine = (rows: { sourceId: string }[]) =>
      rows
        .map((r) => r.sourceId)
        .filter((id) => id.endsWith(runId))
        .sort();

    it('the checks really run as the restricted role', async () => {
      const rows = await asOrg<{ who: string }[]>(
        null,
        Prisma.sql`SELECT current_user AS who`,
      );
      expect(rows[0].who).toBe('infrasentinel_app');
    });

    it("an organization reads its own documents and the shared runbooks, never another organization's", async () => {
      const rows = await asOrg<{ sourceId: string }[]>(
        ctx.orgs().A,
        Prisma.sql`SELECT "sourceId" FROM "KnowledgeDocument"`,
      );
      expect(mine(rows)).toEqual([ids.docA, ids.runbook].sort());
    });

    it('without an organization set, only shared runbooks are visible', async () => {
      const rows = await asOrg<
        { sourceId: string; organizationId: string | null }[]
      >(
        null,
        Prisma.sql`SELECT "sourceId", "organizationId" FROM "KnowledgeDocument"`,
      );
      expect(rows.filter((r) => r.organizationId !== null)).toEqual([]);
      expect(mine(rows)).toEqual([ids.runbook]);
    });

    it('the restricted role cannot create, change or delete a shared runbook', async () => {
      const A = ctx.orgs().A;
      await expect(
        execAsOrg(
          A,
          Prisma.sql`INSERT INTO "KnowledgeDocument" ("organizationId", "sourceType", "sourceId", title,
                       content, "contentHash", "docVersion", "embeddingModel", embedding, tsv)
                     VALUES (NULL, 'RUNBOOK', ${`kd-planted-runbook-${runId}`}, 't', 'c', 'h', 1, 'm',
                       array_fill(0.1::real, ARRAY[384])::vector, to_tsvector('c'))`,
        ),
      ).rejects.toThrow(/row-level security/);
      expect(
        await execAsOrg(
          A,
          Prisma.sql`UPDATE "KnowledgeDocument" SET content = 'changed' WHERE "sourceId" = ${ids.runbook}`,
        ),
      ).toBe(0);
      expect(
        await execAsOrg(
          A,
          Prisma.sql`DELETE FROM "KnowledgeDocument" WHERE "sourceId" = ${ids.runbook}`,
        ),
      ).toBe(0);
      const kept = await system.$queryRaw<{ content: string }[]>`
        SELECT content FROM "KnowledgeDocument" WHERE "sourceId" = ${ids.runbook}`;
      expect(kept).toEqual([{ content: 'knowledge rls test' }]);
    });

    it('documents cannot be created in, moved into, changed or deleted in another organization', async () => {
      const { A, B } = ctx.orgs();
      await expect(
        execAsOrg(
          A,
          Prisma.sql`INSERT INTO "KnowledgeDocument" ("organizationId", "sourceType", "sourceId", title,
                       content, "contentHash", "docVersion", "embeddingModel", embedding, tsv)
                     VALUES (${B}, 'INCIDENT', ${`kd-planted-${runId}`}, 't', 'c', 'h', 1, 'm',
                       array_fill(0.1::real, ARRAY[384])::vector, to_tsvector('c'))`,
        ),
      ).rejects.toThrow(/row-level security/);
      await expect(
        execAsOrg(
          A,
          Prisma.sql`UPDATE "KnowledgeDocument" SET "organizationId" = ${B} WHERE "sourceId" = ${ids.docA}`,
        ),
      ).rejects.toThrow(/row-level security/);
      expect(
        await execAsOrg(
          A,
          Prisma.sql`UPDATE "KnowledgeDocument" SET content = 'taken over' WHERE "sourceId" = ${ids.docB}`,
        ),
      ).toBe(0);
      expect(
        await execAsOrg(
          A,
          Prisma.sql`DELETE FROM "KnowledgeDocument" WHERE "sourceId" = ${ids.docB}`,
        ),
      ).toBe(0);
      const docB = await system.$queryRaw<{ content: string }[]>`
        SELECT content FROM "KnowledgeDocument" WHERE "sourceId" = ${ids.docB}`;
      expect(docB).toEqual([{ content: 'knowledge rls test' }]);
    });

    it('tenant data can never be stored as a shared row, even by trusted code', async () => {
      await expect(
        trusted((client) =>
          insertDocument(client, {
            org: null,
            sourceType: 'INCIDENT',
            sourceId: `kd-shared-incident-${runId}`,
          }),
        ),
      ).rejects.toThrow(/KnowledgeDocument_shared_only_runbooks_check/);
      await expect(
        trusted((client) =>
          insertDocument(client, {
            org: ctx.orgs().A,
            sourceType: 'RUNBOOK',
            sourceId: `kd-org-runbook-${runId}`,
          }),
        ),
      ).rejects.toThrow(/KnowledgeDocument_shared_only_runbooks_check/);
    });

    it('events are readable only for the current organization, and never writable', async () => {
      const { A, B } = ctx.orgs();
      const seen = async (orgId: string | null) =>
        (
          await asOrg<{ id: string }[]>(
            orgId,
            Prisma.sql`SELECT id FROM "Event" WHERE id IN (${ids.eventA}, ${ids.eventB}, ${ids.eventNone})`,
          )
        ).map((r) => r.id);
      expect(await seen(A)).toEqual([ids.eventA]);
      expect(await seen(B)).toEqual([ids.eventB]);
      expect(await seen(null)).toEqual([]); // events with no organization stay invisible
      // The grant itself, read from the catalog: SELECT only, never a write.
      const privileges = await asOrg<{ p: string; granted: boolean }[]>(
        A,
        Prisma.sql`SELECT p, has_table_privilege('infrasentinel_app', '"public"."Event"', p) AS granted
                   FROM unnest(ARRAY['SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE']) AS p`,
      );
      expect(privileges).toEqual([
        { p: 'SELECT', granted: true },
        { p: 'INSERT', granted: false },
        { p: 'UPDATE', granted: false },
        { p: 'DELETE', granted: false },
        { p: 'TRUNCATE', granted: false },
      ]);
    });
  });
}
