import {
  Injectable,
  Logger,
  OnModuleDestroy,
  OnModuleInit,
} from '@nestjs/common';
import { Prisma, PrismaClient } from '@prisma/client';

/**
 * Time limits of transactionForOrg. Prisma's default of 5 s for a whole interactive transaction is
 * tight when each round trip to the database takes about 0.24 s (a laptop in Pakistan to us-east-1).
 */
export const ORG_TRANSACTION_OPTIONS = { maxWait: 5_000, timeout: 15_000 };

function databaseUser(url: string): string {
  try {
    return decodeURIComponent(new URL(url).username);
  } catch {
    return url;
  }
}

/**
 * True when signed-in requests use a different database role from the trusted connection, which is
 * the row-level security setup: DATABASE_URL = restricted role, SYSTEM_DATABASE_URL = owner. When
 * SYSTEM_DATABASE_URL is missing, or both URLs log in as the same user (the rollback: DATABASE_URL
 * back on the owner), row-level security is off and the per-query organization setting is skipped,
 * so the app runs exactly as fast as it did before row-level security.
 */
export function usesRestrictedRole(env: NodeJS.ProcessEnv): boolean {
  const tenantUrl = env.DATABASE_URL;
  const systemUrl = env.SYSTEM_DATABASE_URL;
  if (!tenantUrl || !systemUrl) return false;
  return databaseUser(tenantUrl) !== databaseUser(systemUrl);
}

/**
 * The database connection for signed-in requests, scoped to one organization (D33).
 *
 * It connects with DATABASE_URL, which points at the restricted role infrasentinel_app: that role
 * is subject to the row-level security policies, so the database itself only lets it see and
 * change the given organization's rows. Pointing DATABASE_URL back at the owner role switches
 * row-level security off (the owner is never subject to it), with no other change.
 *
 * Usage: this.tenantPrisma.forOrg(organizationId).server.findMany(...). The organization id must
 * come from the signed-in user's token or from a server found by its API key, never from the
 * request body.
 */
@Injectable()
export class TenantPrismaService
  extends PrismaClient
  implements OnModuleInit, OnModuleDestroy
{
  private readonly logger = new Logger(TenantPrismaService.name);

  /** Whether queries set the organization for row-level security (see usesRestrictedRole). */
  readonly rowLevelSecurity = usesRestrictedRole(process.env);

  constructor() {
    super({ datasourceUrl: process.env.DATABASE_URL });
  }

  async onModuleInit() {
    await this.$connect();
    this.logger.log(
      this.rowLevelSecurity
        ? 'Row-level security: ON (restricted role, organization set per query)'
        : 'Row-level security: OFF (owner connection)',
    );
  }
  async onModuleDestroy() {
    await this.$disconnect();
  }

  /**
   * A client for one organization. With row-level security on, every query runs in its own
   * transaction that first sets the organization with set_config(..., true). "true" makes the
   * setting local to that transaction: it is gone at COMMIT, before Neon's pooler (PgBouncer,
   * transaction mode) gives the connection to anyone else, so one tenant's setting can never leak
   * into another tenant's query. A session-level SET would stay on the pooled connection and could.
   * Cost: three extra round trips per query (BEGIN, set_config, COMMIT). With row-level security
   * off, queries run directly, as before.
   */
  /**
   * Several queries for one organization in ONE transaction that sets the organization once. With
   * row-level security on that is BEGIN, set_config, the queries, COMMIT, instead of those three
   * extra round trips for every query (forOrg). The setting is local to the transaction, as in
   * forOrg, so it is gone at COMMIT or ROLLBACK. With row-level security off (the owner rollback),
   * the queries run directly, as before. `work` must use only the client it is given.
   */
  async transactionForOrg<T>(
    organizationId: string,
    work: (db: Prisma.TransactionClient) => Promise<T>,
  ): Promise<T> {
    if (!organizationId) {
      throw new Error('Tenant database access needs an organization id');
    }
    if (!this.rowLevelSecurity) return work(this);
    return this.$transaction(async (tx) => {
      await tx.$executeRaw`SELECT set_config('app.current_org_id', ${organizationId}, true)`;
      return work(tx);
    }, ORG_TRANSACTION_OPTIONS);
  }

  forOrg(organizationId: string) {
    if (!organizationId) {
      // Never run a tenant query without an organization (the policies would return no rows).
      throw new Error('Tenant database access needs an organization id');
    }
    // eslint-disable-next-line @typescript-eslint/no-this-alias -- the extension below needs the base client
    const base = this;
    return this.$extends({
      query: {
        $allModels: {
          async $allOperations({ args, query }) {
            if (!base.rowLevelSecurity) return query(args);
            const [, result] = await base.$transaction([
              base.$executeRaw`SELECT set_config('app.current_org_id', ${organizationId}, true)`,
              query(args),
            ]);
            return result;
          },
        },
      },
    });
  }
}
