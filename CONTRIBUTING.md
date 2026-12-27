# Contributing to InfraSentinel

## Branch Strategy

- `main` — protected, always deployable. Never push directly.
- `develop` — main working branch. The project owner works here directly. CI on it must stay green.
- `team-dev` — the teammates' working branch. It reaches `develop` only through a merge the owner confirms.
- Short-lived branches (`feat/short-description`, `fix/short-description`, `chore/short-description`) — for bigger or risky changes, such as migrations and redesigns. Deleted after the merge.

## Commit Convention

We use [Conventional Commits](https://www.conventionalcommits.org/):
- `feat: add server metrics chart`
- `fix: resolve CORS error on signup`
- `chore: update dependencies`
- `docs: update README`

## Workflow

Teammates, on `team-dev`:

1. Bring in the latest `develop` first: `git switch team-dev`, `git pull`, `git fetch origin`, `git merge origin/develop`
2. Commit with conventional messages and push to `team-dev`
3. When the work is ready and CI is green, ask the owner to merge it into `develop`

Bigger or risky changes, on a short-lived branch:

1. Branch off `develop`: `git switch -c feat/your-feature develop`
2. Commit with conventional messages, push, and open a PR into `develop` (CI runs on these branches only through a PR)
3. The owner confirms the merge once CI (lint, build and tests) is green; then the branch is deleted

## Code Style

- Backend: NestJS module pattern (Controller → Service → Prisma). Business logic stays in services, never in controllers.
- Frontend: Components in `src/components`, pages in `src/app`. Use the existing `apiClient` wrapper for all API calls — no raw `fetch()`.
- Run `pnpm lint` before pushing — CI will block merges on lint failures.

## Environment Setup

See each app's `.env.example` for required variables. Never commit real `.env` files.