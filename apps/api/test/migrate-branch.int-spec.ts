import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import {
  MAIN_ENDPOINT,
  checkMigrationTarget,
  prismaEnvironment,
  protectedEndpoints,
} from '../scripts/migrate-branch';

// The migration launcher must never reach the main database or the frozen evaluation
// branch, and must only take a branch's direct host with the database neondb.

const SECRET = 's3cret-not-real';
const BRANCH_HOST = 'ep-child-branch-123.c-4.us-east-1.aws.neon.tech';
const branchUrl = (host = BRANCH_HOST, db = 'neondb') =>
  `postgresql://neondb_owner:${SECRET}@${host}/${db}?sslmode=require`;

describe('migration launcher', () => {
  let dir: string;
  let outsideFile: string;
  beforeEach(() => {
    dir = fs.mkdtempSync(path.join(os.tmpdir(), 'migrate-branch-test-'));
    outsideFile = path.join(dir, 'branch.env');
  });
  afterEach(() => fs.rmSync(dir, { recursive: true, force: true }));

  const check = (over: Partial<Parameters<typeof checkMigrationTarget>[0]>) =>
    checkMigrationTarget({
      envFile: outsideFile,
      url: branchUrl(),
      confirmHost: BRANCH_HOST,
      protectedEndpoints: new Set([MAIN_ENDPOINT]),
      ...over,
    });

  it('accepts a test branch over its direct host and prints no secret', () => {
    const target = check({});
    expect(target).toMatchObject({
      host: BRANCH_HOST,
      database: 'neondb',
      role: 'neondb_owner',
    });
    expect(JSON.stringify({ ...target, url: undefined })).not.toContain(SECRET);
  });

  it.each([
    `${MAIN_ENDPOINT}.c-4.us-east-1.aws.neon.tech`,
    `${MAIN_ENDPOINT}-pooler.c-4.us-east-1.aws.neon.tech`,
    `${MAIN_ENDPOINT.toUpperCase()}.c-4.us-east-1.aws.neon.tech`,
  ])('refuses the main database (%s)', (host) => {
    expect(() =>
      check({ url: branchUrl(host), confirmHost: host.toLowerCase() }),
    ).toThrow(/main database/);
  });

  it('refuses a database named in a protected settings file, such as the frozen evaluation branch', () => {
    const frozenEnv = path.join(dir, '.env.rag-eval');
    fs.writeFileSync(
      frozenEnv,
      `DATABASE_URL="postgresql://o:${SECRET}@ep-frozen-eval-pooler.neon.tech/neondb"\nPROTECTED_DB_HOST=ep-other-main.neon.tech\n`,
    );
    const endpoints = protectedEndpoints([
      [frozenEnv, ['DATABASE_URL', 'PROTECTED_DB_HOST']],
      [path.join(dir, 'missing.env'), ['DATABASE_URL']],
    ]);
    expect([...endpoints].sort()).toEqual(
      [MAIN_ENDPOINT, 'ep-frozen-eval', 'ep-other-main'].sort(),
    );
    const host = 'ep-frozen-eval.neon.tech';
    expect(() =>
      check({
        url: branchUrl(host),
        confirmHost: host,
        protectedEndpoints: endpoints,
      }),
    ).toThrow(/protected database/);
  });

  it('refuses a pooler host', () => {
    const host = 'ep-child-branch-123-pooler.c-4.us-east-1.aws.neon.tech';
    expect(() => check({ url: branchUrl(host), confirmHost: host })).toThrow(
      /pooler host/,
    );
  });

  it.each(['prisma_migrate_shadow_db_1234', ''])(
    'refuses a database other than neondb (%p)',
    (db) => {
      expect(() => check({ url: branchUrl(BRANCH_HOST, db) })).toThrow(
        /not "neondb"/,
      );
    },
  );

  it.each([undefined, '', 'ep-child-branch-999.c-4.us-east-1.aws.neon.tech'])(
    'refuses when --confirm-host does not repeat the host (%p)',
    (confirmHost) => {
      expect(() => check({ confirmHost })).toThrow(/--confirm-host/);
    },
  );

  it('refuses a settings file inside the repository', () => {
    const repoDir = path.join(dir, 'repo');
    expect(() =>
      check({ envFile: path.join(repoDir, 'apps', 'api', '.env'), repoDir }),
    ).toThrow(/inside the repository/);
    expect(check({ envFile: outsideFile, repoDir }).host).toBe(BRANCH_HOST);
  });

  it('refuses a missing or broken DATABASE_URL', () => {
    expect(() => check({ url: undefined })).toThrow(/no DATABASE_URL/);
    expect(() => check({ url: 'not a url' })).toThrow(/not a valid URL/);
  });

  it('gives Prisma no database variable except the branch it migrates', () => {
    const env = prismaEnvironment(
      {
        PATH: 'p',
        DATABASE_URL: 'main',
        SYSTEM_DATABASE_URL: 'main',
        RAG_DATABASE_URL: 'main',
        DIRECT_URL: 'main',
        PROTECTED_DB_HOST: 'main',
      },
      branchUrl(),
    );
    expect(env).toEqual({ PATH: 'p', DATABASE_URL: branchUrl() });
  });
});
