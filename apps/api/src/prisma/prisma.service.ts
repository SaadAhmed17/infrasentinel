import { Injectable, OnModuleInit, OnModuleDestroy } from '@nestjs/common';
import { PrismaClient } from '@prisma/client';

/**
 * The trusted (system) database connection, for work that must see every organization: the rule
 * engine's scheduled jobs, the agent API-key lookup, sign-in, signup, invitations, email links and
 * event recording. It uses SYSTEM_DATABASE_URL (the table owner, which row-level security never
 * applies to). Without it, it falls back to DATABASE_URL, which is how the app ran before
 * row-level security. Signed-in requests use TenantPrismaService instead.
 */
@Injectable()
export class PrismaService
  extends PrismaClient
  implements OnModuleInit, OnModuleDestroy
{
  constructor() {
    super({
      datasourceUrl:
        process.env.SYSTEM_DATABASE_URL || process.env.DATABASE_URL,
    });
  }

  async onModuleInit() {
    await this.$connect();
  }
  async onModuleDestroy() {
    await this.$disconnect();
  }
}
