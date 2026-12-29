import { createTenant, resetDatabase, Tenant } from './helpers/factory';
import { createTestApp, request, TestApp } from './helpers/test-app';
import {
  HISTORY_ANSWER_CHARS,
  MAX_CONVERSATIONS,
} from '../src/rag/conversations.service';
import { TenantPrismaService } from '../src/prisma/tenant-prisma.service';

// The assistant's conversations (R5): saved per question, private to the user who asked, and sent
// to the AI service as context for a follow-up. The AI service is replaced by a fetch stub that
// records what the API forwarded.
describe('Assistant conversations', () => {
  let t: TestApp;
  let A: Tenant;
  let B: Tenant;
  let forwarded: Record<string, unknown>[];
  let fetchSpy: jest.SpyInstance;

  const ask = (token: string, body: Record<string, unknown>) =>
    request<{ answer: string; conversationId?: string; message?: string }>(
      t.app,
      'POST',
      '/rag/query',
      { token, body },
    );

  beforeAll(async () => {
    t = await createTestApp();
  });

  afterAll(async () => {
    await t.close();
  });

  beforeEach(async () => {
    await resetDatabase(t.prisma);
    A = await createTenant(t.prisma, 'Alpha');
    B = await createTenant(t.prisma, 'Bravo');
    forwarded = [];
    fetchSpy = jest.spyOn(global, 'fetch').mockImplementation((_url, init) => {
      forwarded.push(
        JSON.parse(init?.body as string) as Record<string, unknown>,
      );
      const reply = {
        answer: `answer ${forwarded.length} ${'x'.repeat(600)}`,
        sources: [],
        scope: {
          servers: ['Alpha-web-01'],
          serverIds: ['srv-a'],
          period: 'today',
        },
        citations: [{ id: 'E1', sourceType: 'INCIDENT', sourceId: 'inc-1' }],
      };
      return Promise.resolve(
        new Response(JSON.stringify(reply), {
          status: 200,
          headers: { 'content-type': 'application/json' },
        }),
      );
    });
  });

  afterEach(() => {
    fetchSpy.mockRestore();
  });

  it('a question starts a conversation, and a follow-up gets its history and scope', async () => {
    const first = await ask(A.tokens.VIEWER, {
      question: 'What happened on web-01 today?',
    });
    expect(first.status).toBe(201);
    const id = first.body.conversationId as string;
    expect(id).toMatch(/^[0-9a-f-]{36}$/);
    expect(forwarded[0]).toEqual({
      organizationId: A.org.id,
      question: 'What happened on web-01 today?',
    });

    const second = await ask(A.tokens.VIEWER, {
      question: 'Why?',
      conversationId: id,
    });
    expect(second.status).toBe(201);
    expect(second.body.conversationId).toBe(id);
    expect(forwarded[1]).toMatchObject({
      organizationId: A.org.id,
      question: 'Why?',
      previousScope: { serverIds: ['srv-a'], period: 'today' },
    });
    const history = forwarded[1].history as { role: string; content: string }[];
    expect(history.map((m) => m.role)).toEqual(['user', 'assistant']);
    expect(history[1].content.length).toBe(HISTORY_ANSWER_CHARS); // earlier answers are cut

    const list = await request<{ id: string; title: string }[]>(
      t.app,
      'GET',
      '/rag/conversations',
      { token: A.tokens.VIEWER },
    );
    expect(list.body).toEqual([
      expect.objectContaining({ id, title: 'What happened on web-01 today?' }),
    ]);
    const opened = await request<{
      messages: { role: string; citations: unknown }[];
    }>(t.app, 'GET', `/rag/conversations/${id}`, { token: A.tokens.VIEWER });
    expect(opened.body.messages.map((m) => m.role)).toEqual([
      'user',
      'assistant',
      'user',
      'assistant',
    ]);
    expect(opened.body.messages[1].citations).toEqual([
      { id: 'E1', sourceType: 'INCIDENT', sourceId: 'inc-1' },
    ]);
  });

  it('a question saves in one transaction, and a follow-up also reads its context in one', async () => {
    // Row-level security is off on the local test database, so the transactions themselves are
    // checked in tenant-prisma.service.spec.ts, conversation-rls.int-spec.ts and on rls-test.
    const tenant = t.app.get(TenantPrismaService);
    const transactions = jest.spyOn(tenant, 'transactionForOrg');
    const perQuery = jest.spyOn(tenant, 'forOrg');
    try {
      const first = await ask(A.tokens.VIEWER, { question: 'What happened?' });
      expect(first.status).toBe(201);
      expect(transactions).toHaveBeenCalledTimes(1); // save and clean-up
      const followUp = await ask(A.tokens.VIEWER, {
        question: 'Why?',
        conversationId: first.body.conversationId,
      });
      expect(followUp.status).toBe(201);
      expect(transactions).toHaveBeenCalledTimes(3); // + context, + save
      expect(transactions.mock.calls.every(([org]) => org === A.org.id)).toBe(
        true,
      );
      expect(perQuery).not.toHaveBeenCalled();
    } finally {
      transactions.mockRestore();
      perQuery.mockRestore();
    }
  });

  it(`a new conversation beyond ${MAX_CONVERSATIONS} removes the user's oldest`, async () => {
    const userId = A.users.VIEWER.id;
    const start = Date.UTC(2026, 0, 1);
    await t.prisma.assistantConversation.createMany({
      data: Array.from({ length: MAX_CONVERSATIONS }, (_, i) => ({
        organizationId: A.org.id,
        userId,
        title: `old ${i}`,
        createdAt: new Date(start + i * 60_000),
        updatedAt: new Date(start + i * 60_000),
      })),
    });
    const asked = await ask(A.tokens.VIEWER, { question: 'One more?' });
    expect(asked.status).toBe(201);
    const left = await t.prisma.assistantConversation.findMany({
      where: { organizationId: A.org.id, userId },
      select: { title: true },
    });
    expect(left).toHaveLength(MAX_CONVERSATIONS);
    const titles = left.map((c) => c.title);
    expect(titles).not.toContain('old 0'); // the oldest
    expect(titles).toContain('old 1');
    expect(titles).toContain('One more?');
  });

  it("another user of the same organization can't see, continue or delete it", async () => {
    const id = (
      await ask(A.tokens.VIEWER, { question: 'What happened today?' })
    ).body.conversationId as string;
    const other = A.tokens.OWNER; // the most privileged role of the same organization

    const opened = await request(t.app, 'GET', `/rag/conversations/${id}`, {
      token: other,
    });
    expect(opened.status).toBe(404);
    const continued = await ask(other, {
      question: 'And then?',
      conversationId: id,
    });
    expect(continued.status).toBe(404);
    expect(forwarded).toHaveLength(1); // refused before the AI service was asked
    const deleted = await request(t.app, 'DELETE', `/rag/conversations/${id}`, {
      token: other,
    });
    expect(deleted.status).toBe(404);
    const list = await request<unknown[]>(t.app, 'GET', '/rag/conversations', {
      token: other,
    });
    expect(list.body).toEqual([]);
  });

  it("another organization can't see, continue or delete it", async () => {
    const id = (
      await ask(A.tokens.VIEWER, { question: 'What happened today?' })
    ).body.conversationId as string;
    expect(
      (
        await request(t.app, 'GET', `/rag/conversations/${id}`, {
          token: B.tokens.OWNER,
        })
      ).status,
    ).toBe(404);
    expect(
      (await ask(B.tokens.OWNER, { question: 'And then?', conversationId: id }))
        .status,
    ).toBe(404);
    expect(
      (
        await request(t.app, 'DELETE', `/rag/conversations/${id}`, {
          token: B.tokens.OWNER,
        })
      ).status,
    ).toBe(404);
    expect(await t.prisma.assistantMessage.count()).toBe(2);
  });

  it('the owner can delete it, and an id that is not a UUID is refused', async () => {
    const id = (
      await ask(A.tokens.VIEWER, { question: 'What happened today?' })
    ).body.conversationId as string;
    const deleted = await request(t.app, 'DELETE', `/rag/conversations/${id}`, {
      token: A.tokens.VIEWER,
    });
    expect(deleted.status).toBe(200);
    expect(deleted.body).toEqual({ deleted: true });
    expect(await t.prisma.assistantMessage.count()).toBe(0);
    expect(
      (
        await request(t.app, 'GET', `/rag/conversations/${id}`, {
          token: A.tokens.VIEWER,
        })
      ).status,
    ).toBe(404);
    expect(
      (
        await request(t.app, 'GET', '/rag/conversations/not-a-uuid', {
          token: A.tokens.VIEWER,
        })
      ).status,
    ).toBe(400);
    expect(
      (await ask(A.tokens.VIEWER, { question: 'Why?', conversationId: 'x' }))
        .status,
    ).toBe(400);
  });

  it("the asker's timezone is forwarded; an unknown one is refused before the AI service is asked", async () => {
    const asked = await ask(A.tokens.VIEWER, {
      question: 'What happened today?',
      timezone: 'Europe/London',
    });
    expect(asked.status).toBe(201);
    expect(forwarded[0]).toEqual({
      organizationId: A.org.id,
      question: 'What happened today?',
      timezone: 'Europe/London',
    });

    const refused = await ask(A.tokens.VIEWER, {
      question: 'What happened today?',
      timezone: 'Mars/Olympus',
    });
    expect(refused.status).toBe(400);
    expect(forwarded).toHaveLength(1);
  });

  it('conversations need a signed-in user', async () => {
    expect((await request(t.app, 'GET', '/rag/conversations')).status).toBe(
      401,
    );
  });
});
