import { Logger, ServiceUnavailableException } from '@nestjs/common';
import {
  ASSISTANT_UNAVAILABLE,
  INDEX_TIMEOUT_MS,
  QUERY_TIMEOUT_MS,
  RagService,
  REINDEX_TIMEOUT_MS,
  REINDEX_UNAVAILABLE,
} from './rag.service';

describe('RagService', () => {
  const realFetch = global.fetch;
  let fetchMock: jest.Mock;
  let service: RagService;

  beforeEach(() => {
    process.env.AI_SERVICE_SHARED_SECRET = 'test-secret';
    fetchMock = jest.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: () => Promise.resolve({ answer: 'a', sources: [], indexed: 1 }),
    });
    global.fetch = fetchMock;
    service = new RagService();
  });

  afterEach(() => {
    global.fetch = realFetch;
    delete process.env.AI_SERVICE_SHARED_SECRET;
    jest.restoreAllMocks();
  });

  function sentHeaders(): Record<string, string> {
    const init = (fetchMock.mock.calls[0] as [string, RequestInit])[1];
    return init.headers as Record<string, string>;
  }

  function sentBody(): Record<string, unknown> {
    const init = (fetchMock.mock.calls[0] as [string, RequestInit])[1];
    return JSON.parse(init.body as string) as Record<string, unknown>;
  }

  it('forwards exactly the organization it was given with the question', async () => {
    await service.query('org-A', 'why is cpu high?');

    expect(sentBody()).toEqual({
      organizationId: 'org-A',
      question: 'why is cpu high?',
    });
  });

  it('sends the timezone only when one was given', async () => {
    await service.query('org-A', 'what happened today?', undefined, 'UTC');

    expect(sentBody()).toEqual({
      organizationId: 'org-A',
      question: 'what happened today?',
      timezone: 'UTC',
    });
  });

  it("returns the new pipeline's citations and evidence unchanged", async () => {
    const reply = {
      answer: 'One incident is open [E2].',
      sources: [],
      pipeline: 'v2',
      evidence: [
        {
          id: 'E1',
          type: 'CALCULATED',
          sourceId: null,
          label: 'Incidents: 1',
          calculated: true,
        },
        {
          id: 'E2',
          type: 'INCIDENT',
          sourceId: 'inc-1',
          label: 'Incident X',
          calculated: false,
        },
      ],
      citations: [
        {
          id: 'E2',
          sourceType: 'INCIDENT',
          sourceId: 'inc-1',
          label: 'Incident X',
          link: '/incidents?incident=inc-1',
        },
      ],
      groundedness: 'cited',
      insufficientEvidence: false,
      model: {
        provider: 'groq',
        model: 'openai/gpt-oss-120b',
        external: true,
      },
    };
    fetchMock.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: () => Promise.resolve(reply),
    });

    await expect(
      service.query('org-1', 'Which incidents are open?'),
    ).resolves.toEqual(reply);
  });

  it('reindex is scoped to the given organization', async () => {
    await service.reindex('org-A');

    expect(sentBody()).toEqual({ organizationId: 'org-A' });
  });

  // Regression: without Content-Type the AI service (FastAPI) answers 422,
  // so the assistant, reindex and auto-indexing all failed.
  it.each([
    ['query', (s: RagService) => s.query('org-1', 'what happened?')],
    ['reindex', (s: RagService) => s.reindex('org-1')],
    ['indexIncident', (s: RagService) => s.indexIncident('inc-1', 'org-1')],
  ])(
    '%s sends a JSON content type and the shared secret',
    async (_name, call) => {
      await call(service);

      expect(fetchMock).toHaveBeenCalledTimes(1);
      expect(sentHeaders()).toEqual({
        'Content-Type': 'application/json',
        'x-internal-secret': 'test-secret',
      });
    },
  );

  it('every call to the AI service has a timeout: longer for reindex, short for indexing one incident', async () => {
    const timeout = jest.spyOn(AbortSignal, 'timeout');
    await service.query('org-1', 'what happened?');
    await service.reindex('org-1');
    await service.indexIncident('inc-1', 'org-1');

    expect(timeout.mock.calls).toEqual([
      [QUERY_TIMEOUT_MS],
      [REINDEX_TIMEOUT_MS],
      [INDEX_TIMEOUT_MS],
    ]);
    for (const call of fetchMock.mock.calls as [string, RequestInit][]) {
      expect(call[1].signal).toBeInstanceOf(AbortSignal);
    }
    expect([QUERY_TIMEOUT_MS, REINDEX_TIMEOUT_MS, INDEX_TIMEOUT_MS]).toEqual([
      30_000, 300_000, 10_000,
    ]);
  });

  it('a hanging AI service ends an index call at its timeout, which is only logged', async () => {
    // Like real fetch: the request only ends when its signal aborts. The timeout is shortened
    // here so the test is fast; the code under test still calls AbortSignal.timeout.
    jest.spyOn(AbortSignal, 'timeout').mockImplementation(() => {
      const controller = new AbortController();
      setTimeout(() => controller.abort(), 50).unref();
      return controller.signal;
    });
    fetchMock.mockImplementation(
      (_url: string, init?: RequestInit) =>
        new Promise<Response>((_resolve, reject) => {
          init?.signal?.addEventListener('abort', () =>
            reject(
              new DOMException('The operation timed out.', 'TimeoutError'),
            ),
          );
        }),
    );
    const logError = jest
      .spyOn(Logger.prototype, 'error')
      .mockImplementation(() => undefined);

    await expect(
      service.indexIncident('inc-1', 'org-1'),
    ).resolves.toBeUndefined();
    expect(logError).toHaveBeenCalledWith(
      expect.stringContaining('Failed to auto-index incident inc-1'),
    );
  });

  it('logs a failed auto-index response instead of ignoring it', async () => {
    fetchMock.mockResolvedValue({ ok: false, status: 422 });
    const logError = jest
      .spyOn(Logger.prototype, 'error')
      .mockImplementation(() => undefined);

    await expect(
      service.indexIncident('inc-1', 'org-1'),
    ).resolves.toBeUndefined();

    expect(logError).toHaveBeenCalledWith(
      expect.stringContaining('inc-1: status 422'),
    );
  });

  describe('when the AI service fails, the user gets one clear 503 message', () => {
    beforeEach(() => {
      jest.spyOn(Logger.prototype, 'error').mockImplementation(() => undefined);
    });

    it('query: the service answers with an error (e.g. the LLM is down)', async () => {
      fetchMock.mockResolvedValue({ ok: false, status: 500 });
      const call = service.query('org-1', 'what happened?');
      await expect(call).rejects.toBeInstanceOf(ServiceUnavailableException);
      await expect(call).rejects.toThrow(ASSISTANT_UNAVAILABLE);
    });

    it('query: the service cannot be reached at all', async () => {
      fetchMock.mockRejectedValue(new TypeError('fetch failed'));
      await expect(service.query('org-1', 'what happened?')).rejects.toThrow(
        ASSISTANT_UNAVAILABLE,
      );
    });

    it('query: the service does not answer within the timeout', async () => {
      fetchMock.mockRejectedValue(
        new DOMException(
          'The operation was aborted due to timeout',
          'TimeoutError',
        ),
      );
      await expect(service.query('org-1', 'what happened?')).rejects.toThrow(
        ASSISTANT_UNAVAILABLE,
      );
    });

    it('reindex: the service answers with an error', async () => {
      fetchMock.mockResolvedValue({ ok: false, status: 500 });
      await expect(service.reindex('org-1')).rejects.toThrow(
        REINDEX_UNAVAILABLE,
      );
    });
  });
});
