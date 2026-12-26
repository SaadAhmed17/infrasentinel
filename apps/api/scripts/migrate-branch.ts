/**
 * Runs Prisma migrations on a Neon test branch, never on the main database or the frozen
 * evaluation branch. A person runs it; Claude Code and tests never do (docs/RAG_HANDOVER.md §2.2).
 *
 * From apps/api:
 *   npx ts-node --transpile-only scripts/migrate-branch.ts --env-file <file> --confirm-host <host>
 *   npx ts-node --transpile-only scripts/migrate-branch.ts --env-file <file> --confirm-host <host> deploy
 *
 * <file> lies outside the repository and holds one line: DATABASE_URL, the branch's DIRECT
 * (non-pooler) owner URL with the database /neondb. --confirm-host repeats that URL's host, so
 * the branch is always chosen on purpose. Only hosts, the role and the database are printed.
 *
 * Refused: main's endpoint (pooler or direct), any database named in the project's own settings
 * files (apps/api/.env, apps/ai-service/.env, the frozen evaluation branch in .env.rag-eval, and
 * each file's PROTECTED_DB_HOST), a pooler host, a database other than neondb, a settings file
 * inside the repository, and a host that differs from --confirm-host.
 *
 * Prisma runs from an empty temporary folder with only this DATABASE_URL among the database
 * variables, so it cannot pick up apps/api/.env. "status" is the default; "deploy" shows the
 * status first and asks the person to type "deploy" before applying anything.
 */
import { spawnSync } from 'child_process';
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import * as readline from 'readline';
import {
  endpointOf,
  hostOf,
  readEnvFile,
  sameEndpoint,
} from '../test/setup/database-guard';

/** The main database's Neon endpoint, refused even when no settings file names it. */
export const MAIN_ENDPOINT = 'ep-misty-heart-aiczm5vm';

const API_DIR = path.resolve(__dirname, '..');
const REPO_DIR = path.resolve(API_DIR, '..', '..');
const AI_DIR = path.join(REPO_DIR, 'apps', 'ai-service');

/**
 * Settings files whose databases are never migrated by this script, and the variables read
 * from each. rls-test and the evaluation child branch are allowed, so only their
 * PROTECTED_DB_HOST (main) is taken.
 */
export const PROTECTED_SOURCES: [string, string[]][] = [
  [
    path.join(API_DIR, '.env'),
    ['DATABASE_URL', 'SYSTEM_DATABASE_URL', 'PROTECTED_DB_HOST'],
  ],
  [path.join(API_DIR, '.env.rls-test'), ['PROTECTED_DB_HOST']],
  [
    path.join(AI_DIR, '.env'),
    ['DATABASE_URL', 'RAG_DATABASE_URL', 'PROTECTED_DB_HOST'],
  ],
  [
    path.join(AI_DIR, '.env.rag-eval'),
    ['DATABASE_URL', 'RAG_DATABASE_URL', 'PROTECTED_DB_HOST'],
  ],
  [path.join(AI_DIR, '.env.rag-eval-r3'), ['PROTECTED_DB_HOST']],
];

/** A value from a settings file as a host: URLs give their host, bare hosts stay as they are. */
function asHost(value: string): string {
  return value.includes('://') ? hostOf(value) : value.trim();
}

/** Neon endpoint ids that must never be migrated here: main, plus every protected file's. */
export function protectedEndpoints(
  sources: [string, string[]][] = PROTECTED_SOURCES,
): Set<string> {
  const endpoints = new Set([MAIN_ENDPOINT]);
  for (const [file, keys] of sources) {
    if (!fs.existsSync(file)) continue;
    const values = readEnvFile(file);
    for (const key of keys) {
      const host = asHost(values[key] ?? '');
      if (host && !['localhost', '127.0.0.1', '::1'].includes(host)) {
        endpoints.add(endpointOf(host));
      }
    }
  }
  return endpoints;
}

export interface MigrationTarget {
  url: string;
  host: string;
  database: string;
  role: string;
}

/** The DATABASE_URL to migrate, or an error that says why it is refused. */
export function checkMigrationTarget(options: {
  envFile: string;
  url: string | undefined;
  confirmHost: string | undefined;
  protectedEndpoints: Set<string>;
  repoDir?: string;
}): MigrationTarget {
  const repoDir = path.resolve(options.repoDir ?? REPO_DIR);
  const envFile = path.resolve(options.envFile);
  const relative = path.relative(repoDir, envFile);
  if (!relative.startsWith('..') && !path.isAbsolute(relative)) {
    throw new Error(
      'Refusing: the settings file is inside the repository. Keep the owner URL in a file outside it.',
    );
  }
  if (!options.url) {
    throw new Error('Refusing: the settings file has no DATABASE_URL.');
  }
  let parsed: URL;
  try {
    parsed = new URL(options.url);
  } catch {
    throw new Error('Refusing: DATABASE_URL is not a valid URL.');
  }
  const host = parsed.hostname.toLowerCase();
  if (!host) throw new Error('Refusing: DATABASE_URL has no host.');
  for (const endpoint of options.protectedEndpoints) {
    if (sameEndpoint(host, endpoint)) {
      throw new Error(
        `Refusing: ${host} is the main database or another protected database (its endpoint is in a project settings file). This script only migrates test branches.`,
      );
    }
  }
  if (endpointOf(host) !== host.split('.')[0]) {
    throw new Error(
      `Refusing: ${host} is a pooler host. Migrations need the branch's direct host (without -pooler).`,
    );
  }
  const database = decodeURIComponent(parsed.pathname.replace(/^\//, ''));
  if (database !== 'neondb') {
    throw new Error(
      `Refusing: the database is "${database || '(none)'}", not "neondb". A leftover database (such as a Prisma shadow database) is the usual cause.`,
    );
  }
  const confirmHost = (options.confirmHost ?? '').trim().toLowerCase();
  if (confirmHost !== host) {
    throw new Error(
      `Refusing: DATABASE_URL's host is ${host}, but --confirm-host says ${confirmHost || '(nothing)'}.`,
    );
  }
  return {
    url: options.url,
    host,
    database,
    role: decodeURIComponent(parsed.username),
  };
}

/** The environment Prisma runs with: no database variable except this DATABASE_URL. */
export function prismaEnvironment(
  base: NodeJS.ProcessEnv,
  url: string,
): NodeJS.ProcessEnv {
  const env: NodeJS.ProcessEnv = {};
  for (const [key, value] of Object.entries(base)) {
    if (/_URL$/i.test(key) || key === 'PROTECTED_DB_HOST') continue;
    env[key] = value;
  }
  env.DATABASE_URL = url;
  return env;
}

function runPrisma(args: string[], url: string): number {
  const cli = require.resolve('prisma/build/index.js', { paths: [API_DIR] });
  const schema = path.join(API_DIR, 'prisma', 'schema.prisma');
  const workDir = fs.mkdtempSync(path.join(os.tmpdir(), 'migrate-branch-'));
  try {
    const result = spawnSync(
      process.execPath,
      [cli, ...args, '--schema', schema],
      {
        cwd: workDir,
        env: prismaEnvironment(process.env, url),
        stdio: 'inherit',
      },
    );
    return result.status ?? 1;
  } finally {
    fs.rmSync(workDir, { recursive: true, force: true });
  }
}

function ask(question: string): Promise<string> {
  const rl = readline.createInterface({
    input: process.stdin,
    output: process.stdout,
  });
  return new Promise((resolve) =>
    rl.question(question, (answer) => {
      rl.close();
      resolve(answer.trim());
    }),
  );
}

function parseArgs(argv: string[]): {
  envFile?: string;
  confirmHost?: string;
  command: string;
} {
  const out: { envFile?: string; confirmHost?: string; command: string } = {
    command: 'status',
  };
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === '--env-file') out.envFile = argv[++i];
    else if (argv[i] === '--confirm-host') out.confirmHost = argv[++i];
    else if (['status', 'deploy'].includes(argv[i])) out.command = argv[i];
    else throw new Error(`Unknown argument: ${argv[i]}`);
  }
  return out;
}

async function main(): Promise<number> {
  const args = parseArgs(process.argv.slice(2));
  if (!args.envFile || !fs.existsSync(args.envFile)) {
    throw new Error(
      'Give --env-file <file outside the repository with DATABASE_URL> and --confirm-host <its host>.',
    );
  }
  const target = checkMigrationTarget({
    envFile: args.envFile,
    url: readEnvFile(args.envFile).DATABASE_URL,
    confirmHost: args.confirmHost,
    protectedEndpoints: protectedEndpoints(),
  });
  console.log(
    `Target: ${target.host} / database ${target.database} / role ${target.role}`,
  );
  const status = runPrisma(['migrate', 'status'], target.url);
  if (args.command === 'status') return status;
  if (!process.stdin.isTTY) {
    throw new Error('Refusing: deploy asks a person to confirm in a terminal.');
  }
  const answer = await ask(
    `Apply the pending migrations above to ${target.host}? Type "deploy" to go on: `,
  );
  if (answer !== 'deploy') {
    console.log('Nothing applied.');
    return 1;
  }
  return runPrisma(['migrate', 'deploy'], target.url);
}

if (require.main === module) {
  main().then(
    (code) => process.exit(code),
    (err: Error) => {
      console.error(err.message);
      process.exit(1);
    },
  );
}
