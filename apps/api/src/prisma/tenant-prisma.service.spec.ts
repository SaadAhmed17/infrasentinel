import {
  ORG_TRANSACTION_OPTIONS,
  TenantPrismaService,
  usesRestrictedRole,
} from './tenant-prisma.service';

const OWNER =
  'postgresql://neondb_owner:pw1@db.example.test/neondb?sslmode=require';
const OWNER_DIRECT =
  'postgresql://neondb_owner:pw1@db-direct.example.test/neondb';
const APP =
  'postgresql://infrasentinel_app:pw2@db.example.test/neondb?sslmode=require';

describe('usesRestrictedRole', () => {
  it('is off without SYSTEM_DATABASE_URL (how the app ran before row-level security)', () => {
    expect(usesRestrictedRole({ DATABASE_URL: OWNER })).toBe(false);
    expect(
      usesRestrictedRole({ DATABASE_URL: OWNER, SYSTEM_DATABASE_URL: '' }),
    ).toBe(false);
  });

  it('is off when both URLs log in as the same user (the rollback)', () => {
    expect(
      usesRestrictedRole({ DATABASE_URL: OWNER, SYSTEM_DATABASE_URL: OWNER }),
    ).toBe(false);
    // Same owner user through a different host or options is still the owner.
    expect(
      usesRestrictedRole({
        DATABASE_URL: OWNER,
        SYSTEM_DATABASE_URL: OWNER_DIRECT,
      }),
    ).toBe(false);
  });

  it('is on when signed-in requests use a different role from the trusted connection', () => {
    expect(
      usesRestrictedRole({ DATABASE_URL: APP, SYSTEM_DATABASE_URL: OWNER }),
    ).toBe(true);
  });
});

describe('TenantPrismaService.forOrg', () => {
  const saved = { ...process.env };
  afterEach(() => {
    process.env = { ...saved };
  });

  function serviceWith(env: {
    DATABASE_URL: string;
    SYSTEM_DATABASE_URL?: string;
  }) {
    process.env.DATABASE_URL = env.DATABASE_URL;
    if (env.SYSTEM_DATABASE_URL === undefined)
      delete process.env.SYSTEM_DATABASE_URL;
    else process.env.SYSTEM_DATABASE_URL = env.SYSTEM_DATABASE_URL;
    return new TenantPrismaService(); // no query is sent: $transaction is replaced below
  }

  it('turns row-level security off when DATABASE_URL is rolled back to the owner', () => {
    expect(serviceWith({ DATABASE_URL: OWNER }).rowLevelSecurity).toBe(false);
    expect(
      serviceWith({ DATABASE_URL: OWNER, SYSTEM_DATABASE_URL: OWNER })
        .rowLevelSecurity,
    ).toBe(false);
    expect(
      serviceWith({ DATABASE_URL: APP, SYSTEM_DATABASE_URL: OWNER })
        .rowLevelSecurity,
    ).toBe(true);
  });

  it('with the restricted role, runs each query in a transaction that first sets the organization', async () => {
    const service = serviceWith({
      DATABASE_URL: APP,
      SYSTEM_DATABASE_URL: OWNER,
    });
    const transaction = jest
      .spyOn(service, '$transaction')
      .mockResolvedValue([1, 7] as never);

    await expect(service.forOrg('org-a').server.count()).resolves.toBe(7);
    expect(transaction).toHaveBeenCalledTimes(1);
    expect((transaction.mock.calls[0][0] as unknown as unknown[]).length).toBe(
      2,
    ); // set_config, then the query
  });

  it('rolled back to the owner, runs queries directly with no extra transaction', async () => {
    // Nothing listens on port 1, so the query itself fails fast: only the wrapping is checked.
    const unreachableOwner = 'postgresql://neondb_owner:pw1@127.0.0.1:1/neondb';
    const service = serviceWith({
      DATABASE_URL: unreachableOwner,
      SYSTEM_DATABASE_URL: unreachableOwner,
    });
    const transaction = jest.spyOn(service, '$transaction');

    await expect(service.forOrg('org-a').server.count()).rejects.toThrow();
    expect(transaction).not.toHaveBeenCalled();
    await service.$disconnect();
  });

  it('refuses to run without an organization', () => {
    const service = serviceWith({
      DATABASE_URL: APP,
      SYSTEM_DATABASE_URL: OWNER,
    });
    expect(() => service.forOrg('')).toThrow('needs an organization id');
  });
});

describe('TenantPrismaService.transactionForOrg', () => {
  const saved = { ...process.env };
  afterEach(() => {
    process.env = { ...saved };
  });

  function serviceWith(databaseUrl: string, systemUrl: string) {
    process.env.DATABASE_URL = databaseUrl;
    process.env.SYSTEM_DATABASE_URL = systemUrl;
    return new TenantPrismaService(); // no query is sent: $transaction is replaced below
  }

  it('with the restricted role, runs all the queries in one transaction that first sets the organization', async () => {
    const service = serviceWith(APP, OWNER);
    const sent: string[] = [];
    const tx = {
      $executeRaw: jest.fn((strings: TemplateStringsArray, org: string) => {
        sent.push(`${strings.join('?')} [${org}]`);
        return Promise.resolve(1);
      }),
      server: { count: jest.fn(() => sent.push('count') && 7) },
      rule: { count: jest.fn(() => sent.push('count') && 3) },
    };
    const transaction = jest
      .spyOn(service, '$transaction')
      .mockImplementation(((work: (client: unknown) => unknown) =>
        work(tx)) as never);

    const result = await service.transactionForOrg('org-a', async (db) => [
      await db.server.count(),
      await db.rule.count(),
    ]);

    expect(result).toEqual([7, 3]);
    expect(transaction).toHaveBeenCalledTimes(1);
    expect(transaction.mock.calls[0][1]).toEqual(ORG_TRANSACTION_OPTIONS);
    expect(sent).toEqual([
      "SELECT set_config('app.current_org_id', ?, true) [org-a]",
      'count',
      'count',
    ]);
  });

  it('rolled back to the owner, runs the queries directly with no transaction', async () => {
    const service = serviceWith(OWNER, OWNER);
    const transaction = jest.spyOn(service, '$transaction');
    let given: unknown;
    await service.transactionForOrg('org-a', (db) => {
      given = db;
      return Promise.resolve(0);
    });
    expect(given).toBe(service);
    expect(transaction).not.toHaveBeenCalled();
  });

  it('refuses to run without an organization', async () => {
    const service = serviceWith(APP, OWNER);
    const transaction = jest.spyOn(service, '$transaction');
    await expect(
      service.transactionForOrg('', () => Promise.resolve(0)),
    ).rejects.toThrow('needs an organization id');
    expect(transaction).not.toHaveBeenCalled();
  });
});
