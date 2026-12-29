/**
 * Jest setup for the cross-tenant suite: points the API at the Neon test branch, never at the
 * main database. Runs before any test file is loaded, so Prisma sees these values first
 * (Prisma's own .env loading does not override variables that are already set).
 *
 * apps/api/.env.rls-test (git-ignored) holds:
 *   SYSTEM_DATABASE_URL  trusted connection to the rls-test branch (table owner)
 *   DATABASE_URL         optional: the restricted role on the branch, once it exists
 *   PROTECTED_DB_HOST    the main database's host; any URL pointing at it is refused
 */
import * as fs from 'fs';
import * as path from 'path';
import { hostOf, readEnvFile, sameEndpoint } from './setup/database-guard';

const apiDir = path.join(__dirname, '..');
const testEnvFile =
  process.env.RLS_TEST_ENV_FILE ?? path.join(apiDir, '.env.rls-test');
if (!fs.existsSync(testEnvFile)) {
  throw new Error(
    `Cross-tenant tests need ${testEnvFile} (test-branch connection settings).`,
  );
}
const testEnv = readEnvFile(testEnvFile);
const protectedHost = testEnv.PROTECTED_DB_HOST;
const systemUrl = testEnv.SYSTEM_DATABASE_URL;
// Before row-level security exists there is no restricted role yet: both connections use the owner.
const appUrl = testEnv.DATABASE_URL || systemUrl;
if (!protectedHost || !systemUrl) {
  throw new Error(
    '.env.rls-test must set SYSTEM_DATABASE_URL and PROTECTED_DB_HOST.',
  );
}
for (const [name, url] of [
  ['SYSTEM_DATABASE_URL', systemUrl],
  ['DATABASE_URL', appUrl],
]) {
  // Compares endpoints, so main's pooler and direct hosts are both refused (DEF-55).
  const host = hostOf(url);
  if (!host || sameEndpoint(host, protectedHost)) {
    throw new Error(
      `Refusing to run: ${name} in .env.rls-test points at the protected (main) database.`,
    );
  }
}

process.env.DATABASE_URL = appUrl;
process.env.SYSTEM_DATABASE_URL = systemUrl;
process.env.CROSS_TENANT_RESTRICTED_ROLE = testEnv.DATABASE_URL ? '1' : '';

// Test-only settings: signup signs in straight away, no email is sent, and no request reaches the
// real ai-service (the suite starts a fake one and overwrites AI_SERVICE_URL).
process.env.EMAIL_VERIFICATION_REQUIRED = 'false';
process.env.SMTP_HOST = '';
process.env.AI_SERVICE_URL = 'http://127.0.0.1:9';

// Everything else (JWT secrets, expiry times, ...) from the API's normal .env. Database URLs from
// that file are never used here.
const baseEnvFile = path.join(apiDir, '.env');
if (fs.existsSync(baseEnvFile)) {
  for (const [key, value] of Object.entries(readEnvFile(baseEnvFile))) {
    if (!key.includes('DATABASE_URL') && process.env[key] === undefined) {
      process.env[key] = value;
    }
  }
}
