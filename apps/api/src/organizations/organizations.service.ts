import {
  Injectable,
  ForbiddenException,
  NotFoundException,
  BadRequestException,
} from '@nestjs/common';
import { PrismaService } from '../prisma/prisma.service';
import { TenantPrismaService } from '../prisma/tenant-prisma.service';
import type { AuthenticatedUser } from '../auth/types/authenticated-user.type';
import { CreateInvitationDto } from './dto/create-invitation.dto';
import { UpdateOrganizationDto } from './dto/update-organization.dto';
import { Role } from '@prisma/client';
import * as crypto from 'crypto';
import { webUrl } from '../mail/mail.service';

@Injectable()
export class OrganizationsService {
  constructor(
    private prisma: PrismaService,
    private tenantPrisma: TenantPrismaService,
  ) {}

  async getMyOrganization(organizationId: string) {
    const org = await this.tenantPrisma
      .forOrg(organizationId)
      .organization.findUnique({
        where: { id: organizationId },
      });
    if (!org) throw new NotFoundException('Organization not found');
    return org;
  }

  async listMembers(organizationId: string) {
    return this.tenantPrisma.forOrg(organizationId).user.findMany({
      where: { organizationId },
      select: { id: true, email: true, role: true, createdAt: true }, // never return passwordHash
    });
  }

  async updateOrganization(organizationId: string, dto: UpdateOrganizationDto) {
    return this.tenantPrisma.forOrg(organizationId).organization.update({
      where: { id: organizationId },
      data: { name: dto.name },
    });
  }

  // newRole is already checked against the Role enum by UpdateMemberRoleDto.
  async updateMemberRole(
    actor: AuthenticatedUser,
    targetUserId: string,
    newRole: Role,
  ) {
    const { organizationId } = actor;
    const db = this.tenantPrisma.forOrg(organizationId);
    const targetUser = await db.user.findFirst({
      where: { id: targetUserId, organizationId },
    });
    if (!targetUser)
      throw new NotFoundException('User not found in this organization');

    // Only an OWNER can grant OWNER, or change an existing OWNER's role —
    // otherwise an ADMIN could silently promote themselves (or anyone) to OWNER.
    if (newRole === 'OWNER' || targetUser.role === 'OWNER') {
      await this.assertIsOwner(actor);
    }

    // An org must always retain at least one OWNER — block demoting the last one.
    if (targetUser.role === 'OWNER' && newRole !== 'OWNER') {
      const ownerCount = await db.user.count({
        where: { organizationId, role: 'OWNER' },
      });
      if (ownerCount <= 1) {
        throw new BadRequestException(
          "Cannot change the last remaining Owner's role — promote another member to Owner first",
        );
      }
    }

    return db.user.update({
      where: { id: targetUserId },
      data: { role: newRole },
      select: { id: true, email: true, role: true },
    });
  }

  // Checks the caller's CURRENT role in the database rather than the role in
  // their token, which may be up to 15 minutes old after a demotion.
  private async assertIsOwner(actor: AuthenticatedUser) {
    const current = await this.tenantPrisma
      .forOrg(actor.organizationId)
      .user.findFirst({
        where: { id: actor.userId, organizationId: actor.organizationId },
        select: { role: true },
      });
    if (current?.role !== 'OWNER') {
      throw new ForbiddenException(
        'Only an organization Owner can grant or change the Owner role',
      );
    }
  }

  async createInvitation(actor: AuthenticatedUser, dto: CreateInvitationDto) {
    const { organizationId } = actor;
    if (dto.role === 'OWNER') {
      await this.assertIsOwner(actor);
    }

    // Trusted lookup: email addresses are unique across all organizations, so this must also see
    // users of other organizations (row-level security would hide them from the tenant client).
    const existingUser = await this.prisma.user.findUnique({
      where: { email: dto.email },
    });
    if (existingUser) {
      throw new ForbiddenException('A user with this email already exists');
    }

    const token = crypto.randomBytes(32).toString('hex');
    const expiresAt = new Date(Date.now() + 7 * 24 * 60 * 60 * 1000); // 7 days

    const invitation = await this.tenantPrisma
      .forOrg(organizationId)
      .invitation.create({
        data: {
          email: dto.email,
          role: dto.role,
          token,
          organizationId,
          expiresAt,
        },
      });

    // Returned for the admin to share manually; the web address comes from WEB_URL
    const inviteLink = `${webUrl()}/accept-invite?token=${token}`;
    return { invitation, inviteLink };
  }

  async listInvitations(organizationId: string) {
    return this.tenantPrisma.forOrg(organizationId).invitation.findMany({
      where: { organizationId, status: 'PENDING' },
    });
  }
}
