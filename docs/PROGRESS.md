# Progress

Current status, verified results, known issues and next steps. Feature history lives in [CHANGELOG.md](../CHANGELOG.md); planned work in [DEVELOPMENT_PLAN.md](DEVELOPMENT_PLAN.md); rationale in [TECHNICAL_DECISIONS.md](TECHNICAL_DECISIONS.md).

**Last updated:** 2026-12-05 · **Branch:** `main` · **Last commit:** `aed158e` (2026-10-05)

## Legend

- **Done**: implemented, and the code was read to confirm it.
- **Partial**: exists but is incomplete or has known gaps.
- **Claimed**: reported in README/CHANGELOG but not re-checked this session (needs live VMs/DB).

## Feature status

### Platform & security

| Feature | Status | Where |
|---|---|---|
| Signup (creates org + OWNER), login, JWT access/refresh, silent refresh in web client | Done | `apps/api/src/auth/`, `apps/web/src/lib/api-client.ts` |
| Change password | Done | `POST /auth/change-password`, `settings/page.tsx` |
| 6-role RBAC via `@Roles` + `RolesGuard` | Done | all controllers |
| OWNER escalation guard + "last owner" protection | Done | `organizations.service.ts` |
| Invitations (7-day expiry) + accept-invite page | Done (no email delivery: invite link must be shared manually) | `organizations/`, `accept-invite/page.tsx` |
| Tenant scoping by JWT `organizationId` | Done, see known issues K1 and K2 | services |
| Agent API keys: shown once, regenerable | Partial: still returned by the metrics endpoint (K1) | `servers/` |
| api ↔ ai-service shared secret | Done | `main.py` `verify_internal_secret` |

### Monitoring & SIEM

| Feature | Status | Notes |
|---|---|---|
| Metrics agent (9 features, psutil) | Done | `apps/agent/agent.py` |
| SSH auth-log + sudo agent | Done | `ssh_log_agent.py` tails `/var/log/auth.log` → `SSH_LOGIN_FAILURE/SUCCESS`, `SUDO_COMMAND` |
| Server CRUD, live dashboards, status | Done | offline after 120 s without a heartbeat (`markStaleServersOffline`) |
| Rule types: `METRIC_THRESHOLD`, `EVENT_FREQUENCY`, `HEARTBEAT_MISSING`, `CREDENTIAL_STUFFING`, `ANOMALY_DETECTION`, `UNUSUAL_ACCESS` | Done | `rule-engine.service.ts`, evaluated every 30 s |
| API-abuse detection (`API_REQUEST` events → `EVENT_FREQUENCY`) | Done | `api-usage.middleware.ts` |
| Alert dedup (one OPEN alert per rule + server or group) | Done | |
| Alert → incident correlation | Partial: groups all uncorrelated alerts per org + server each minute; the comment mentions a 5-minute window, but no window is applied | `correlateAlertsIntoIncidents` |
| Incident status (Open/Investigating/Resolved) with alert cascade | Done | `incidents.service.ts` |
| Rules UI (create/edit/delete/toggle/presets), Incidents UI, Dashboard | Done | `apps/web/src/app/*` |
| Notifications (email) | Not started | |
| Remaining attack categories (9 of 15) | Not started | see Development Plan, Stage 3 |

### AI / ML

| Feature | Status | Notes |
|---|---|---|
| Per-server LSTM-Autoencoder pipeline (`preprocess.py` → `train.py` → `inference.py`) | Done; Stage 1 reliability fixes applied (gap-aware windows, per-server features, K3, K7) | 24 tests in `apps/ai-service/tests/` |
| Trained models | 3 servers, retrained 2026-12-05 with Stage 1 (P95 × 1.0); thresholds 0.0134 / 0.0120 / 0.0130 (InfraServer01/02/03) | not in git; see D20 |
| Anomaly → Alert via `ANOMALY_DETECTION` rule; live badge on server page | Done | |
| Quantitative model evaluation (precision/recall, labelled attacks, held-out test set) | Not started | needed for defence; see Development Plan, Stage 2 |
| RAG assistant: embeddings in pgvector, hybrid retrieval, org-filtered SQL, Groq answer with sources | Done | `rag.py`, `assistant/page.tsx` |
| Auto-index on incident creation | Partial: race with alert linking (K4); not re-indexed on status change (K5) | |

### Attack detections reported (Claimed)

README/CHANGELOG report real-data detection of SSH brute-force, web-login brute-force, credential stuffing, service crash, unauthorized root access and API abuse. These were not re-run in this session. Capture evidence (screenshots/logs) before the defence.

## Verification run this session (2026-12-05)

| Check | Command | Result |
|---|---|---|
| API unit tests | `npx jest` in `apps/api` | **3 suites, 7 tests passed** |
| API lint (no `--fix`) | `npx eslint "{src,apps,libs,test}/**/*.ts"` | no errors reported |
| Web lint | `npx eslint` in `apps/web` | no errors reported |
| AI-service lint | `ruff check .` (venv) | **All checks passed** |
| Builds, e2e test, `python -c "import main"`, runtime/DB checks | — | **not run** |

### Test coverage reality
- `auth.service.spec.ts`: 4 tests (duplicate signup, unknown email, wrong password, success).
- `rule-engine.service.spec.ts`: 2 tests (no rules; duplicate-alert suppression).
- `app.controller.spec.ts` and `test/app.e2e-spec.ts` are the default Nest "Hello World" scaffolds.
- No tests for ai-service, web, organizations, incidents or RAG isolation.
- **CI does not run tests.** It only runs lint, build and the Python import check.

## Known issues

Found by reading the code on 2026-12-05. K3 and K7 were fixed by the Stage 1 LSTM reliability package; the rest are open.

| ID | Severity | Issue | Location |
|---|---|---|---|
| K1 | High (security) | `GET /servers/:id/metrics` returns the full `server` row, **including `apiKey`**, to any org member (including VIEWER). The web UI does not display it, but the JSON response contains it. | `servers.service.ts` `getServerMetrics` |
| K2 | Medium (tenancy) | Events with `organizationId = null` (login failures for unknown emails, unauthenticated API requests) are matched by **every** org's `EVENT_FREQUENCY` / `CREDENTIAL_STUFFING` / `UNUSUAL_ACCESS` rules (`OR: [{organizationId}, {organizationId: null}]`). One tenant's alerts can contain other tenants' attempted emails and IPs. | `rule-engine.service.ts` |
| K3 | **Fixed (Stage 1)**: `train.py` now uses `copy.deepcopy(model.state_dict())`, with a test | Was: `best_model_state = model.state_dict()` stores references, not a copy, so later epochs overwrite it. The "restore best model" step therefore keeps the **last** epoch's weights. `best_val_loss` in `config.json` does not match the saved weights. | `train.py` |
| K4 | Low | The incident is indexed for RAG (`void ragService.indexIncident`) **before** its alerts are linked (`alert.updateMany`), so the embedded summary may miss its alerts. | `correlateAlertsIntoIncidents` |
| K5 | Low | Incident status changes are not re-embedded, so the RAG may report stale status until a manual "Reindex". | `incidents.service.ts` |
| K6 | Low | The threshold (95th percentile) is calibrated on the same validation split used for early stopping. There is no independent test split. | `train.py` |
| K7 | **Fixed (Stage 1)**: the inference cache reloads when `config.json` changes, and `ARTIFACTS_DIR` is absolute (`lstm_config.py`), with a test | Was: `inference.py` caches models in memory forever, so retrained models need an ai-service restart. `preprocess.py`/`train.py` use the relative path `artifacts/` and must run from `apps/ai-service`. | ai-service |
| K8 | Low | `PATCH /incidents/:id/status` takes an unvalidated `status` string. An invalid value fails inside Prisma (500), not with a 400. | `incidents.controller.ts` |
| K9 | Low | Refresh tokens are stateless: no revocation on logout or password change. Tokens live in `localStorage`. | `auth.service.ts`, web |
| K10 | Low (docs/config) | README says the ai-service runs on `:8001`, but code and `.env.example` use `8000`. `apps/api/.env.example` contains real-looking JWT secrets and `apps/agent/.env.example` a real-looking API key. README's "9 remaining" attack types lists only 8 names. | docs |
| K11 | Info | CORS origin is hard-coded to `http://localhost:3000`, and there is no deployment config (only the `chore: prep for Render deployment` commit). | `main.ts` |

## Next steps

See [DEVELOPMENT_PLAN.md](DEVELOPMENT_PLAN.md). Recommended order: Stage 1 security/correctness fixes (K1–K5), then Stage 2 ML evaluation, then new attack types.
