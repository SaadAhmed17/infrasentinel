// Deterministic, obviously-fake configuration for automated tests.
// These are NOT real secrets: tokens signed with them only work inside tests.
import {
  API_DATABASE_VARIABLES,
  NO_TEST_DATABASE_URL,
  hideApiEnvFile,
  refuseNonLocalDatabases,
} from './database-guard';

// Never load apps/api/.env (DEF-55): it holds the real database URLs. Tests use
// only the values set here and in global-setup.ts, the same as in CI.
hideApiEnvFile();

// Integration runs: global-setup.ts has pointed every database variable at the
// local test database. Unit runs have no database.
for (const name of API_DATABASE_VARIABLES) {
  process.env[name] ||= NO_TEST_DATABASE_URL;
}
refuseNonLocalDatabases(process.env, 'the test environment');

process.env.JWT_ACCESS_SECRET = 'test-access-secret-not-for-production';
process.env.JWT_REFRESH_SECRET = 'test-refresh-secret-not-for-production';
process.env.JWT_ACCESS_EXPIRY = '15m';
process.env.JWT_REFRESH_EXPIRY = '7d';

// Nothing listens on port 9, so calls to the AI service fail immediately
// instead of reaching a real model/LLM. Tests that need AI behaviour stub it.
process.env.AI_SERVICE_URL = 'http://127.0.0.1:9';
process.env.AI_SERVICE_SHARED_SECRET = 'test-shared-secret';

// Never reach a real mail server. Tests that need e-mail replace the MailService.
process.env.SMTP_HOST = '';
