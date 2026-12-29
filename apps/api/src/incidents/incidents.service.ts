import { Injectable, NotFoundException } from '@nestjs/common';
import { TenantPrismaService } from '../prisma/tenant-prisma.service';
import { RagService } from '../rag/rag.service';

@Injectable()
export class IncidentsService {
  constructor(
    private tenantPrisma: TenantPrismaService,
    private ragService: RagService,
  ) {}

  async listIncidents(organizationId: string) {
    return this.tenantPrisma.forOrg(organizationId).incident.findMany({
      where: { organizationId },
      include: {
        alerts: {
          include: {
            rule: { select: { name: true, ruleType: true } },
            server: { select: { name: true } },
          },
        },
      },
      orderBy: { createdAt: 'desc' },
    });
  }

  async getDashboardSummary(organizationId: string) {
    const db = this.tenantPrisma.forOrg(organizationId);
    const [servers, openIncidents, recentAlerts, activeRules] =
      await Promise.all([
        db.server.findMany({
          where: { organizationId },
          select: { id: true, name: true, status: true, lastHeartbeat: true },
        }),
        db.incident.count({
          where: { organizationId, status: { in: ['OPEN', 'INVESTIGATING'] } },
        }),
        db.alert.findMany({
          where: { rule: { organizationId } },
          orderBy: { createdAt: 'desc' },
          take: 5,
          include: {
            rule: { select: { name: true, severity: true } },
            server: { select: { name: true } },
          },
        }),
        db.rule.count({ where: { organizationId, isActive: true } }),
      ]);

    const onlineCount = servers.filter((s) => s.status === 'ONLINE').length;

    return {
      servers: {
        total: servers.length,
        online: onlineCount,
        offline: servers.length - onlineCount,
      },
      openIncidents,
      activeRules,
      recentAlerts,
    };
  }

  async updateIncidentStatus(
    organizationId: string,
    incidentId: string,
    status: string,
  ) {
    const db = this.tenantPrisma.forOrg(organizationId);
    const incident = await db.incident.findFirst({
      where: { id: incidentId, organizationId },
    });
    if (!incident) throw new NotFoundException('Incident not found');

    const result = await db.incident.updateMany({
      where: { id: incidentId, organizationId },
      data: {
        status: status as 'OPEN' | 'INVESTIGATING' | 'RESOLVED',
        resolvedAt: status === 'RESOLVED' ? new Date() : null,
      },
    });

    // Cascade: resolving an incident must also resolve its underlying alerts —
    // otherwise the rule engine's "is there already an OPEN alert?" dedup check
    // still sees the old alert as open and silently refuses to raise a new one,
    // even though you've told the system the problem is handled.
    if (status === 'RESOLVED') {
      await db.alert.updateMany({
        where: { incidentId },
        data: { status: 'RESOLVED' },
      });
    } else if (status === 'OPEN' || status === 'INVESTIGATING') {
      await db.alert.updateMany({
        where: { incidentId, status: 'RESOLVED' },
        data: { status: 'OPEN' },
      });
    }
    // The assistant's stored document shows the status, so it is re-indexed. Not awaited: the
    // request never waits for the AI service, and indexIncident only logs a failure (D37).
    void this.ragService.indexIncident(incidentId, organizationId);
    return result;
  }
}
