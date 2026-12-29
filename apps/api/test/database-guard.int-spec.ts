import { spawn, spawnSync } from 'child_process';
import * as path from 'path';
import { PrismaClient } from '@prisma/client';
import globalSetup from './setup/global-setup';
import {
  TEST_DATABASE_TOKEN,
  refuseNonLocalDatabases,
} from './setup/database-guard';
import { resetDatabase } from './helpers/factory';

// DEF-55: on 2026-12-13 this suite emptied the main database through
// SYSTEM_DATABASE_URL. These tests prove each layer of the guard.

const SECRET = 's3cret-not-real';
const CLOUD_URL = `postgresql://owner:${SECRET}@ep-fake-main-pooler.c-4.us-east-1.aws.neon.tech/neondb?sslmode=require`;
const CLOUD_HOST = 'ep-fake-main-pooler.c-4.us-east-1.aws.neon.tech';

const TABLES = [
  'IncidentEmbedding',
  'Alert',
  'Incident',
  'Metric',
  'Event',
  'Rule',
  'Server',
  'Invitation',
  'User',
  'Organization',
];

describe('database guard (DEF-55)', () => {
  const saved = { ...process.env };
  afterEach(() => {
    process.env = { ...saved };
  });

  it.each([
    'SYSTEM_DATABASE_URL',
    'DATABASE_URL',
    'RAG_DATABASE_URL',
    'DIRECT_URL',
    'TEST_DATABASE_URL',
    'ANY_NAME_HOLDING_A_POSTGRES_URL',
  ])(
    'refuses %s pointing at a cloud host, naming the host but not the password',
    (name) => {
      let message = '';
      try {
        refuseNonLocalDatabases({ [name]: CLOUD_URL }, 'the environment');
      } catch (error) {
        message = (error as Error).message;
      }
      expect(message).toContain(`${name} -> ${CLOUD_HOST}`);
      expect(message).not.toContain(SECRET);
    },
  );

  it('accepts local test databases', () => {
    expect(() =>
      refuseNonLocalDatabases(
        {
          DATABASE_URL:
            'postgresql://postgres:postgres@127.0.0.1:5555/postgres',
          SYSTEM_DATABASE_URL:
            'postgresql://postgres:postgres@localhost:5432/t',
          SMTP_HOST: 'smtp.example.com',
        },
        'the environment',
      ),
    ).not.toThrow();
  });

  it('global setup refuses a cloud SYSTEM_DATABASE_URL before starting or connecting to anything', async () => {
    const databaseUrl = process.env.DATABASE_URL;
    const pglite = (globalThis as Record<string, unknown>).__PGLITE__;
    process.env.SYSTEM_DATABASE_URL = CLOUD_URL;

    await expect(globalSetup()).rejects.toThrow(
      `SYSTEM_DATABASE_URL -> ${CLOUD_HOST}`,
    );
    expect(process.env.DATABASE_URL).toBe(databaseUrl); // nothing was repointed
    expect((globalThis as Record<string, unknown>).__PGLITE__).toBe(pglite); // nothing started
  });

  it('the check before every test command refuses a cloud SYSTEM_DATABASE_URL', () => {
    const result = spawnSync(
      process.execPath,
      [
        require.resolve('ts-node/dist/bin.js'),
        '--transpile-only',
        path.join(__dirname, 'setup', 'check-test-database.ts'),
      ],
      {
        cwd: path.join(__dirname, '..'),
        env: { ...process.env, SYSTEM_DATABASE_URL: CLOUD_URL },
        encoding: 'utf8',
      },
    );
    expect(result.status).toBe(1);
    expect(result.stdout).toContain(
      `SYSTEM_DATABASE_URL -> ${CLOUD_HOST}   NOT LOCAL`,
    );
    expect(result.stderr).toContain('Refusing to run tests');
    expect(result.stdout + result.stderr).not.toContain(SECRET);
  }, 60_000);

  it('creating a Prisma client adds nothing from apps/api/.env, not even a deleted SYSTEM_DATABASE_URL', async () => {
    delete process.env.SYSTEM_DATABASE_URL;
    const before = { ...process.env };

    const client = new PrismaClient({
      datasourceUrl: process.env.DATABASE_URL,
    });
    await client.$disconnect();

    expect(process.env.SYSTEM_DATABASE_URL).toBeUndefined();
    expect({ ...process.env }).toEqual(before);
  });

  describe('resetDatabase', () => {
    it('empties the test database prepared for this run', async () => {
      const client = new PrismaClient({
        datasourceUrl: process.env.SYSTEM_DATABASE_URL,
      });
      try {
        await client.organization.create({ data: { name: 'to be emptied' } });
        await resetDatabase(client);
        expect(await client.organization.count()).toBe(0);
      } finally {
        await client.$disconnect();
      }
    });

    it('refuses the test database when this run’s marker does not match', async () => {
      const client = new PrismaClient({
        datasourceUrl: process.env.SYSTEM_DATABASE_URL,
      });
      try {
        await client.organization.create({ data: { name: 'must survive' } });
        process.env[TEST_DATABASE_TOKEN] = 'another-run';
        await expect(resetDatabase(client)).rejects.toThrow(
          'Refusing to empty the database',
        );
        expect(await client.organization.count()).toBe(1);
      } finally {
        process.env = { ...saved };
        await resetDatabase(client);
        await client.$disconnect();
      }
    });

    it('refuses any other database and leaves its rows alone', async () => {
      // A second, unrelated throwaway database (PGlite in a child process),
      // holding every table resetDatabase would empty, with one row of "real data".
      const server = spawn(
        process.execPath,
        [path.join(__dirname, 'support', 'pglite-server.mjs')],
        { env: { ...process.env, PORT: '0' } },
      );
      const port = await new Promise<string>((resolve, reject) => {
        server.stdout.on('data', (chunk: Buffer) => {
          const match = /READY (\d+)/.exec(chunk.toString());
          if (match) resolve(match[1]);
        });
        server.on('exit', () => reject(new Error('PGlite server stopped')));
      });
      const url = `postgresql://postgres:postgres@127.0.0.1:${port}/postgres?sslmode=disable&connection_limit=1`;
      const other = new PrismaClient({ datasourceUrl: url });
      // The throwaway server closes a connection after a failed query (here:
      // the missing marker), so the rows are counted over a new connection.
      const checker = new PrismaClient({ datasourceUrl: url });
      try {
        for (const table of TABLES) {
          await other.$executeRawUnsafe(`CREATE TABLE "${table}" (id text)`);
        }
        await other.$executeRawUnsafe(
          `INSERT INTO "Organization" (id) VALUES ('real data')`,
        );

        await expect(resetDatabase(other)).rejects.toThrow(
          'Refusing to empty the database',
        );
        expect(
          await checker.$queryRawUnsafe(
            'SELECT count(*)::int AS n FROM "Organization"',
          ),
        ).toEqual([{ n: 1 }]);
      } finally {
        await other.$disconnect();
        await checker.$disconnect();
        server.kill();
      }
    }, 60_000);
  });
});
