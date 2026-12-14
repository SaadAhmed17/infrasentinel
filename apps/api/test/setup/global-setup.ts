import { execFile } from 'child_process';
import { randomUUID } from 'crypto';
import * as fs from 'fs';
import * as os from 'os';
import { promisify } from 'util';
import * as path from 'path';
import { PGlite } from '@electric-sql/pglite';
import { vector } from '@electric-sql/pglite-pgvector';
import { PGLiteSocketServer } from '@electric-sql/pglite-socket';
import {
  API_DATABASE_VARIABLES,
  TEST_DATABASE_TOKEN,
  hideApiEnvFile,
  hostOf,
  markerSql,
  refuseNonLocalDatabases,
} from './database-guard';

// Runs once before the whole integration run.
//
// - In CI, TEST_DATABASE_URL points at a disposable Postgres+pgvector service
//   container, so tests run against the same engine as production.
// - Locally (no Docker needed), we start PGlite — real PostgreSQL compiled to
//   WebAssembly — in this process and expose it over the normal Postgres wire
//   protocol, so Prisma connects to it exactly like any other database.
//
// Either way the schema comes from `prisma migrate deploy`, i.e. the project's
// real migration history, never a hand-written test schema.
//
// Integration tests TRUNCATE every table, so before anything starts or connects
// (DEF-55, see database-guard.ts): apps/api/.env is hidden, any database variable
// that is not local stops the run, and then every database variable the API
// reads is pointed at the test database.
export default async function globalSetup() {
  hideApiEnvFile();
  refuseNonLocalDatabases(process.env, 'the environment');

  let databaseUrl = process.env.TEST_DATABASE_URL;

  if (!databaseUrl) {
    const db = await PGlite.create({ extensions: { vector } });
    const server = new PGLiteSocketServer({
      db,
      port: 0,
      host: '127.0.0.1',
      maxConnections: 20,
    });
    await server.start();
    const port = Number(server.getServerConn().split(':').pop());
    databaseUrl = `postgresql://postgres:postgres@127.0.0.1:${port}/postgres?sslmode=disable&connection_limit=1`;

    (globalThis as Record<string, unknown>).__PGLITE__ = { db, server };
  }

  // Worker processes are spawned after globalSetup and inherit these.
  for (const name of API_DATABASE_VARIABLES) process.env[name] = databaseUrl;
  refuseNonLocalDatabases(process.env, 'the test settings');
  console.log(
    `\nIntegration tests use a local test database: ${API_DATABASE_VARIABLES.map(
      (name) => `${name} -> ${hostOf(databaseUrl)}`,
    ).join(', ')}`,
  );

  const prismaCli = path.join(
    path.dirname(require.resolve('prisma/package.json')),
    'build',
    'index.js',
  );
  // Must be async: PGlite serves connections from THIS process's event loop,
  // so a blocking (sync) child process call would deadlock the migration.
  // The Prisma CLI reads the database from DATABASE_URL, set above.
  const prisma = (...args: string[]) =>
    promisify(execFile)(process.execPath, [prismaCli, ...args], {
      cwd: path.resolve(__dirname, '..', '..'),
      env: { ...process.env },
    });
  await prisma('migrate', 'deploy');

  // resetDatabase() empties a database only if it holds this run's marker.
  const token = randomUUID();
  const sqlFile = path.join(
    os.tmpdir(),
    `infrasentinel-test-marker-${token}.sql`,
  );
  fs.writeFileSync(sqlFile, markerSql(token));
  try {
    await prisma(
      'db',
      'execute',
      '--schema',
      'prisma/schema.prisma',
      '--file',
      sqlFile,
    );
  } finally {
    fs.rmSync(sqlFile, { force: true });
  }
  process.env[TEST_DATABASE_TOKEN] = token;
}
