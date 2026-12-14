import { Logger } from '@nestjs/common';
import { Test, TestingModule } from '@nestjs/testing';
import {
  AUTO_RESOLVE_AFTER_MS,
  AUTO_RESOLVE_RULE_TYPES,
  RuleEngineService,
  lastSeenAt,
} from './rule-engine.service';
import { PrismaService } from '../prisma/prisma.service';
import { AnomalyService } from '../anomaly/anomaly.service';
import { RagService } from '../rag/rag.service';
import { describe } from 'node:test';

describe('RuleEngineService', () => {
  let service: RuleEngineService;
  let prisma: {
    rule: { findMany: jest.Mock };
    server: { findMany: jest.Mock };
    alert: {
      findFirst: jest.Mock;
      findMany: jest.Mock;
      create: jest.Mock;
      update: jest.Mock;
      updateMany: jest.Mock;
      count: jest.Mock;
    };
    metric: { findMany: jest.Mock };
    event: { findMany: jest.Mock };
    incident: {
      create: jest.Mock;
      findFirst: jest.Mock;
      findUnique: jest.Mock;
      updateMany: jest.Mock;
    };
  };
  let rag: { indexIncident: jest.Mock };

  // CPU readings every 10 s covering the whole 60 s window, all breaching,
  // so the breach counts as sustained for the rule's duration.
  const sustainedBreach = () =>
    [55, 45, 35, 25, 15, 5].map((secondsAgo) => ({
      cpuUsage: 95,
      memUsage: 50,
      diskUsage: 50,
      timestamp: new Date(Date.now() - secondsAgo * 1000),
    }));

  const cpuRule = {
    id: 'rule-1',
    organizationId: 'org-1',
    metricField: 'CPU_USAGE',
    operator: 'GREATER_THAN',
    threshold: 80,
    durationSeconds: 60,
    severity: 'HIGH',
  };

  beforeEach(async () => {
    prisma = {
      rule: { findMany: jest.fn().mockResolvedValue([]) },
      server: { findMany: jest.fn().mockResolvedValue([]) },
      alert: {
        findFirst: jest.fn(),
        findMany: jest.fn().mockResolvedValue([]),
        create: jest.fn(),
        update: jest.fn(),
        updateMany: jest.fn().mockResolvedValue({ count: 1 }),
        count: jest.fn().mockResolvedValue(0),
      },
      metric: { findMany: jest.fn() },
      event: { findMany: jest.fn() },
      incident: {
        create: jest.fn(),
        findFirst: jest.fn().mockResolvedValue(null),
        findUnique: jest.fn().mockResolvedValue({ organizationId: 'org-1' }),
        updateMany: jest.fn().mockResolvedValue({ count: 1 }),
      },
    };
    rag = { indexIncident: jest.fn().mockResolvedValue(undefined) };

    const module: TestingModule = await Test.createTestingModule({
      providers: [
        RuleEngineService,
        { provide: PrismaService, useValue: prisma },
        { provide: AnomalyService, useValue: { getAnomalyScore: jest.fn() } },
        { provide: RagService, useValue: rag },
      ],
    }).compile();

    service = module.get<RuleEngineService>(RuleEngineService);
  });

  function breachingCpu() {
    prisma.rule.findMany.mockResolvedValueOnce([cpuRule]);
    prisma.server.findMany.mockResolvedValue([
      { id: 'server-1', name: 'Test Server', organizationId: 'org-1' },
    ]);
    prisma.metric.findMany.mockResolvedValue(sustainedBreach());
  }

  it('does nothing when no active rules exist', async () => {
    await service.evaluateRules();
    expect(prisma.alert.create).not.toHaveBeenCalled();
  });

  // Positive control for the de-duplication test below: without it, that test
  // would still pass if the engine never created any alert at all.
  it('creates an alert when every reading breaches and none is already OPEN', async () => {
    breachingCpu();
    prisma.alert.findFirst.mockResolvedValue(null);

    await service.evaluateRules();

    expect(prisma.alert.create).toHaveBeenCalledTimes(1);
    const [[createArgs]] = prisma.alert.create.mock.calls as [[unknown]];
    expect(createArgs).toMatchObject({
      data: { ruleId: 'rule-1', serverId: 'server-1', status: 'OPEN' },
    });
  });

  it('does not create a duplicate alert if one is already OPEN for the same rule and server', async () => {
    breachingCpu();
    prisma.alert.findFirst.mockResolvedValue({
      id: 'existing-alert',
      details: { value: 91 },
    }); // simulate an alert already OPEN

    await service.evaluateRules();

    expect(prisma.alert.create).not.toHaveBeenCalled();
    // ...but it records that the condition is still true, so the alert is not auto-resolved
    expect(prisma.alert.update).toHaveBeenCalledWith({
      where: { id: 'existing-alert' },
      data: {
        details: { value: 91, lastSeenAt: expect.any(String) as string },
      },
    });
  });

  it('records when the condition was seen on a new alert', async () => {
    breachingCpu();
    prisma.alert.findFirst.mockResolvedValue(null);

    await service.evaluateRules();

    const [[created]] = prisma.alert.create.mock.calls as [
      [{ data: { details: { lastSeenAt: string } } }],
    ];
    expect(Number.isNaN(Date.parse(created.data.details.lastSeenAt))).toBe(
      false,
    );
  });

  describe('correlation into incidents', () => {
    it('indexes a new incident for the assistant only after its alerts are linked to it', async () => {
      prisma.alert.findMany.mockResolvedValue([
        {
          id: 'alert-1',
          ruleId: 'rule-1',
          serverId: 'server-1',
          details: {},
          createdAt: new Date(),
          rule: {
            organizationId: 'org-1',
            name: 'High CPU alert',
            severity: 'HIGH',
          },
        },
      ]);
      prisma.incident.create.mockResolvedValue({ id: 'inc-1' });

      await service.correlateAlertsIntoIncidents();

      expect(prisma.alert.updateMany).toHaveBeenCalledWith({
        where: { id: { in: ['alert-1'] } },
        data: { incidentId: 'inc-1' },
      });
      expect(rag.indexIncident).toHaveBeenCalledWith('inc-1', 'org-1');
      // the summary is built from the linked alerts, so the link must come first
      expect(prisma.alert.updateMany.mock.invocationCallOrder[0]).toBeLessThan(
        rag.indexIncident.mock.invocationCallOrder[0],
      );
    });
  });

  describe('auto-resolve', () => {
    const minute = 60 * 1000;
    // Two hours after the tests start, so the API counts as long started (see the start-up tests).
    const now = new Date(Date.now() + 120 * minute);
    const ago = (ms: number) => new Date(now.getTime() - ms);

    function alert(id: string, seenMsAgo: number | null, incidentId?: string) {
      return {
        id,
        incidentId: incidentId ?? null,
        createdAt: ago(60 * minute),
        details:
          seenMsAgo === null
            ? { value: 95 }
            : { value: 95, lastSeenAt: ago(seenMsAgo).toISOString() },
      };
    }

    it('only looks at OPEN alerts of rules whose condition is re-checked', async () => {
      await service.autoResolveClearedAlerts(now);
      expect(prisma.alert.findMany).toHaveBeenCalledWith({
        where: {
          status: 'OPEN',
          rule: { ruleType: { in: [...AUTO_RESOLVE_RULE_TYPES] } },
        },
      });
      expect(AUTO_RESOLVE_RULE_TYPES).not.toContain('CREDENTIAL_STUFFING');
      expect(AUTO_RESOLVE_RULE_TYPES).not.toContain('EVENT_FREQUENCY');
      expect(AUTO_RESOLVE_RULE_TYPES).not.toContain('UNUSUAL_ACCESS');
    });

    it('resolves an alert whose condition has been clear for 10 minutes, not before', async () => {
      prisma.alert.findMany.mockResolvedValue([
        alert('clear-11-min', 11 * minute),
        alert('clear-exactly-10-min', AUTO_RESOLVE_AFTER_MS),
        alert('seen-5-min-ago', 5 * minute),
        alert('never-touched-created-1h-ago', null),
      ]);

      await service.autoResolveClearedAlerts(now);

      const resolved = prisma.alert.update.mock.calls.map(
        (c: [{ where: { id: string } }]) => c[0].where.id,
      );
      expect(resolved).toEqual([
        'clear-11-min',
        'clear-exactly-10-min',
        'never-touched-created-1h-ago',
      ]);
      expect(prisma.alert.update).toHaveBeenCalledWith({
        where: { id: 'clear-11-min' },
        data: {
          status: 'RESOLVED',
          details: {
            value: 95,
            lastSeenAt: ago(11 * minute).toISOString(),
            autoResolvedAt: now.toISOString(),
          },
        },
      });
    });

    it('resolves the incident only when it is OPEN and none of its alerts is left unresolved', async () => {
      prisma.alert.findMany.mockResolvedValue([
        alert('a1', 11 * minute, 'inc-done'),
        alert('a2', 11 * minute, 'inc-other-alert-open'),
      ]);
      prisma.alert.count.mockImplementation(
        ({ where }: { where: { incidentId: string } }) =>
          Promise.resolve(where.incidentId === 'inc-done' ? 0 : 1),
      );

      await service.autoResolveClearedAlerts(now);

      expect(prisma.incident.updateMany).toHaveBeenCalledTimes(1);
      expect(prisma.incident.updateMany).toHaveBeenCalledWith({
        where: { id: 'inc-done', status: 'OPEN' }, // INVESTIGATING is left to the person on it
        data: { status: 'RESOLVED', resolvedAt: now },
      });
    });

    it('re-indexes an auto-resolved incident for the assistant, in its own organization', async () => {
      prisma.alert.findMany.mockResolvedValue([
        alert('a1', 11 * minute, 'inc-done'),
      ]);

      await service.autoResolveClearedAlerts(now);
      await new Promise((resolve) => setImmediate(resolve)); // the re-index is not awaited

      expect(prisma.incident.findUnique).toHaveBeenCalledWith({
        where: { id: 'inc-done' },
        select: { organizationId: true },
      });
      expect(rag.indexIncident).toHaveBeenCalledWith('inc-done', 'org-1');
    });

    it('does not re-index an incident it did not change', async () => {
      prisma.alert.findMany.mockResolvedValue([
        alert('a1', 11 * minute, 'inc-investigating'),
      ]);
      prisma.incident.updateMany.mockResolvedValue({ count: 0 }); // INVESTIGATING: left alone

      await service.autoResolveClearedAlerts(now);
      await new Promise((resolve) => setImmediate(resolve));

      expect(rag.indexIncident).not.toHaveBeenCalled();
    });

    it('a hanging AI service never stalls auto-resolve (the re-index is fire-and-forget)', async () => {
      prisma.alert.findMany.mockResolvedValue([
        alert('a1', 11 * minute, 'inc-1'),
        alert('a2', 11 * minute, 'inc-2'),
      ]);
      rag.indexIncident.mockImplementation(() => new Promise(() => undefined)); // never answers

      const outcome = await Promise.race([
        service.autoResolveClearedAlerts(now).then(() => 'finished'),
        new Promise((resolve) =>
          setTimeout(() => resolve('stalled'), 1000).unref(),
        ),
      ]);

      expect(outcome).toBe('finished');
      expect(prisma.incident.updateMany).toHaveBeenCalledTimes(2);
    });

    it('a failed re-index lookup is only logged', async () => {
      prisma.alert.findMany.mockResolvedValue([
        alert('a1', 11 * minute, 'inc-done'),
      ]);
      prisma.incident.findUnique.mockRejectedValue(new Error('database gone'));
      const logError = jest
        .spyOn(Logger.prototype, 'error')
        .mockImplementation(() => undefined);

      await expect(
        service.autoResolveClearedAlerts(now),
      ).resolves.toBeUndefined();
      await new Promise((resolve) => setImmediate(resolve));

      expect(rag.indexIncident).not.toHaveBeenCalled();
      expect(logError).toHaveBeenCalledWith(
        expect.stringContaining(
          'Re-indexing incident inc-done after auto-resolve failed',
        ),
      );
      logError.mockRestore();
    });

    it('does nothing when every open alert was seen recently', async () => {
      prisma.alert.findMany.mockResolvedValue([alert('a', minute, 'inc')]);
      await service.autoResolveClearedAlerts(now);
      expect(prisma.alert.update).not.toHaveBeenCalled();
      expect(prisma.incident.updateMany).not.toHaveBeenCalled();
    });

    describe('right after the API starts', () => {
      // An alert last refreshed 11 minutes before "now": normally old enough to resolve.
      function staleAlertAt(at: Date) {
        return {
          id: 'still-true-but-not-refreshed',
          incidentId: 'inc',
          createdAt: new Date(at.getTime() - 60 * minute),
          details: {
            lastSeenAt: new Date(at.getTime() - 11 * minute).toISOString(),
          },
        };
      }

      it('resolves nothing in the first 10 minutes, because no rule has refreshed lastSeenAt yet', async () => {
        const soonAfterStart = new Date(Date.now() + 9 * minute);
        prisma.alert.findMany.mockResolvedValue([staleAlertAt(soonAfterStart)]);

        await service.autoResolveClearedAlerts(soonAfterStart);

        expect(prisma.alert.findMany).not.toHaveBeenCalled();
        expect(prisma.alert.update).not.toHaveBeenCalled();
        expect(prisma.incident.updateMany).not.toHaveBeenCalled();
      });

      it('resolves as usual once the API has been running for 10 minutes', async () => {
        const later = new Date(Date.now() + AUTO_RESOLVE_AFTER_MS + minute);
        prisma.alert.findMany.mockResolvedValue([staleAlertAt(later)]);

        await service.autoResolveClearedAlerts(later);

        expect(prisma.alert.update).toHaveBeenCalledTimes(1);
      });
    });

    it('falls back to the creation time when lastSeenAt is missing or invalid', () => {
      const createdAt = ago(3 * minute);
      expect(lastSeenAt({ details: {}, createdAt })).toBe(createdAt.getTime());
      expect(
        lastSeenAt({ details: { lastSeenAt: 'not a date' }, createdAt }),
      ).toBe(createdAt.getTime());
      expect(lastSeenAt({ details: null, createdAt })).toBe(
        createdAt.getTime(),
      );
    });
  });
});
