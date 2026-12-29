// Runs before every API test command in package.json (DEF-55). Prints the host
// (never the credentials) of every database variable, from the environment and
// from apps/api/.env, and stops the run if the environment has one that is not
// local. The jest setup files (env.ts, global-setup.ts) repeat the check, so it
// also holds when jest is started directly, as in CI.
import * as fs from 'fs';
import {
  API_DATABASE_VARIABLES,
  API_ENV_FILE,
  databaseVariables,
  hostOf,
  readEnvFile,
  refuseNonLocalDatabases,
} from './database-guard';

console.log('Test database check (hosts only):');

const fromEnvironment = databaseVariables(process.env);
if (fromEnvironment.length === 0) {
  console.log('  environment: no database variables');
}
for (const v of fromEnvironment) {
  console.log(
    `  environment: ${v.name} -> ${v.host}${v.local ? '' : '   NOT LOCAL'}`,
  );
}

if (fs.existsSync(API_ENV_FILE)) {
  for (const v of databaseVariables(readEnvFile(API_ENV_FILE))) {
    console.log(
      `  apps/api/.env: ${v.name} -> ${v.host}   (never loaded by tests)`,
    );
  }
}

const testDatabase = process.env.TEST_DATABASE_URL
  ? hostOf(process.env.TEST_DATABASE_URL)
  : '127.0.0.1 (PGlite, started by global-setup.ts)';
console.log(
  `  integration tests will use: ${testDatabase} for ${API_DATABASE_VARIABLES.join(', ')}`,
);

try {
  refuseNonLocalDatabases(process.env, 'the environment');
} catch (error) {
  console.error((error as Error).message);
  process.exit(1);
}
console.log('  OK: every database variable the tests can use is local.');
