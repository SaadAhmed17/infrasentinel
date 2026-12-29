// Keeps automated tests away from real databases (DEF-55).
//
// On 2026-12-13 the integration suite emptied the main database: global-setup.ts
// pointed only DATABASE_URL at the test database, while PrismaService connects
// with SYSTEM_DATABASE_URL first, and Prisma filled that in from apps/api/.env
// (the main database). Three layers now stop that from happening again:
//   1. apps/api/.env is never loaded during tests (hideApiEnvFile).
//   2. Every database variable must point at a local host, or the run refuses to
//      start (refuseNonLocalDatabases), and global-setup.ts points all of them
//      at the test database.
//   3. resetDatabase() empties a database only after finding the marker that
//      global-setup.ts wrote into this run's test database (assertTestDatabase).
//
// This module must not load @prisma/client: requiring it already copies
// apps/api/.env into process.env, before any client is created. Only its type
// is imported, which disappears at compile time.
import fs from 'fs';
import * as path from 'path';
import type { PrismaClient } from '@prisma/client';

/**
 * Every database variable the API reads: schema.prisma and tenant-prisma.service.ts
 * (DATABASE_URL), prisma.service.ts (SYSTEM_DATABASE_URL). A new database variable
 * must be added here in the same commit.
 */
export const API_DATABASE_VARIABLES = ['DATABASE_URL', 'SYSTEM_DATABASE_URL'];

/** The API's own settings, with the real database URLs. Tests never load it. */
export const API_ENV_FILE = path.resolve(__dirname, '..', '..', '.env');

/** Unit tests have no database: nothing listens on port 9, so a stray connection fails at once. */
export const NO_TEST_DATABASE_URL =
  'postgresql://tests@127.0.0.1:9/no_test_database';

/** Environment variable that carries this run's marker from global-setup.ts to the tests. */
export const TEST_DATABASE_TOKEN = 'INTEGRATION_TEST_DATABASE_TOKEN';

const LOCAL_HOSTS = new Set(['localhost', '127.0.0.1', '::1', '[::1]']);

export function hostOf(url: string): string {
  try {
    return new URL(url).hostname;
  } catch {
    return /@([^/?:]+)/.exec(url)?.[1] ?? '';
  }
}

/** The Neon endpoint id of a host: its pooler and direct hosts give the same id. */
export function endpointOf(host: string): string {
  return host
    .toLowerCase()
    .split('.')[0]
    .replace(/-pooler$/, '');
}

/** True when two hosts are the same database endpoint (pooler or direct). */
export function sameEndpoint(a: string, b: string): boolean {
  return !!a && !!b && endpointOf(a) === endpointOf(b);
}

function isDatabaseVariable(name: string, value: string): boolean {
  return (
    API_DATABASE_VARIABLES.includes(name) ||
    /(DATABASE|_DB|DIRECT)_URL$/.test(name) ||
    /^postgres(ql)?:\/\//i.test(value.trim())
  );
}

export interface DatabaseVariable {
  name: string;
  host: string;
  local: boolean;
}

/** Name and host (never the credentials) of every database variable in env. */
export function databaseVariables(
  env: Record<string, string | undefined>,
): DatabaseVariable[] {
  return Object.entries(env)
    .filter(([name, value]) => !!value && isDatabaseVariable(name, value))
    .map(([name, value]) => {
      const host = hostOf(value as string);
      return { name, host: host || '(no host)', local: LOCAL_HOSTS.has(host) };
    })
    .sort((a, b) => a.name.localeCompare(b.name));
}

/** Throws, naming each variable and its host, if any database variable is not local. */
export function refuseNonLocalDatabases(
  env: Record<string, string | undefined>,
  where: string,
): void {
  const remote = databaseVariables(env).filter((v) => !v.local);
  if (remote.length > 0) {
    throw new Error(
      `Refusing to run tests: ${where} has database variables that are not local: ` +
        remote.map((v) => `${v.name} -> ${v.host}`).join(', ') +
        '. Tests may only use a local test database.',
    );
  }
}

/** KEY=value lines of an env file (comments and blank lines skipped). */
export function readEnvFile(file: string): Record<string, string> {
  const values: Record<string, string> = {};
  for (const line of fs.readFileSync(file, 'utf8').split(/\r?\n/)) {
    const match = /^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$/.exec(line);
    if (!match || line.trimStart().startsWith('#')) continue;
    values[match[1]] = match[2].replace(/^(['"])(.*)\1$/, '$2');
  }
  return values;
}

const HIDDEN = Symbol.for('infrasentinel.tests.hiddenApiEnvFile');

/**
 * Makes apps/api/.env invisible to this process, so Prisma never loads it.
 *
 * Prisma reads apps/api/.env every time a client is created and copies in each
 * variable that is not set yet, and it has no switch to turn that off. It only
 * reads the file if fs.existsSync says it is there, so tests answer "no" for that
 * one path. Every other path is untouched. Tests use only the values set in
 * env.ts and global-setup.ts, exactly as in CI, where the file does not exist.
 */
export function hideApiEnvFile(): void {
  // The default import is Node's own fs object, shared with Prisma.
  const target = fs as unknown as {
    existsSync: typeof fs.existsSync;
    [HIDDEN]?: boolean;
  };
  if (target[HIDDEN]) return;
  const realExistsSync = fs.existsSync;
  target.existsSync = (file: fs.PathLike) =>
    typeof file === 'string' && path.relative(file, API_ENV_FILE) === ''
      ? false
      : realExistsSync(file);
  target[HIDDEN] = true;
}

/** SQL that writes this run's marker (a random UUID) into the test database. */
export function markerSql(token: string): string {
  if (!/^[0-9a-f-]{36}$/.test(token)) throw new Error('marker must be a UUID');
  return [
    'CREATE SCHEMA IF NOT EXISTS integration_test;',
    'DROP TABLE IF EXISTS integration_test.marker;',
    'CREATE TABLE integration_test.marker (token text NOT NULL);',
    `INSERT INTO integration_test.marker (token) VALUES ('${token}');`,
  ].join('\n');
}

/**
 * Throws unless this connection is the test database that global-setup.ts
 * prepared for this run: it must hold this run's marker. Asks the connection
 * itself, so it holds whatever URL the client was given.
 */
export async function assertTestDatabase(prisma: PrismaClient): Promise<void> {
  const expected = process.env[TEST_DATABASE_TOKEN];
  let found: string | undefined;
  try {
    const rows = await prisma.$queryRawUnsafe<{ token: string }[]>(
      'SELECT token FROM integration_test.marker',
    );
    found = rows[0]?.token;
  } catch {
    found = undefined; // no marker table: not a test database
  }
  if (!expected || found !== expected) {
    throw new Error(
      'Refusing to empty the database: this connection is not the test database ' +
        'that global-setup.ts prepared for this run (its marker is missing or different).',
    );
  }
}
