import { Injectable, Logger } from '@nestjs/common';
import { Cron, CronExpression } from '@nestjs/schedule';
import { PrismaService } from '../prisma/prisma.service';
import { AnomalyService } from '../anomaly/anomaly.service';
import { RagService } from '../rag/rag.service';

// Auto-resolve (known issue K13): an alert whose condition has not been seen for this long
// is resolved, so one stale OPEN alert no longer blocks every new alert of its rule and server.
export const AUTO_RESOLVE_AFTER_MS = 10 * 60 * 1000;
// Only rules whose condition the engine re-checks every tick. Security alerts (login
// attacks, unusual access) stay open until a person resolves them.
export const AUTO_RESOLVE_RULE_TYPES = [
  'METRIC_THRESHOLD',
  'ANOMALY_DETECTION',
  'HEARTBEAT_MISSING',
] as const;

type AlertDetails = Record<string, unknown>;

function detailsOf(alert: { details?: unknown }): AlertDetails {
  const d = alert.details;
  return d && typeof d === 'object' && !Array.isArray(d)
    ? (d as AlertDetails)
    : {};
}

/** When the alert's condition was last seen true: details.lastSeenAt, else its creation time. */
export function lastSeenAt(alert: {
  details?: unknown;
  createdAt: Date;
}): number {
  const raw = detailsOf(alert).lastSeenAt;
  const seen = typeof raw === 'string' ? Date.parse(raw) : NaN;
  return Number.isNaN(seen) ? alert.createdAt.getTime() : seen;
}

@Injectable()
export class RuleEngineService {
  private readonly logger = new Logger(RuleEngineService.name);
  // When this API process started. Auto-resolve waits one full AUTO_RESOLVE_AFTER_MS after
  // it, see autoResolveClearedAlerts.
  private readonly startedAt = Date.now();

  constructor(
    private prisma: PrismaService,
    private anomalyService: AnomalyService,
    private readonly ragService: RagService,
  ) {}

  @Cron(CronExpression.EVERY_MINUTE)
  async correlateAlertsIntoIncidents() {
    const uncorrelatedAlerts = await this.prisma.alert.findMany({
      where: { status: 'OPEN', incidentId: null },
      include: { rule: true },
    });

    if (uncorrelatedAlerts.length === 0) return;

    this.logger.debug(
      `Correlation check: ${uncorrelatedAlerts.length} uncorrelated open alert(s)`,
    );

    // Group alerts by organization (since rule.organizationId tells us which org each belongs to)
    const byOrg = new Map<string, typeof uncorrelatedAlerts>();
    for (const alert of uncorrelatedAlerts) {
      const orgId = alert.rule.organizationId;
      if (!byOrg.has(orgId)) byOrg.set(orgId, []);
      byOrg.get(orgId)!.push(alert);
    }

    for (const [organizationId, alerts] of byOrg.entries()) {
      // Simple correlation: group alerts from the same server within a 5-minute window into one incident
      const bySerer = new Map<string, typeof alerts>();
      for (const alert of alerts) {
        const key = alert.serverId ?? 'no-server'; // event-frequency alerts have no serverId
        if (!bySerer.has(key)) bySerer.set(key, []);
        bySerer.get(key)!.push(alert);
      }

      for (const [, groupedAlerts] of bySerer.entries()) {
        const highestSeverity = this.pickHighestSeverity(
          groupedAlerts.map((a) => a.rule.severity),
        );
        const primaryRuleName = groupedAlerts[0].rule.name;
        const title =
          groupedAlerts.length === 1
            ? primaryRuleName
            : `${primaryRuleName} + ${groupedAlerts.length - 1} more alert(s)`;

        const incident = await this.prisma.incident.create({
          data: {
            title,
            severity: highestSeverity,
            organizationId,
          },
        });

        await this.prisma.alert.updateMany({
          where: { id: { in: groupedAlerts.map((a) => a.id) } },
          data: { incidentId: incident.id },
        });
        // Index only after the alerts are linked: the assistant's summary of the incident is
        // built from its alerts (server, rule, details), so indexing earlier stored it without them.
        void this.ragService.indexIncident(incident.id, organizationId);

        this.logger.warn(
          `Incident created: ${incident.id} grouping ${groupedAlerts.length} alert(s)`,
        );
      }
    }
  }

  private pickHighestSeverity(
    severities: string[],
  ): 'LOW' | 'MEDIUM' | 'HIGH' | 'CRITICAL' {
    const order = ['LOW', 'MEDIUM', 'HIGH', 'CRITICAL'];

    let highest = 'LOW';

    for (const s of severities) {
      if (order.indexOf(s) > order.indexOf(highest)) {
        highest = s;
      }
    }

    return highest as 'LOW' | 'MEDIUM' | 'HIGH' | 'CRITICAL';
  }

  @Cron(CronExpression.EVERY_30_SECONDS)
  async evaluateRules() {
    this.logger.debug('Rule engine tick — checking active rules');

    const activeMetricRules = await this.prisma.rule.findMany({
      where: {
        ruleType: 'METRIC_THRESHOLD',
        isActive: true,
      },
    });

    this.logger.debug(
      `Found ${activeMetricRules.length} active metric rule(s)`,
    );

    for (const rule of activeMetricRules) {
      await this.evaluateMetricRule(rule);
    }

    const activeEventRules = await this.prisma.rule.findMany({
      where: {
        ruleType: 'EVENT_FREQUENCY',
        isActive: true,
      },
    });

    this.logger.debug(
      `Found ${activeEventRules.length} active event-frequency rule(s)`,
    );

    for (const rule of activeEventRules) {
      await this.evaluateEventRule(rule);
    }

    const activeHeartbeatRules = await this.prisma.rule.findMany({
      where: {
        ruleType: 'HEARTBEAT_MISSING',
        isActive: true,
      },
    });

    this.logger.debug(
      `Found ${activeHeartbeatRules.length} active heartbeat rule(s)`,
    );

    for (const rule of activeHeartbeatRules) {
      await this.evaluateHeartbeatRule(rule);
    }
    const activeCredStuffingRules = await this.prisma.rule.findMany({
      where: {
        ruleType: 'CREDENTIAL_STUFFING',
        isActive: true,
      },
    });

    this.logger.debug(
      `Found ${activeCredStuffingRules.length} active credential-stuffing rule(s)`,
    );

    for (const rule of activeCredStuffingRules) {
      await this.evaluateCredentialStuffingRule(rule);
    }
    const activeAnomalyRules = await this.prisma.rule.findMany({
      where: {
        ruleType: 'ANOMALY_DETECTION',
        isActive: true,
      },
    });

    this.logger.debug(
      `Found ${activeAnomalyRules.length} active anomaly-detection rule(s)`,
    );

    for (const rule of activeAnomalyRules) {
      await this.evaluateAnomalyRule(rule);
    }

    const activeUnusualAccessRules = await this.prisma.rule.findMany({
      where: { ruleType: 'UNUSUAL_ACCESS', isActive: true },
    });
    for (const rule of activeUnusualAccessRules) {
      await this.evaluateUnusualAccessRule(rule);
    }
  }
  /** The condition of an OPEN alert is still true: remember when, for auto-resolve. */
  private async markStillFiring(alert: { id: string; details?: unknown }) {
    await this.prisma.alert.update({
      where: { id: alert.id },
      data: {
        details: {
          ...detailsOf(alert),
          lastSeenAt: new Date().toISOString(),
        },
      },
    });
  }

  /**
   * Resolve OPEN metric, anomaly and heartbeat alerts whose condition has not been seen
   * for AUTO_RESOLVE_AFTER_MS, then resolve each of their incidents that is still OPEN
   * and has no unresolved alert left. An INVESTIGATING incident is left to the person
   * working on it.
   *
   * Nothing is resolved in the first AUTO_RESOLVE_AFTER_MS after the API starts: while the
   * API was stopped no rule refreshed lastSeenAt, so after a long stop every alert would
   * look "clear for 10 minutes" even if its condition is still true (an offline server's
   * heartbeat alert was closed and opened again as a new incident).
   */
  @Cron(CronExpression.EVERY_MINUTE)
  async autoResolveClearedAlerts(now: Date = new Date()) {
    if (now.getTime() - this.startedAt < AUTO_RESOLVE_AFTER_MS) return;

    const openAlerts = await this.prisma.alert.findMany({
      where: {
        status: 'OPEN',
        rule: { ruleType: { in: [...AUTO_RESOLVE_RULE_TYPES] } },
      },
    });
    const cutoff = now.getTime() - AUTO_RESOLVE_AFTER_MS;
    const incidents = new Set<string>();

    for (const alert of openAlerts) {
      if (lastSeenAt(alert) > cutoff) continue;
      await this.prisma.alert.update({
        where: { id: alert.id },
        data: {
          status: 'RESOLVED',
          details: {
            ...detailsOf(alert),
            autoResolvedAt: now.toISOString(),
          },
        },
      });
      if (alert.incidentId) incidents.add(alert.incidentId);
      this.logger.log(
        `Alert ${alert.id} auto-resolved: condition clear for ${AUTO_RESOLVE_AFTER_MS / 60000} min`,
      );
    }

    for (const incidentId of incidents) {
      const unresolved = await this.prisma.alert.count({
        where: { incidentId, status: { not: 'RESOLVED' } },
      });
      if (unresolved > 0) continue;
      const result = await this.prisma.incident.updateMany({
        where: { id: incidentId, status: 'OPEN' },
        data: { status: 'RESOLVED', resolvedAt: now },
      });
      if (result.count > 0) {
        this.logger.log(
          `Incident ${incidentId} auto-resolved: all its alerts are resolved`,
        );
      }
    }
  }

  @Cron(CronExpression.EVERY_30_SECONDS)
  async markStaleServersOffline() {
    const staleCutoff = new Date(Date.now() - 120 * 1000); // no heartbeat in 120s = offline

    const staleServers = await this.prisma.server.findMany({
      where: {
        status: 'ONLINE',
        lastHeartbeat: { lt: staleCutoff },
      },
    });

    for (const server of staleServers) {
      await this.prisma.server.update({
        where: { id: server.id },
        data: { status: 'OFFLINE' },
      });
      this.logger.warn(
        `Server "${server.name}" marked OFFLINE — no heartbeat for 120+ seconds`,
      );
    }
  }

  private async evaluateMetricRule(rule: {
    id: string;
    organizationId: string;
    metricField: string | null;
    operator: string | null;
    threshold: number | null;
    durationSeconds: number;
    severity: string;
  }) {
    if (!rule.metricField || !rule.operator || rule.threshold === null) return;

    const servers = await this.prisma.server.findMany({
      where: { organizationId: rule.organizationId },
    });

    this.logger.debug(
      `Rule "${rule.id}": checking ${servers.length} server(s) in org ${rule.organizationId}`,
    );

    for (const server of servers) {
      const windowStart = new Date(Date.now() - rule.durationSeconds * 1000);

      const recentMetrics = await this.prisma.metric.findMany({
        where: { serverId: server.id, timestamp: { gte: windowStart } },
        orderBy: { timestamp: 'asc' },
      });

      this.logger.debug(
        `Server "${server.name}": found ${recentMetrics.length} metric(s) in last ${rule.durationSeconds}s`,
      );

      if (recentMetrics.length === 0) continue;

      const fieldMap: Record<string, keyof (typeof recentMetrics)[0]> = {
        CPU_USAGE: 'cpuUsage',
        MEM_USAGE: 'memUsage',
        DISK_USAGE: 'diskUsage',
        NETWORK_IN: 'networkIn',
        NETWORK_OUT: 'networkOut',
        DISK_READ_RATE: 'diskReadRate',
        DISK_WRITE_RATE: 'diskWriteRate',
        PROCESS_COUNT: 'processCount',
        LOAD_AVERAGE: 'loadAverage',
      };
      const field = fieldMap[rule.metricField];

      const values = recentMetrics.map((m) => m[field] as number);
      this.logger.debug(
        `Server "${server.name}": ${rule.metricField} values in window: [${values.join(', ')}]`,
      );

      const hasNulls = recentMetrics.some((m) => m[field] === null);
      if (hasNulls) {
        this.logger.debug(
          `Server "${server.name}": skipping — window contains null values for ${rule.metricField}`,
        );
        continue;
      }

      const allBreached = recentMetrics.every((m) => {
        const value = m[field] as number;
        return rule.operator === 'GREATER_THAN'
          ? value > rule.threshold!
          : value < rule.threshold!;
      });

      this.logger.debug(
        `Server "${server.name}": all readings breach threshold (${rule.threshold})? ${allBreached}`,
      );

      if (!allBreached) continue;

      const existingOpenAlert = await this.prisma.alert.findFirst({
        where: { ruleId: rule.id, serverId: server.id, status: 'OPEN' },
      });
      if (existingOpenAlert) {
        this.logger.debug(
          `Server "${server.name}": alert already OPEN, skipping duplicate`,
        );
        await this.markStillFiring(existingOpenAlert);
        continue;
      }

      const latestValue = recentMetrics[recentMetrics.length - 1][
        field
      ] as number;

      await this.prisma.alert.create({
        data: {
          ruleId: rule.id,
          serverId: server.id,
          details: {
            value: latestValue,
            metricField: rule.metricField,
            threshold: rule.threshold,
            lastSeenAt: new Date().toISOString(),
          },
          status: 'OPEN',
        },
      });

      this.logger.warn(
        `Alert created: ${rule.metricField} rule "${rule.id}" breached on server ${server.name}`,
      );
    }
  }

  private async evaluateHeartbeatRule(rule: {
    id: string;
    organizationId: string;
    durationSeconds: number;
    severity: string;
  }) {
    const servers = await this.prisma.server.findMany({
      where: { organizationId: rule.organizationId },
    });

    const cutoff = new Date(Date.now() - rule.durationSeconds * 1000);

    for (const server of servers) {
      if (!server.lastHeartbeat) continue;

      const isMissing = server.lastHeartbeat < cutoff;
      if (!isMissing) continue;

      const existingOpenAlert = await this.prisma.alert.findFirst({
        where: { ruleId: rule.id, serverId: server.id, status: 'OPEN' },
      });
      if (existingOpenAlert) {
        await this.markStillFiring(existingOpenAlert);
        continue;
      }

      const secondsSinceLastHeartbeat = Math.floor(
        (Date.now() - server.lastHeartbeat.getTime()) / 1000,
      );

      await this.prisma.alert.create({
        data: {
          ruleId: rule.id,
          serverId: server.id,
          details: {
            lastHeartbeat: server.lastHeartbeat.toISOString(),
            secondsSinceLastHeartbeat,
            lastSeenAt: new Date().toISOString(),
          },
          status: 'OPEN',
        },
      });

      this.logger.warn(
        `Alert created: server "${server.name}" heartbeat missing for ${secondsSinceLastHeartbeat}s (rule "${rule.id}")`,
      );
    }
  }

  private async evaluateCredentialStuffingRule(rule: {
    id: string;
    organizationId: string;
    windowSeconds: number | null;
    maxCount: number | null;
    severity: string;
  }) {
    if (!rule.windowSeconds || !rule.maxCount) return;

    const windowStart = new Date(Date.now() - rule.windowSeconds * 1000);

    // Get every login attempt (success or failure) in the window, for this org
    const recentAttempts = await this.prisma.event.findMany({
      where: {
        eventType: { in: ['AUTH_LOGIN_FAILURE', 'AUTH_LOGIN_SUCCESS'] },
        createdAt: { gte: windowStart },
        OR: [{ organizationId: rule.organizationId }, { organizationId: null }],
      },
      orderBy: { createdAt: 'asc' },
    });

    // Group by email — we're looking for "one account, attacked from many IPs, then a success"
    const byEmail = new Map<string, typeof recentAttempts>();
    for (const event of recentAttempts) {
      const metadata = event.metadata as Record<string, unknown>;
      const email = metadata.email as string | undefined;
      if (!email) continue;

      if (!byEmail.has(email)) byEmail.set(email, []);
      byEmail.get(email)!.push(event);
    }

    for (const [email, attempts] of byEmail.entries()) {
      const failures = attempts.filter(
        (a) => a.eventType === 'AUTH_LOGIN_FAILURE',
      );
      const lastAttempt = attempts[attempts.length - 1];
      const endedInSuccess = lastAttempt.eventType === 'AUTH_LOGIN_SUCCESS';

      if (!endedInSuccess) continue; // credential stuffing only matters if they eventually got in

      const distinctIps = new Set(
        failures.map(
          (f) => (f.metadata as Record<string, unknown>).ipAddress as string,
        ),
      );

      if (distinctIps.size < rule.maxCount) continue;

      const existingOpenAlert = await this.prisma.alert.findFirst({
        where: {
          ruleId: rule.id,
          status: 'OPEN',
          details: { path: ['email'], equals: email },
        },
      });
      if (existingOpenAlert) continue;

      await this.prisma.alert.create({
        data: {
          ruleId: rule.id,
          details: {
            email,
            distinctIpCount: distinctIps.size,
            ipAddresses: Array.from(distinctIps),
            totalFailures: failures.length,
          },
          status: 'OPEN',
        },
      });

      this.logger.warn(
        `Alert created: possible credential stuffing on "${email}" — ${distinctIps.size} distinct IPs before success (rule "${rule.id}")`,
      );
    }
  }
  private async evaluateAnomalyRule(rule: {
    id: string;
    organizationId: string;
    severity: string;
  }) {
    const servers = await this.prisma.server.findMany({
      where: { organizationId: rule.organizationId },
    });

    for (const server of servers) {
      if (server.status !== 'ONLINE') continue;
      const score = await this.anomalyService.getAnomalyScore(server.id);

      if (!score || !score.isAnomaly) continue;

      const existingOpenAlert = await this.prisma.alert.findFirst({
        where: { ruleId: rule.id, serverId: server.id, status: 'OPEN' },
      });
      if (existingOpenAlert) {
        this.logger.debug(
          `Server "${server.name}": anomaly alert already OPEN, skipping duplicate`,
        );
        await this.markStillFiring(existingOpenAlert);
        continue;
      }

      await this.prisma.alert.create({
        data: {
          ruleId: rule.id,
          serverId: server.id,
          details: {
            reconstructionError: score.reconstructionError,
            threshold: score.threshold,
            detectionMethod: 'LSTM-Autoencoder',
            lastSeenAt: new Date().toISOString(),
          },
          status: 'OPEN',
        },
      });

      this.logger.warn(
        `Alert created: LSTM anomaly detected on server "${server.name}" (error: ${score.reconstructionError}, threshold: ${score.threshold})`,
      );
    }
  }

  private async evaluateEventRule(rule: {
    id: string;
    organizationId: string;
    eventType: string | null;
    groupByField: string | null;
    maxCount: number | null;
    windowSeconds: number | null;
    severity: string;
  }) {
    if (
      !rule.eventType ||
      !rule.groupByField ||
      !rule.maxCount ||
      !rule.windowSeconds
    )
      return;

    const windowStart = new Date(Date.now() - rule.windowSeconds * 1000);

    const recentEvents = await this.prisma.event.findMany({
      where: {
        eventType: rule.eventType,
        createdAt: { gte: windowStart },
        OR: [{ organizationId: rule.organizationId }, { organizationId: null }],
      },
    });

    const groups = new Map<string, typeof recentEvents>();
    for (const event of recentEvents) {
      const metadata = event.metadata as Record<string, unknown>;
      const groupValue = metadata[rule.groupByField] as string | undefined;
      if (!groupValue) continue;

      if (!groups.has(groupValue)) groups.set(groupValue, []);
      groups.get(groupValue)!.push(event);
    }

    this.logger.debug(
      `Rule "${rule.id}": ${groups.size} distinct "${rule.groupByField}" group(s) found`,
    );

    for (const [groupValue, events] of groups.entries()) {
      if (events.length < rule.maxCount) continue;

      const existingOpenAlert = await this.prisma.alert.findFirst({
        where: {
          ruleId: rule.id,
          status: 'OPEN',
          details: { path: ['groupValue'], equals: groupValue },
        },
      });
      if (existingOpenAlert) {
        this.logger.debug(
          `Group "${groupValue}": alert already OPEN, skipping duplicate`,
        );
        continue;
      }

      await this.prisma.alert.create({
        data: {
          ruleId: rule.id,
          details: {
            groupValue,
            count: events.length,
            groupByField: rule.groupByField,
            eventType: rule.eventType,
          },
          status: 'OPEN',
        },
      });

      this.logger.warn(
        `Alert created: ${events.length} "${rule.eventType}" events from ${rule.groupByField}="${groupValue}" (rule "${rule.id}")`,
      );
    }
  }

  private async evaluateUnusualAccessRule(rule: {
    id: string;
    organizationId: string;
    approvedUsernames: string | null;
    businessHourStartUTC: number | null;
    businessHourEndUTC: number | null;
    severity: string;
  }) {
    const approvedList = (rule.approvedUsernames ?? '')
      .split(',')
      .map((u) => u.trim())
      .filter(Boolean);
    const windowStart = new Date(Date.now() - 5 * 60 * 1000); // check the last 5 minutes each tick

    const recentSudoEvents = await this.prisma.event.findMany({
      where: {
        eventType: 'SUDO_COMMAND',
        createdAt: { gte: windowStart },
        OR: [{ organizationId: rule.organizationId }, { organizationId: null }],
      },
    });

    for (const event of recentSudoEvents) {
      const metadata = event.metadata as Record<string, unknown>;
      const username = metadata.username as string | undefined;
      if (!username) continue;

      const isUnapprovedUser =
        approvedList.length > 0 && !approvedList.includes(username);

      let isOutsideHours = false;
      if (
        rule.businessHourStartUTC !== null &&
        rule.businessHourEndUTC !== null
      ) {
        const hour = event.createdAt.getUTCHours();
        isOutsideHours =
          hour < rule.businessHourStartUTC || hour >= rule.businessHourEndUTC;
      }

      if (!isUnapprovedUser && !isOutsideHours) continue;

      const existingOpenAlert = await this.prisma.alert.findFirst({
        where: {
          ruleId: rule.id,
          status: 'OPEN',
          details: { path: ['eventId'], equals: event.id },
        },
      });
      if (existingOpenAlert) continue;

      await this.prisma.alert.create({
        data: {
          ruleId: rule.id,
          details: {
            eventId: event.id,
            username,
            reason: isUnapprovedUser
              ? 'unapproved_user'
              : 'outside_business_hours',
            command: metadata.command ?? null,
          },
          status: 'OPEN',
        },
      });

      this.logger.warn(
        `Alert created: unusual sudo access by "${username}" (${isUnapprovedUser ? 'unapproved user' : 'outside business hours'}) (rule "${rule.id}")`,
      );
    }
  }
}
