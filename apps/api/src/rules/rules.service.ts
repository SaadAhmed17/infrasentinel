import { Injectable, NotFoundException } from '@nestjs/common';
import { TenantPrismaService } from '../prisma/tenant-prisma.service';
import { CreateRuleDto } from './dto/create-rule.dto';
import { UpdateRuleDto } from './dto/update-rule.dto';

@Injectable()
export class RulesService {
  constructor(private tenantPrisma: TenantPrismaService) {}

  async createRule(organizationId: string, dto: CreateRuleDto) {
    return this.tenantPrisma.forOrg(organizationId).rule.create({
      data: { ...dto, organizationId },
    });
  }

  async listRules(organizationId: string) {
    return this.tenantPrisma
      .forOrg(organizationId)
      .rule.findMany({ where: { organizationId } });
  }

  async toggleRule(organizationId: string, ruleId: string, isActive: boolean) {
    return this.tenantPrisma.forOrg(organizationId).rule.updateMany({
      where: { id: ruleId, organizationId },
      data: { isActive },
    });
  }
  async deleteRule(organizationId: string, ruleId: string) {
    const db = this.tenantPrisma.forOrg(organizationId);
    const rule = await db.rule.findFirst({
      where: {
        id: ruleId,
        organizationId,
      },
    });

    if (!rule) {
      throw new NotFoundException('Rule not found');
    }

    await db.alert.deleteMany({
      where: {
        ruleId,
      },
    });

    await db.rule.delete({
      where: {
        id: ruleId,
      },
    });

    return {
      deleted: true,
      ruleId,
    };
  }
  async updateRule(organizationId: string, ruleId: string, dto: UpdateRuleDto) {
    const db = this.tenantPrisma.forOrg(organizationId);
    const rule = await db.rule.findFirst({
      where: { id: ruleId, organizationId },
    });
    if (!rule) throw new NotFoundException('Rule not found');

    return db.rule.update({
      where: { id: ruleId },
      data: dto,
    });
  }
}
