import { Injectable, NotFoundException } from '@nestjs/common';
import { PrismaService } from '../prisma/prisma.service';
import { TenantPrismaService } from '../prisma/tenant-prisma.service';
import { CreateServerDto } from './dto/create-server.dto';
import { IngestMetricDto } from './dto/ingest-metric.dto';
import * as crypto from 'crypto';
import { IngestLogEventDto } from './dto/ingest-log-event.dto';
import { EventsService } from '../events/events.service';

@Injectable()
export class ServersService {
  constructor(
    private prisma: PrismaService,
    private tenantPrisma: TenantPrismaService,
    private eventsService: EventsService,
  ) {}

  async createServer(organizationId: string, dto: CreateServerDto) {
    const apiKey = `isk_${crypto.randomBytes(24).toString('hex')}`;

    return this.tenantPrisma.forOrg(organizationId).server.create({
      data: {
        name: dto.name,
        hostname: dto.hostname,
        apiKey,
        organizationId,
      },
    });
  }

  // The organization comes from the server found by its API key.
  async ingestMetric(
    serverId: string,
    organizationId: string,
    dto: IngestMetricDto,
  ) {
    const db = this.tenantPrisma.forOrg(organizationId);
    await db.server.update({
      where: { id: serverId },
      data: { status: 'ONLINE', lastHeartbeat: new Date() },
    });

    return db.metric.create({
      data: {
        serverId,
        cpuUsage: dto.cpuUsage,
        memUsage: dto.memUsage,
        diskUsage: dto.diskUsage,
        networkIn: dto.networkIn,
        networkOut: dto.networkOut,
        diskReadRate: dto.diskReadRate,
        diskWriteRate: dto.diskWriteRate,
        processCount: dto.processCount,
        loadAverage: dto.loadAverage,
      },
    });
  }

  async ingestLogEvent(
    serverId: string,
    organizationId: string,
    dto: IngestLogEventDto,
  ) {
    return this.eventsService.record({
      eventType: dto.eventType,
      source: 'ssh-log-agent',
      severity: dto.outcome === 'FAILURE' ? 'WARNING' : 'INFO',
      message: dto.command
        ? `${dto.eventType} by "${dto.username}": ${dto.command}`
        : `SSH ${dto.outcome} for user "${dto.username}" from ${dto.ipAddress}`,
      metadata: {
        username: dto.username,
        ipAddress: dto.ipAddress,
        serverId,
        ...(dto.command && { command: dto.command }),
      },
      organizationId,
    });
  }

  async listServers(organizationId: string) {
    return this.tenantPrisma.forOrg(organizationId).server.findMany({
      where: { organizationId },
      select: {
        id: true,
        name: true,
        hostname: true,
        status: true,
        lastHeartbeat: true,
        createdAt: true,
      },
    });
  }

  async getServerMetrics(organizationId: string, serverId: string, limit = 50) {
    const db = this.tenantPrisma.forOrg(organizationId);
    const server = await db.server.findFirst({
      where: { id: serverId, organizationId },
    });
    if (!server) throw new NotFoundException('Server not found');

    const metrics = await db.metric.findMany({
      where: { serverId },
      orderBy: { timestamp: 'desc' },
      take: limit,
    });

    return { server, metrics: metrics.reverse() };
  }

  // Trusted lookup across organizations: the key identifies the server (and so its organization).
  async findByApiKey(apiKey: string) {
    const server = await this.prisma.server.findUnique({
      where: { apiKey },
    });

    if (!server) {
      throw new NotFoundException('Invalid API key');
    }

    return server;
  }
  async updateServer(organizationId: string, serverId: string, name: string) {
    const db = this.tenantPrisma.forOrg(organizationId);
    const server = await db.server.findFirst({
      where: { id: serverId, organizationId },
    });
    if (!server) throw new NotFoundException('Server not found');

    return db.server.update({
      where: { id: serverId },
      data: { name },
    });
  }

  async deleteServer(organizationId: string, serverId: string) {
    const db = this.tenantPrisma.forOrg(organizationId);
    const server = await db.server.findFirst({
      where: { id: serverId, organizationId },
    });
    if (!server) throw new NotFoundException('Server not found');

    // Clean up everything that references this server before deleting it
    await db.metric.deleteMany({ where: { serverId } });
    await db.alert.deleteMany({ where: { serverId } });
    await db.server.delete({ where: { id: serverId } });

    return { deleted: true, serverId };
  }

  async regenerateApiKey(organizationId: string, serverId: string) {
    const db = this.tenantPrisma.forOrg(organizationId);
    const server = await db.server.findFirst({
      where: { id: serverId, organizationId },
    });
    if (!server) throw new NotFoundException('Server not found');

    const newApiKey = `isk_${crypto.randomBytes(24).toString('hex')}`;

    await db.server.update({
      where: { id: serverId },
      data: { apiKey: newApiKey },
    });

    return { apiKey: newApiKey }; // shown once, same pattern as creation
  }
}
