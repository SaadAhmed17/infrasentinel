import { Logger } from '@nestjs/common';
import { AnomalyService } from './anomaly.service';

// The rule engine awaits this client on every tick, so its failure behaviour
// decides whether an AI-service problem degrades one detection or all of them.
describe('AnomalyService (AI service client)', () => {
  let service: AnomalyService;
  let fetchSpy: jest.SpyInstance;
  const savedSecret = process.env.AI_SERVICE_SHARED_SECRET;

  beforeEach(() => {
    process.env.AI_SERVICE_SHARED_SECRET = 'test-shared-secret';
    // Server ownership is checked by AnomalyController through the tenant connection.
    service = new AnomalyService();
    fetchSpy = jest.spyOn(global, 'fetch');
    for (const level of ['error', 'warn', 'debug'] as const) {
      jest.spyOn(Logger.prototype, level).mockImplementation(() => undefined);
    }
  });

  afterEach(() => {
    jest.restoreAllMocks();
    process.env.AI_SERVICE_SHARED_SECRET = savedSecret;
  });

  const reply = (status: number, body: unknown) =>
    fetchSpy.mockResolvedValue(
      new Response(JSON.stringify(body), {
        status,
        headers: { 'content-type': 'application/json' },
      }),
    );

  it('returns the score when the AI service answers normally', async () => {
    reply(200, {
      serverId: 's1',
      reconstructionError: 0.1,
      threshold: 0.2,
      isAnomaly: false,
      windowSize: 20,
    });

    await expect(service.getAnomalyScore('s1', 'org-1')).resolves.toMatchObject(
      {
        isAnomaly: false,
      },
    );
    expect(fetchSpy).toHaveBeenCalledWith(
      expect.stringMatching(/\/anomaly-score\/s1\?organizationId=org-1$/),
      expect.anything(),
    );
  });

  it('sends the organization as an encoded query value, so it cannot change the path or add parameters', async () => {
    reply(200, { error: 'No trained model exists for server' });

    await service.getAnomalyScore('s/1', 'org&x=1');

    const sent = new URL((fetchSpy.mock.calls as [string][])[0][0]);
    expect(sent.pathname).toBe('/anomaly-score/s%2F1');
    expect([...sent.searchParams]).toEqual([['organizationId', 'org&x=1']]);
  });

  it('sends the shared secret so the AI service accepts the call', async () => {
    reply(200, { error: 'No trained model exists for server s1' });

    await service.getAnomalyScore('s1', 'org-1');

    const init = (fetchSpy.mock.calls as [string, RequestInit][])[0][1];
    expect(new Headers(init.headers).get('x-internal-secret')).toBe(
      'test-shared-secret',
    );
  });

  it('sends no secret header at all when none is configured', async () => {
    delete process.env.AI_SERVICE_SHARED_SECRET;
    reply(200, { error: 'No trained model exists for server s1' });

    await service.getAnomalyScore('s1', 'org-1');

    const init = (fetchSpy.mock.calls as [string, RequestInit][])[0][1];
    expect(new Headers(init.headers).has('x-internal-secret')).toBe(false);
  });

  it('returns null (never throws) when no model exists for the server', async () => {
    reply(200, { error: 'No trained model exists for server s1' });

    await expect(service.getAnomalyScore('s1', 'org-1')).resolves.toBeNull();
  });

  it('returns null when the AI service responds with an HTTP error', async () => {
    reply(500, { detail: 'boom' });

    await expect(service.getAnomalyScore('s1', 'org-1')).resolves.toBeNull();
  });

  it('returns null when the AI service is unreachable', async () => {
    fetchSpy.mockRejectedValue(new TypeError('fetch failed'));

    await expect(service.getAnomalyScore('s1', 'org-1')).resolves.toBeNull();
  });

  it('gives up within 5 seconds when the AI service hangs (DEF-26: the rule engine must not stall)', async () => {
    // A hanging AI service: like real fetch, the request only ends if aborted.
    fetchSpy.mockImplementation(
      (_url: string, init?: RequestInit) =>
        new Promise<Response>((_resolve, reject) => {
          init?.signal?.addEventListener('abort', () =>
            reject(
              new DOMException('The operation timed out.', 'TimeoutError'),
            ),
          );
        }),
    );

    const outcome = await Promise.race([
      service.getAnomalyScore('s1', 'org-1').then(() => 'settled'),
      new Promise((resolve) =>
        setTimeout(() => resolve('still waiting'), 5500).unref(),
      ),
    ]);

    expect(outcome).toBe('settled');
  }, 10_000);
});
