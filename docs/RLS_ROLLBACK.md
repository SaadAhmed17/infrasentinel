# Row-level security: rollback card

Keep this open on demo day. Row-level security (RLS) went live on the main database on 2026-12-12 (D33 in [TECHNICAL_DECISIONS.md](TECHNICAL_DECISIONS.md)).

## How to tell which mode is live

The API logs one line at startup:

- `Row-level security: ON (restricted role, organization set per query)`
- `Row-level security: OFF (owner connection)`

## When to roll back

- Pages show empty lists although the data exists.
- `permission denied for table ...` appears in the API log.
- Pages are too slow for the demo.
- Anything you can't explain within a minute.

## Turn RLS off (about 1 minute, no migration)

> **Warning: only ONE `DATABASE_URL` line may be active in `apps/api/.env`.** If two are active, the last one wins, and the API may quietly run in the other mode. Always comment one out with `#`.

1. **`apps/api/.env`:** put `#` in front of the `infrasentinel_app` `DATABASE_URL` line, and remove the `#` from the owner `DATABASE_URL` line. Leave `SYSTEM_DATABASE_URL` as it is.
2. **`apps/ai-service/.env`:** leave it as it is. Since 2026-12-17 the AI service runs only as the restricted role and sets the organization itself (D44); it refuses to start with an owner URL. Rollback is for the API only.
3. **Restart.** Watch mode does not reload `.env`.
   - `pnpm dev`: press Ctrl+C, then run `pnpm dev` again.
   - Production builds: press Ctrl+C in both terminals. Then run `pnpm --filter api start:prod`, and in `apps/ai-service` run `venv\Scripts\python.exe -m uvicorn main:app --port 8000`.
4. **Check:** the API log shows `Row-level security: OFF (owner connection)`, and the dashboard shows your data.

**Why this works:**
- **Security:** PostgreSQL never applies RLS to the table owner (`neondb_owner`, which also has BYPASSRLS). The policies stay in the database, unused.
- **Speed:** when both URLs log in as the same user, the API skips the per-query organization setting, so the API's original speed comes back. The assistant keeps its setting; it is sent in the same message as each query.

## Turn RLS back on

Do step 1 in reverse, restart, and check that the log shows `Row-level security: ON`.

## The `.env` layout this card assumes

`apps/api/.env`:
```
# RLS ON: signed-in requests use the restricted role
DATABASE_URL="postgresql://infrasentinel_app:<password>@<main host>/neondb?<options>"
# RLS OFF (rollback): comment out the line above and uncomment this one
# DATABASE_URL="<owner URL>"
# Trusted connection for system work: always the owner
SYSTEM_DATABASE_URL="<owner URL>"
```

`apps/ai-service/.env`: `DATABASE_URL` and `RAG_DATABASE_URL` are both `postgresql://infrasentinel_app:<password>@<main host>/neondb?<options>` (D44). Training and the evaluation scripts never read this file: they use the file that `TRAIN_ENV_FILE` names, outside the repository.

## Prisma commands while RLS is on

`prisma migrate` and `prisma studio` use `DATABASE_URL`, which is the restricted role while RLS is on. They will fail with `permission denied` or show no rows.

Before running them, switch to the owner line as in step 1, and switch back afterwards. The API needs a restart only if it should change mode.

## Last resort only

If the database itself were damaged, Neon can restore main from the branch `backup-before-rls` (made on 2026-12-12, just before the migration). This loses everything written since then, so decide it together first. The steps above never need it.
