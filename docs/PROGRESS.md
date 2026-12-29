# Progress

Current status, verified results, known issues and next steps. Feature history lives in [CHANGELOG.md](../CHANGELOG.md); planned work in [DEVELOPMENT_PLAN.md](DEVELOPMENT_PLAN.md); rationale in [TECHNICAL_DECISIONS.md](TECHNICAL_DECISIONS.md).

**Last updated:** 2026-12-29 · **Branch:** `develop`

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
| Email verification at signup (switch `EMAIL_VERIFICATION_REQUIRED`, off by default) | Done 2026-12-12 (see below) | `auth.service.ts`, `mail/`, `check-email/`, `verify-email/` |
| Forgot / reset password by email (sign-in page and Settings) | Done 2026-12-12 (see below) | `auth.service.ts`, `forgot-password/`, `reset-password/` |
| 6-role RBAC via `@Roles` + `RolesGuard` | Done | all controllers |
| OWNER escalation guard + "last owner" protection | Done | `organizations.service.ts` |
| Invitations (7-day expiry) + accept-invite page | Done (no email delivery: invite link must be shared manually; its address comes from `WEB_URL`); accepting signs the new member in (K16) and counts the email as verified | `organizations/`, `accept-invite/page.tsx` |
| Tenant scoping by JWT `organizationId` | Done; K1 and K2 fixed by the team-dev merge (2026-12-12) | services |
| PostgreSQL row-level security (second isolation layer, restricted role `infrasentinel_app`) | Done 2026-12-12, live on main (see below; D33; rollback card [RLS_ROLLBACK.md](RLS_ROLLBACK.md)) | `prisma/migrations/20261212200100_*`, `src/prisma/tenant-prisma.service.ts`, `rag.py` |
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
| Rules UI (create/edit/delete/toggle/presets), Incidents UI, Dashboard | Done; restyled 2026-12-11/12 (see below) | `apps/web/src/app/*` |
| Public home, About and Contact pages | Done 2026-12-12; home rebuilt the same day as a one-page product site (see below) | `app/page.tsx`, `app/about/`, `app/contact/`, `components/landing/` |
| In-app alert bell (new open alerts, refreshed every 15 s) | Done 2026-12-12 | `components/notification-bell.tsx` |
| Light and dark theme | Done 2026-12-12 | `app/globals.css`, `components/theme-toggle.tsx` |
| Notifications (email) | Not started | |
| Remaining attack categories (9 of 15) | Not started | see Development Plan, Stage 3 |

### AI / ML

| Feature | Status | Notes |
|---|---|---|
| Per-server LSTM-Autoencoder pipeline (`preprocess.py` → `train.py` → `inference.py`) | Done; Stage 1 reliability fixes applied (gap-aware windows, per-server features, K3, K7) | 24 tests in `apps/ai-service/tests/` |
| Trained models | 3 servers, retrained 2026-12-05 with Stage 1 (P95 × 1.0); thresholds 0.0134 / 0.0120 / 0.0130 (InfraServer01/02/03) | not in git; see D20 |
| Anomaly → Alert via `ANOMALY_DETECTION` rule; live badge on server page | Done | |
| Quantitative model evaluation (precision/recall, labelled attacks, held-out test set) | In progress (Stage 2) | M1 done (see below); dev labels complete (51: 36 faults, 12 benign, 3 × 24 h normal); M2 implemented 2026-12-09; M3 done 2026-12-10 (not yet run on real data); M4–M9 pending |
| Stage 2 M1: labelling tool `eval/inject_faults.py`, `eval/clock_check.py`, `eval/PROTOCOL.md` | Done 2026-12-05 | Dry runs on all 3 VMs passed; dev faults collected 2026-12-07/08 in 3 parts (below) |
| RAG assistant: embeddings in pgvector, hybrid retrieval, org-filtered SQL, Groq answer with sources | Done; reworked 2026-12-11 (live status, retrieval of open and last-24-h incidents, plain-text answers; D15, D16) | `rag.py`, `assistant/page.tsx`; 9 tests in `tests/test_rag.py` |
| Auto-index on incident creation | Done: indexed after its alerts are linked (K4 fixed); status read live at query time (K5 fixed) | |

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

Found by reading the code on 2026-12-05 (K12 onward found later). K3 and K7 were fixed by the Stage 1 LSTM reliability package; K4, K5 and K13–K15 were fixed on 2026-12-11, K16 and K17 on 2026-12-12, K1, K2 and K12 by the team-dev merge on 2026-12-12, and K20 by the assistant hardening (R1) on 2026-12-14. The rest are open.

| ID | Severity | Issue | Location |
|---|---|---|---|
| K1 | **Fixed (2026-12-12, team-dev merge)** | Was: `GET /servers/:id/metrics` returned the full `server` row, **including `apiKey`**, to any org member (including VIEWER). The web UI did not display it, but the JSON response contained it. Now every server response except create and regenerate-key selects `SERVER_PUBLIC_FIELDS`, without `apiKey` (team-dev, DEF-07/21). | `servers.service.ts` `getServerMetrics` |
| K2 | **Fixed (2026-12-12, team-dev merge)** | Was: events with `organizationId = null` (login failures for unknown emails, unauthenticated API requests) are matched by **every** org's `EVENT_FREQUENCY` / `CREDENTIAL_STUFFING` / `UNUSUAL_ACCESS` rules (`OR: [{organizationId}, {organizationId: null}]`). One tenant's alerts could contain other tenants' attempted emails and IPs. Now every event rule reads only its own organization's events (team-dev, DEF-05), with integration tests. | `rule-engine.service.ts` |
| K3 | **Fixed (Stage 1)**: `train.py` now uses `copy.deepcopy(model.state_dict())`, with a test | Was: `best_model_state = model.state_dict()` stores references, not a copy, so later epochs overwrite it. The "restore best model" step therefore keeps the **last** epoch's weights. `best_val_loss` in `config.json` does not match the saved weights. | `train.py` |
| K4 | **Fixed (2026-12-11)**: indexing now runs after `alert.updateMany`, with a test | Was: the incident was indexed for RAG (`void ragService.indexIncident`) **before** its alerts were linked, so the embedded summary could miss its alerts. On 2026-12-11, 6 of 95 stored summaries had no alert; after a Reindex all 98 match their linked alerts. | `correlateAlertsIntoIncidents` |
| K5 | **Fixed (2026-12-11)**: at query time the summary's status line is replaced with the incident's current status, with tests | Was: incident status changes were not re-embedded, so the RAG reported stale status (for example OPEN for auto-resolved incidents) until a manual "Reindex". | `rag.py` `with_live_status` |
| K6 | Low | The threshold (95th percentile) is calibrated on the same validation split used for early stopping. There is no independent test split. | `train.py` |
| K7 | **Fixed (Stage 1)**: the inference cache reloads when `config.json` changes, and `ARTIFACTS_DIR` is absolute (`lstm_config.py`), with a test | Was: `inference.py` caches models in memory forever, so retrained models need an ai-service restart. `preprocess.py`/`train.py` use the relative path `artifacts/` and must run from `apps/ai-service`. | ai-service |
| K8 | Low | `PATCH /incidents/:id/status` takes an unvalidated `status` string. An invalid value fails inside Prisma (500), not with a 400. | `incidents.controller.ts` |
| K9 | Low | Refresh tokens are stateless: no revocation on logout or change password. Tokens live in `localStorage`. **Partly addressed (2026-12-12):** a password *reset* by email now makes every older refresh token invalid (`passwordChangedAt`, D32); access tokens still last up to 15 minutes. | `auth.service.ts`, web |
| K10 | Low (docs/config) | **Port fixed (2026-12-29):** the README said the ai-service runs on `:8001`; it now says `8000`, like the code. README's "9 remaining" attack types lists only 8 names. **Secrets part fixed (2026-12-12):** the `.env.example` files now hold placeholders only. They had held the real JWT secrets (the same as the API's local `.env`), the Neon host and user, and an agent key that no server uses. The repository is public, so the owner rotates the JWT secrets in the local `.env`. A real Neon password is still in git history (commit `ead8090`, July); it differs from the current one. | docs, `.env.example` |
| K11 | Info | CORS origin is hard-coded to `http://localhost:3000`, and there is no deployment config (only the `chore: prep for Render deployment` commit). | `main.ts` |
| K12 | Low (found 2026-12-10) | A `METRIC_THRESHOLD` rule "for N s" fires when every reading in the last N s breaches, even when only one reading is in that window (for example right after a data gap or agent restart). There is no minimum number of readings. **Do not change it before the Stage 2 evaluation ends:** the evaluation must match what ran (D27). Fix afterwards, e.g. by requiring a minimum number of readings in the window. **Fixed in code by the team-dev merge (2026-12-12, DEF-15):** the breaching readings must now cover the whole duration (give or take 15 s). Owner decision (2026-12-12): the live engine uses the fixed behaviour. Before the sealed test (after the presentation) the simulator and the real-alert cross-check move to "engine v2" (K12 fix, auto-resolve, restart pause) and the cross-check is re-run (DEVELOPMENT_PLAN.md, Stage 2 next steps 8 and 9). | `rule-engine.service.ts` `evaluateMetricRule` |
| K13 | Medium (found 2026-12-10) | Alerts never resolve by themselves. An alert stays OPEN until someone resolves its incident, and the rule engine raises no new alert for that rule and server while one is OPEN. So one stale alert silently blocks every later alert: during the dev period, 4 alerts left open since 2026-12-05/07 blocked 6 of 8 static-rule firing starts (real-alert cross-check). **Fixed in code on 2026-12-11 (owner decision, before the presentation; D30):** metric, LSTM-anomaly and heartbeat alerts now auto-resolve once their condition has not been seen for 10 minutes; live after the API restarts. The dev evaluation is unaffected (it reads the saved snapshot and alert file). Before the sealed test, the simulator and the real-alert cross-check must model this ("engine v2", planned after the presentation). | `rule-engine.service.ts`, `incidents.service.ts` |
| K14 | **Fixed (2026-12-11)**, with tests | The AI assistant was down: commit `81c3a4b` replaced the API's request headers to the ai-service and dropped `Content-Type: application/json`, so FastAPI rejected every query and reindex with 422. Auto-indexing failed silently too. Now one helper sends both headers, and a failed auto-index is logged. | `rag.service.ts` |
| K15 | **Fixed (2026-12-11)**, with tests | After the API had been stopped for more than 10 minutes, auto-resolve (D30) ran before any rule had refreshed `lastSeenAt` and closed alerts whose condition was still true. Seen at 06:40: the heartbeat alerts of the two offline servers were closed and opened again 11 s later as new incidents. Now auto-resolve does nothing in the first 10 minutes after the API starts. | `rule-engine.service.ts` `autoResolveClearedAlerts` |
| K16 | **Fixed (2026-12-12)** | Accepting an invitation saved the tokens but did not tell the web app's auth state, so the new member was sent to the sign-in page instead of the dashboard. Now accept-invite signs in through the same `startSession` step as login and signup. | `auth-context.tsx`, `accept-invite/page.tsx` |
| K17 | **Fixed (2026-12-12)** | CI `Lint (ai-service)` failed with ruff EXE001: `eval/inject_faults.py` has a shebang but was stored in git as not executable. Fixed by marking it executable in git (mode 100755); the file content, and so its sha256 recorded by the evaluation reports, is unchanged. Ruff skips this check on Windows, which is why the local lint passed. | `apps/ai-service/eval/inject_faults.py` |
| K18 | **Fixed (2026-12-12)**, with tests | Found by the row-level security audit: `PATCH /rules/:id` took `Partial<CreateRuleDto>`, which the validation pipe can't check (a generic type compiles to `Object`). So a body with `organizationId` could move a rule into another organization. Now `UpdateRuleDto` validates and strips unknown fields. RLS would also block it now (D33). | `rules.controller.ts`, `dto/update-rule.dto.ts` |
| K19 | Medium (found 2026-12-13), **fix after R0** | Auto-resolve can close heartbeat alerts after the laptop sleeps. The K15 pause is timed from the API process start, and a process that sleeps keeps its start time. Seen at 11:03:47 UTC on 2026-12-13, after the laptop had slept from 05:09: the heartbeat alerts of Hashim-Laptop and InfraServer04 (not confirmed for 6 h) were closed although both servers were still offline. New alerts followed 22 s later and new incidents at 11:05. The `pnpm dev` restart at 20:23 UTC on 12 Dec closed nothing, so restarts are covered. Not a regression from the team-dev merge: both functions are unchanged since the K15 fix (`d1b35f1`). Planned fix: time the pause from the rule engine's last successful check, not from process start. | `rule-engine.service.ts` `autoResolveClearedAlerts` |
| K20 | **Fixed (2026-12-14, R1, `0899153`)** | Was: the live assistant didn't check for an empty model answer. gpt-oss-120b spends part of its completion tokens on reasoning; if reasoning uses all of them, `message.content` is empty. Seen in the assistant evaluation's dry run at a 2048-token cap: 2 of 46 C2 answers came back empty (`eval_rag/results/dev-C2-20261213T193146Z`). Now an empty answer or the `length` finish reason gives the retrieval-only answer with a notice (D35), with a cap of 4096. | `apps/ai-service/assistant/llm.py` |
| K21 | **Fixed (2026-12-14, R1)** | Fix: the live `GROQ_API_KEY` is now key F, used only by the live assistant; the evaluation uses keys A–E (owner, 2026-12-14). A rate limit is retried once when Groq's `retry-after` wait still leaves 5 s of the 20 s for the answer (`assistant/llm.py`, D35). Was: since R1, a rate-limited question got the retrieval-only answer at once: the Groq SDK's own retries are off, and `assistant/llm.py` doesn't retry a rate limit (D35). Before R1 the SDK waited and retried instead. On the free tier one question uses about 3,300 tokens, and Groq also reserves the 4096-token cap when it checks the limit. Seen in the R1 regression check: 63 of 84 answers were the fallback. The main cause was that the live `GROQ_API_KEY` is the same key as evaluation key A, whose daily allowance the R0 runs had mostly used (a 2-second pace also hit the per-minute limit). Possible fixes: a live key of its own; one retry when Groq's `retry-after` fits in the 20 s budget. | `apps/ai-service/.env`, `assistant/llm.py` `GroqProvider` |
| K22 | Low (found 2026-12-14), backlog | Unusual-access business hours are evaluated in UTC (`event.createdAt.getUTCHours()` against `businessHourStartUTC`/`EndUTC`); they should use the organization's timezone (Asia/Karachi). The draft runbook says "in UTC" until this changes. | `rule-engine.service.ts` `evaluateUnusualAccessRule` |
| K23 | Low (2026-12-17), backlog | Training and the Stage 2 snapshot scripts read every organization's metrics through `TRAIN_DATABASE_URL` (D44), which for now has to be the owner role: the restricted role sees no metrics without an organization. The code makes every session read-only. A dedicated role with only SELECT on `Metric` and `Server` (plus BYPASSRLS, or a read policy of its own) would remove the owner from training. It is a database change: Neon backup branch, tested on a branch, owner approval. | `data_pipeline.get_connection` |

## Stage 2 M1 dry run (2026-12-05, InfraServer01)

| Check | Result |
|---|---|
| Script copied intact | sha256 `dcf94c22…` matches commit `d026832` |
| VM | hostname `server1`, Python 3.12.3, stress-ng 0.17.06, 10.4 GiB free disk, loopback present |
| Env guard | `--server InfraServer02` with `.env.server1` → `REFUSED`, exit 2 |
| Clock (VM → API at the VMware host address, port 3001) | API − VM = −0.915 s ± 0.002 s over 3 measurements, RTT 2.5 ms |
| Label | 1 dry-run row written; passes `inject_faults.py validate` |
| `Metric.timestamp` − API time (`clock_check.py`) | +0.231 / +0.233 / +0.236 s on all 3 servers, about one DB round trip (224 ms). Verdict OK, no correction needed |
| Memory on VM1 | 1,915 MiB total, 714 MiB available: memory and memory_ramp **high** (30 % = 575 MiB) would be refused by the 200 MiB floor. Resolved: memory sizes lowered (below) |

### VM2 and VM3 dry runs (2026-12-05)
| Check | VM2 (InfraServer02) | VM3 (InfraServer03) |
|---|---|---|
| Script | sha256 `dcf94c22…`, same as VM1 | same |
| VM | `server2`, Python 3.12.3, stress-ng 0.17.06, 5.0 GiB free disk, loopback present | `server3`, same versions, 10.7 GiB free disk, loopback present |
| Memory | 2,920 MiB total, 1,576 MiB available | 1,915 MiB total, 524 MiB available at first. 20 % (383 MiB) would still have been refused. After the owner freed memory, the owner reported 767 MiB available (184 MiB above the floor at 20 %) |
| Clock API − VM | −0.689 s ± 0.002 s, RTT 2.0–2.3 ms | −1.049 s ± 0.002 s, RTT 2.1 ms |
| Label | dry-run row, `status: completed`, `dry_run: true` | same |
| `clock_check.py` (laptop) | Metric − API +0.23 to +0.27 s, verdict OK | +0.22 to +0.24 s, verdict OK |

### Dev schedule ready (2026-12-06)
- **Catalogue updated** (decisions a and b): memory and memory_ramp are now 10 % / 20 % of RAM. Combined high is now CPU 70 % + memory 15 % + network 10 MB/s (before, it was a copy of low). Commit `df6fdb4`.
- **Fix:** `plan` now writes schedules with LF line endings. On Windows it wrote CRLF, so the `schedule_sha256` recorded on the VMs would not have matched the committed file. Commit `bbca87a`.
- **Tests:** 61 passed (`python -m unittest discover -s tests`), and `ruff check .` reports all checks passed.
- **Schedule:** `eval/schedules/dev-s42-p1of2.json` and `dev-s42-p2of2.json` together hold 42 slots, 14 per VM, with no VM stressed twice in a row. First generated for 2026-12-06 (commit `55c69c8`).
  - **2026-12-07: re-timed.** Session 1 wasn't started in time, so none of the 12-06 slots ran.
  - **New times:** part 1 runs 2026-12-07 17:00–22:15 UTC (22:00–03:15 PKT), and part 2 runs 2026-12-08 05:00–10:15 UTC (10:00–15:15 PKT).
  - **Same events:** seed 42, and the events and their order are identical. Only the slot times changed.
  - **Hashes:** sha256 `39fb1c5f…` (part 1) and `7fe8ecd8…` (part 2). Script sha256 `5c5027e7…`.
- **2026-12-07, session 1 running** (owner report).
  - VM1 started late, so `dev-s42-001` (network high, 17:00 UTC) was skipped with no label.
  - VM2 completed `dev-s42-002` (memory low, 255 s, label written). VM3 was waiting for its first slot.
- **Part 2 moved to start right after part 1:** 2026-12-07 22:30 UTC → 2026-12-08 04:00 UTC, 22 slots.
  - New `plan --extra` option, commit `41ff280`. It repeats `dev-s42-001` unchanged at the end (03:45 UTC, marked `"rescheduled": true`), so no VM is stressed twice in a row.
  - The other 21 events are identical to the previous part 2. sha256 `e24d1860…`.
- **Script on the VMs stays `5c5027e7…` for both parts.** `run` is unchanged since then; only `plan` changed (sha256 `e7c889cd…`).
  - The script must not be replaced while `run` is active. It re-reads its own file for each label's `script_sha256`, and it starts its load workers from that file.
- **Part 2 is started early in a second tmux session with its own `--workdir ~/infrasentinel-eval/dev2`**, so its logs, labels and temp files stay separate from part 1's.

### Dev parts 1 and 2 results (2026-12-07/08)
- **Labels:** `eval/labels/dev.jsonl` holds 24 rows, and `validate` reports 0 errors. The raw files and run logs from the VMs are in `eval/labels/raw-2026-12-07/`.
- **Script and clock:** every row has script `5c5027e7…`, the right schedule hash, and clock bounds ≤ 4 ms.
- **Coverage:** checked against the Metric table (read-only). All 24 events have complete metrics for the event plus 200 s (no gap over 30 s), and the load shows in the metrics for all 22 faults.
- **API outages** (metric gaps on all 3 VMs at once):
  - Dec 7 16:49–16:52, 17:29–17:47 and 22:15 (0.5 min);
  - from about Dec 8 03:41 until it was restarted at 04:11.
- **18 events have no label:**
  - **001, 003, 004:** late start, and the API was down (the run refused).
  - **VM1's whole part 2** (024, 026, 028, 031, 036, 039, 041) never ran. Its dev2 log stops after the first clock reading, with no START, SKIP or REFUSED line, because refusals and crashes were printed only to the terminal. The cause can't be recovered.
  - **VM3's 025, 030, 033, 035, 037 and 040.** VM3 froze 2.5 min into `025` (disk high, 23:15 UTC).
  - **VM2's 038 and 042.** VM2 froze 2 s into `038` (disk high, 02:30 UTC).
- **Cause of the freezes (confirmed by the owner from VM3's `vmware.log`):** the host disk ran out of space.
  - The log shows "not enough space on the disk … failed to grow disk", followed by an error message box (`Msg_Post`). VMware paused the VM.
  - The disk worker emptied its file every 512 MB, so every disk-high event kept writing to fresh blocks, and the growable virtual disks kept growing.
  - The guest journals show no OOM or I/O errors. Memory was flat at about 43 %, so the memory sizes stay as they are.
  - The VMs live under OneDrive (`Documents\Virtual Machines`). Host free space afterwards: C: 21.5 GB, D: 10 GB.
- **Load without a label:** VM3 23:15:00–23:17:35 (`025` ran, no label) and VM2 from 02:30:00 (`038`). M3 must not treat these periods as normal.
- **Later decision:** the benign events last only 2–11 s.

### Dev part 3 make-up (prepared 2026-12-08)
- **Fixes, 70 tests passing and `ruff check .` clean:**
  - refusals, crashes and SIGTERM/SIGHUP now go to the run log (`0eb1d4b`);
  - the disk fault overwrites one 512 MB file in place (`bcbd801`);
  - new `plan --only/--last/--name` option (`68fe9ca`);
  - the M3 missing-data rules and `dev_unlabelled_load.json` (`dd2fafe`).
- **Schedule:** `eval/schedules/dev-s42-p3.json` runs 2026-12-08 17:20–21:50 UTC (22:20–02:50 PKT).
  - It holds the 18 unlabelled events with their original ids, marked `rescheduled`.
  - No VM is stressed twice in a row, and the disk-high events (039, 025, 038) are last.
  - sha256 `c1acd999…`. The script on the VMs must be `c71fcd8f…`.

### Dev part 3 results (2026-12-08)
- **All 18 events completed** (VM1 8, VM2 3, VM3 7). The run logs have no SKIP, REFUSED, CRASHED, failed, timeout or aborted lines.
- **Labels:** added to `eval/labels/dev.jsonl` (`598e4da`). It now holds 42 rows, and `validate` reports 0 errors. The raw files and run logs are in `eval/labels/raw-2026-12-08-p3/`.
  - Every part 3 row has script `c71fcd8f…` and schedule `c1acd999…`.
  - Clock offsets API − VM were −1.45 s (VM1), −0.61 s (VM2) and −0.55 s (VM3). They moved by ≤ 15 ms from start to end. Before the restart they were +6.05 s; each label stores its own offset.
- **Coverage (Metric table, read-only):** all 18 events have complete metrics for the event plus 200 s (largest gap 17 s), and the load shows for all 15 faults.
- **The disk-high events no longer freeze the VMs.**
  - 039 (VM1), 025 (VM3) and 038 (VM2) ran their full 198–287 s at about 40 MB/s, and each ended with `completed`.
  - The largest metric gap during each event and the 200 s after it was 12–14 s, and all 3 VMs kept reporting afterwards.
  - The owner reported 6 GB free on the laptop's C: drive during the disk-high slots, below the 15 GB guideline. The in-place file limits each disk event to about 512 MB of growth.
- **Short gaps outside any event window:** VM1 18:09:59–18:10:29 (30 s), VM3 18:09:48–18:10:20 (32 s) and 20:30:03–20:30:46 (44 s). M3 treats them as no-data.
- **End clock check:** VM2 showed "not paired", but its 21:47:11 metric row exists. The check read the heartbeat before that push's metric insert had committed, so it was a timing race, not lost data.

### Dev fault set complete (2026-12-08)
- **42 labelled events:** 36 faults and 6 benign-busy, 14 per VM. Every VM × fault type × intensity cell (3 × 6 × 2) appears exactly once, and every event is `completed` with complete coverage.
  - Decision 1 says 30 faults (5 types). The catalogue has 6 types, including `memory_ramp`, so there are 36.
- **No normal periods have been recorded yet.** There are 0 of the 24 h per VM, because `inject_faults.py normal` has not been run.
- **Covered time after T0 outside fault windows (+10 min):** VM1 28.8 h, VM2 27.5 h, VM3 24.2 h, up to Dec 8 21:53 UTC.
  - It isn't labelled `normal` and includes setup, dry runs and owner activity on the VMs. Under the protocol it doesn't count toward the target.

### Normal run, M2 and the benign redo part (2026-12-09)
- **Normal run (owner report).** One 24 h `normal` run started on all 3 VMs at about 2026-12-08 22:42 UTC. The API runs from the build, and the start clock check is recorded in `clock_checks.jsonl`.
- **Owner decisions (2026-12-09):**
  - M2 also leaves out benign and normal labels;
  - D25 is approved;
  - the benign copy stays unthrottled;
  - Windows Update is paused for a week, so no automatic restart can interrupt a session.
- **M2** (D24): `preprocess.py` now leaves out every label period and the unlabelled load, each with a 10-minute buffer, in addition to list A.
  - 5 new tests in `TestLabelExclusions`, including that no training or validation window overlaps any label.
  - Nothing was retrained or written to `artifacts/`.
- **Benign redo** (D25):
  - benign tasks repeat for their planned duration, overwriting their files in place;
  - new `plan --redo-benign`;
  - schedule `dev-s42-b1.json` covers 2026-12-10 05:00–06:30 UTC (10:00–11:30 PKT), sha256 `e8b591f3…`. It was first generated for 23:30 UTC Dec 9, then re-timed so the owner is present; the events are unchanged;
  - script sha256 `8d4da11b…`.
- **Tests:** 78 passed (`python -m unittest discover -s tests`), and `ruff check .` reports all checks passed.

### Dev normal period and benign part b1 results (2026-12-10)
- **Labels:** 3 normal rows (one 24.0 h period per VM, `completed`) and 6 benign rows (`dev-s42-b1-01`…`06`, all `completed`, exit 0, each with `supersedes`) were added to `dev.jsonl`, which now has 51 rows. `validate` reports 0 errors.
  - The raw files are in `eval/labels/raw-2026-12-09-normal/` and `raw-2026-12-10-b1/`. Four clock checks were recorded: normal start and end, b1 start and end. All are "no correction needed".
  - The normal rows carry script sha256 `c71fcd8f…`, which is the committed `68fe9ca` version (the part 3 script). Their `schedule_sha256` is empty by design: `normal` uses the schedule only for its overlap check.
  - The b1 rows carry script `8d4da11b…` and schedule `e8b591f3…`, both matching the commits.
- **Normal coverage** (gaps > 30 s don't count, M3 rule 5):

  | VM | Normal period (UTC) | Covered | Gaps > 30 s |
  |---|---|---|---|
  | VM1 | 12-08 22:41:58 → 12-09 22:42:02 | 23.91 h | 6, max 94 s |
  | VM2 | 12-08 22:42:43 → 12-09 22:42:47 | 23.91 h | 5, max 94 s |
  | VM3 | 12-08 22:43:17 → 12-09 22:43:21 | 23.87 h | 9, max 92 s |

  - The larger gaps happen on all 3 VMs at the same moments: 12-08 22:54–22:59, 12-09 15:31, 18:54 and 21:05. That points to the API, laptop or network side, not the agents. The cause was not found.
  - The labelled normal time alone is 5–8 min short of 24 h. Benign-busy time also counts as normal (decision 1b). The 2 b1 events per VM add 0.13–0.14 h, which brings each VM to about 24.0 h.
- **Background activity inside the normal period:** short CPU bursts (≤ about 80 s, up to 98 %) and disk writes appear on all VMs around 12-09 01:00 and 01:51–01:58 UTC, plus a few single readings later.
  - **Likely cause: Ubuntu's daily automatic updates.** The VM1 journal (VM clocks are in PKT, UTC+5) shows `apt-daily-upgrade.service` (unattended-upgrades) finishing at 06:52:49 PKT, which is 01:52:49 UTC. It "consumed 1min 25.756s CPU time, 538.4M memory peak". That matches VM1's burst at 01:51:28–01:52:50 UTC.
  - The same timer probably explains the bursts on VM2 and VM3 around 01:53–01:58 UTC, and `apt-daily.service` may explain the 01:00 UTC ones. Only VM1's 01:51 burst was checked against the journal.
  - These readings stay labelled normal. They are real background activity on a production-like server and may show up as false alarms in M5.
- **No NTP on the VMs:** the same journal shows `systemd-timesyncd` timing out on `ntp.ubuntu.com`. The VM clocks are therefore not synced, which likely explains the API − VM drift below. The labels are unaffected.
- **Benign b1 coverage** ([start, end + 200 s]): all 6 windows are complete, with a max gap of 13–30 s. Each shows the expected load:
  - compile and archive raise CPU from under 1 % to about 50 %;
  - copy runs at about 18–20 % CPU, with disk read and write around 220–250 MB/s.
- **Clock offsets:** API − VM moved from about −1.4 s at the normal start to about +2.9 s by its end (VM clocks drift). Each label measures the offset at both ends, so the labels stay in API time.
- **Tests:** 78 passed. M2 label exclusions now cover 17 (VM1) and 18 (VM2, VM3) ranges, about 31 h per server.

### M3 evaluation harness (2026-12-10)
- **Built and tested on synthetic data only.** It has not been run on the real dev data; that is M5.
- **M3a** (`f8fda66`): `inference.model_input` and `inference.window_error` were moved out of `score_server` unchanged.
  - The golden test and all old tests pass.
  - The 3 frozen models give bit-identical errors before and after (200/200 random windows each, read-only).
  - `eval/evaluate.py` takes a hashed metric snapshot (local, git-ignored) and replays every reading exactly as live scoring would.
- **M3b** (`c3def14`): `eval/scoring.py` applies M3 rules 1–8 and produces recall, delay and false alarms, with Wilson and exact Poisson 95 % intervals. It also runs the decision-2 grid and lock criteria.
- **Live checks** (`ca0b82f`): the main result simulates the 30 s rule-engine checks, with k = consecutive checks and open-alert suppression. Covered time is scorable time only (D26). It matches `score_server` check by check.
- **M3c:** the `snapshot` and `run` commands, and the report (`report.json` and `report.md`) with input, model and code hashes, assumptions and known limitations.
  - Validation errors reproduce each frozen model's stored P95 exactly, from `prepared/val_sequences.npy` (602–744 windows per server). The top-level `val_sequences.npy` files are older and do not match.
  - A rerun gives a byte-identical report, and a changed one is refused. The `--final` lock allows one test run.
- **Tests:** 124 pass (`python -m unittest discover -s tests`), and `ruff check .` passes. Mutation checks confirmed the replay and live-check tests catch a wrong gap rule, stale limit, fetch limit and tick time.

### M4 baselines (2026-12-10)
- **Built and tested on synthetic data only.** Nothing has run on the real dev data; that is M5. See D27.
- **Static rules approved.** A read-only query listed the organization's `METRIC_THRESHOLD` rules. The owner deleted "process count > 400" and raised load from > 1.0 to > 4.0 in the UI. A second read-only query confirmed the 5 approved rules, now in `eval/static_rules.json`. Load > 1.0 had been above its threshold in 29–47 % of normal training readings on these 2-vCPU VMs.
- **z-score** (`7611437`): built from each frozen model's own training rows.
  - On the three real models (read-only): 19263, 19787 and 18745 rows, matching `prepared/meta.json`; identical live and prepared scaler. The artifacts folder was unchanged afterwards (hash compared).
  - Every training std is above the variant-(b) minimum, so the two variants agree on these models.
- **Static rules** (`aa8cfaf`): a simulation of `evaluateMetricRule`, checked against a line-by-line copy of the live loop on random data with gaps and nulls.
- **Harness integration:** the z-scores are computed in the same replay as the LSTM. The rules are scored on the LSTM's checks, and the report has a "Baselines" section: a comparison table, z-score grids per variant, the training std table, and the static rules with a per-rule breakdown.
  - The snapshot step refuses unless the live rules equal the approved file, and the run refuses a snapshot with other rules.
  - Known answers on synthetic data: an injected CPU fault is caught by the rule set 60 s after it starts (memory > 90 % for 60 s), and by the CPU rule alone after 120 s (100 s, then the next 30 s check). An event with no load is not caught.
- **Tests:** 173 pass, and `ruff check .` passes.

### Dev snapshot and real-alert cross-check (2026-12-10)
- **Snapshot:** `eval/snapshots/dev-20261210T070000.csv`, 56312 rows, 2026-12-05 18:56 → 2026-12-10 07:00 UTC, sha256 `5e38c397…69e74fe`, taken with the 5 approved rules. The owner backed it up to `C:\InfraSentinel-backup` and Google Drive (hash verified), along with the alert file `dev-20261210T070000-alerts.json` (sha256 `4367ecbb…faab60d`).
- **Cross-check verdict: match** (`eval/results/dev-20261210T070000-alert-check/`; CPU, memory, disk and process > 360 rules).
  - Both real alerts of the period (VM2 CPU, VM3 process count) are explained by the simulation: same rule, server, threshold and check.
  - The simulation started firing 8 times: 2 raised those alerts, and 6 were blocked by alerts still OPEN, as the live code does (K13). Memory and disk fired neither live nor in the simulation.
  - The evidence is thin, because stale open alerts blocked most new ones.
- **Check timing:** one alert was created 25 s after its check started, the other 3 s after. A live check runs its queries one after another and can read the data up to ~25 s late, so live and simulated alerts can differ by one check. This is now a known limitation in the report.
- **Stale incidents resolved (done):** the owner resolved all open incidents and alerts in the UI on 2026-12-10 at about 17:15 UTC (22:15 PKT), including the 4 stale ones (`eb5fd9fa`, `e1e4b7c0`, `4a915d75`, `ca9869b7`). That was after the dev snapshot and the alert file were saved. The dev evaluation reads only the saved snapshot, and the cross-check reuses the saved alert file, so neither result changes. Old alerts can no longer block new ones during the test period.

### Dev evaluation results and diagnosis (2026-12-10/11)
- **First dev report** (`eval/results/dev-dev-20261210T070000/`, reproduced byte for byte on a clean tree): no detector meets all lock criteria.
  - LSTM at the live setting P95 × 1, k = 1: recall 80.6 %, 7.04 false alarms per server-day.
  - LSTM candidate P99 × 1.5, k = 1: recall 47.2 %, 0.34 per server-day, median delay 60 s.
  - z-score candidate P95 × 1, k = 3: recall 72.2 %, 0.67 per server-day.
  - Static rules: recall 8.3 %, 0 false alarms.
- **Read-only diagnosis** (`eval/analysis/DEV_DIAGNOSIS.md`, scripts and output saved):
  - The LSTM's false alarms are disk-I/O bursts on idle VMs and benign tasks, not drift.
  - The VMs are much quieter than in training but stay inside its range.
  - Memory faults lift memory into ordinary training levels, so the LSTM misses them.
  - The 50-epoch cap stopped training while validation loss was still falling.
  - The z-score was already alarming before 14 of its 26 "detections".
- **Report revision r2** (`eval/results/dev-dev-20261210T070000-r2/`): adds "alert already open at the fault start" for every detector, and recall counted both ways. It was added after the first run, with the reason, and is not a lock criterion.
  - LSTM live: 80.6 % → 77.8 % without such faults.
  - LSTM candidate: 47.2 % → 47.2 %.
  - z-score candidate: 72.2 % → 33.3 %.

### Settings locked on dev (2026-12-11)
- **Locked (D29, `eval/locked_settings.json`):** LSTM P99 × 1.5, k = 1; z-score (both variants) P95 × 1, k = 3; static rules as approved. These are the decision-2 candidates; nothing was re-tuned.
- **On dev, no detector met all three lock criteria.**
- **Enforced in code:** the final test run refuses any other setting.
- **Evaluation status:** no test result yet. The sealed test (a new fault round on fresh data, the frozen models, these settings) is planned after the presentation on 2026-12-14.

### Candidate live model checked, live model kept (2026-12-11)
- **Decision (D31):** the live LSTM in `artifacts/` stays. The candidate retrained on recent quiet data raised more alerts on fresh data (6 vs 5 in the quiet night and admin session) and caught the same demo faults, so the rule fixed in advance says keep the live model.
- **Live model on fresh data (P95 × 1, k = 1):**
  - Quiet night (three VMs, about 8.4 h each): 3 alerts.
  - Admin session: alerts on VM1 and VM2 (SSH login and commands look unusual to it).
  - Demo faults on VM1: network alert after 14 s, CPU after 28 s (the static High CPU rule also fired), combined after 26 s.
- **Auto-resolve (D30) verified live:**
  - The InfraServer01–03 heartbeat alerts and incidents resolved by themselves at 20:33 UTC, about 10 minutes after the agents came back.
  - Every LSTM and CPU alert since then resolved about 10 minutes after its condition cleared.
  - Offline servers (Hashim-Laptop, InfraServer04) correctly stay open.
- **Demo advice:**
  - Run network, CPU and combined faults.
  - Start each scenario at least 12 minutes after the previous one ended, so its alert has auto-resolved.
  - Do SSH/admin work well before showing a scenario, because it can raise its own LSTM alert.
  - Demo scripts on VM1 (owner, 2026-12-11): `~/demo-network.sh`, `~/demo-cpu.sh`, `~/demo-combined.sh` (optional length in seconds, default 240; each prints its UTC start and end, Ctrl+C stops it cleanly).

### Assistant and UI ready for the presentation (2026-12-11)
- **Assistant fixes:**
  - It works again (K14).
  - It answers with each incident's current status (K5).
  - Sources found by recency or open status are labelled "(recent or open)" instead of a made-up relevance.
  - If the ai-service or Groq fails, the user sees one clear "unavailable, try again in a minute" message (503).
  - Answers are plain text: the number of matching incidents, then up to 10 bullets with server, date and time (UTC), rule and status.
- **Retrieval (D15):** the 5 most similar incidents plus all unresolved ones (up to 10) and every incident from the last 24 hours (up to 20).
- **Demo questions checked against the database** (real pipeline, 2026-12-11 ~14:00 UTC). With the old retrieval only 2 of 6 were right; now all are:

  | Question | Database | Answer |
  |---|---|---|
  | What happened on InfraServer01 this morning? | 5 incidents | all 5 |
  | Which incidents are still open right now? | 3 | all 3 |
  | Was there a high CPU problem today, and is it resolved? | 1, resolved | correct |
  | Summarize the LSTM anomaly detections from today. | 8 | "8", all listed |
  | Which servers are not sending heartbeats right now? | Hashim-Laptop, InfraServer04 | both, nothing else |
  | Have there been any SSH brute-force attacks? | 2 | both |

  "What happened on InfraServer01 in the last hour?" was also right. These questions are chips on the Assistant page.
- **Web UI:**
  - `/` opens the dashboard (replaced on 2026-12-12 by a public home page).
  - One navigation bar on every signed-in page (replaced on 2026-12-11 by a sidebar).
  - Incidents show alert details in plain words (raw JSON still available) and an "Auto-resolved" badge.
  - The dashboard's recent alerts show status and date.
- **Demo advice:** start the API and the VMs at least 20 minutes before the demo and leave them running. Auto-resolve is paused for 10 minutes after the API starts (K15), and the LSTM can alert soon after a VM's metrics come back from a gap (seen at 13:57).

### UI/UX upgrade for the presentation (2026-12-11/12)
Frontend only: the same API calls, and no backend change. Each area was checked visually by the owner before its commit.
- **Look:** Inter font, slate/indigo/cyan palette, white rounded cards, lucide icons, one set of status and severity badges (`components/ui/badges.tsx`), empty states and loading placeholders (`components/ui/states.tsx`). The Next.js dev icon is hidden.
- **Layout:** a sidebar with a slim top bar (email, role, Log out). The ☰ button hides the sidebar, and the page links then move into the top bar. On small screens the sidebar slides in over the page.
- **Dashboard:** 4 equal clickable cards (Servers Online → Servers, Open Incidents → Incidents on the Open tab, Active Rules → Rules, Servers Offline → Servers filtered to offline). An Open Alerts list (from `GET /incidents`) where each row opens its incident, expanded and highlighted. Everything refreshes every 15 s.
- **Other signed-in pages:** Incidents, Servers, server detail (LSTM panel with error vs threshold, latest values, recoloured charts), Rules (presets inside the form, on/off switch), Assistant (chat bubbles, sources with badges) and Settings (account card) restyled.
- **Sign-in pages:** login, signup and accept-invite share one branded layout. Its side panel follows the theme (light indigo/cyan in light, the app's dark surface in dark).
- **Public pages (replaced on 2026-12-12, see the next bullet):** a home page at `/`, About and Contact.
- **One-page home site (2026-12-12):** `/` is now a product landing page: an animated hero (grid, drifting glows, server nodes linked to a central sentinel with moving data pulses; CSS and inline SVG, works offline), the problem, 8 features, how it works (4 steps and the tech stack), a 3-tab product preview labelled "Illustration, not live data", a short About (team, supervisor) and Contact. The header links scroll smoothly to each section, sections fade in, and everything stands still when the system asks for reduced motion. No new libraries. `/about` (goals, architecture, team) and `/contact` (channels, topics, department) are fuller pages in the same style. Team and contact details live in one file, `lib/site-content.ts`.
- **Evaluation numbers not shown publicly:** an evaluation section was built from the numbers in this file and then removed by owner decision, so the public site shows no development-set results. The numbers stay in this document.
- **Light and dark theme (2026-12-12):** a sun/moon switch in the app's top bar, on the sign-in pages and in the public header; light is the default, and the choice is saved in the browser (`theme` in localStorage). A small script in `layout.tsx` applies a saved dark theme before the first paint. `globals.css` redefines Tailwind's colour variables under `.dark` (slate flipped, pale tints see-through, dark text shades lightened, plus a few direct overrides), so the page files did not need dark variants. Every area, including the sidebar (white in light, dark in dark since 2026-12-12), follows the theme.
- **Alert bell (2026-12-12):** in the top bar. The red number counts open alerts newer than the user's last "Mark all as seen" (saved in the browser, per user, as the newest alert's own time). The dropdown lists the newest 8 open alerts (rule, server, time, severity); clicking one opens its incident. It reuses `GET /incidents` and refreshes every 15 s. The Incidents page now also opens a linked incident when the link is clicked from the Incidents page itself.
- **Checks:** `eslint`, `tsc --noEmit` and `next build` passed after every commit; every page returned 200 from the dev server. The owner checked each commit visually, in both themes from the theme commit on.
- **Running the demo from production builds:** `pnpm --filter api build`, then `pnpm --filter api start:prod`. Start the ai-service with uvicorn on the port that the API's local `AI_SERVICE_URL` points to (8000 by default). Then run `pnpm --filter web build` and `pnpm --filter web start`.

### Email verification and forgot password (2026-12-12)
Owner decision, before the presentation. Design and reasons: D32 in TECHNICAL_DECISIONS.md.
- **Database:** migration `20261212190000_add_email_verification_and_password_reset` (applied to Neon on 2026-12-12 with owner approval, after a Neon backup branch). It adds `User.emailVerifiedAt`, `User.passwordChangedAt` and an `EmailToken` table. Every account that existed then was marked verified (11 users, 0 left unverified), so nobody was locked out.
- **Email:** `MailService` (nodemailer) sends through SMTP, for example Gmail with an App Password (`SMTP_*`, `MAIL_FROM` in the API's `.env`). Without SMTP settings it writes the email, link included, to the API log instead.
- **API:** `POST /auth/verify-email`, `/auth/resend-verification`, `/auth/forgot-password`, `/auth/reset-password`. Resend and forgot give the same answer whether or not the account exists.
- **Rules:**
  - Verification links last 24 hours and reset links 30 minutes. Each works once, only the newest link of a kind works, and at most one link a minute is sent per account.
  - Only a SHA-256 hash of each link token is stored.
  - Invited members and anyone who resets a password count as verified.
  - A reset signs out older sessions and emails a "password changed" notice.
  - Events `AUTH_EMAIL_VERIFIED`, `PASSWORD_RESET_REQUESTED` and `PASSWORD_RESET_COMPLETED` are recorded.
- **Switch:** `EMAIL_VERIFICATION_REQUIRED=false` (the default) lets signup sign in straight away, so a demo works even if the network blocks SMTP. Forgot password works either way.
- **Web:** pages `/check-email`, `/verify-email`, `/forgot-password` and `/reset-password` use the shared sign-in layout.
  - The sign-in page has a "Forgot password?" link and, when an unverified account is refused, a "Resend verification email" button (60 s wait between sends).
  - After a reset it shows a "password changed" note.
  - Settings has "Email me a reset link".
  - Invitation links now use `WEB_URL`.
- **Tests:**
  - API auth tests: 21, up from 4 (signup with the switch on and off, the unverified sign-in refusal, link expiry, purpose and single use including two requests at once, the reset flow, the one-a-minute limit, and sessions signed out after a reset).
  - Mail tests: 3. Web client tests: 8, up from 5.
  - Mutation checks: removing the unverified check, the reset sign-out or the single-use condition each makes a test fail.
  - `eslint`, `tsc` and `next build` pass.
- **End-to-end test with real Gmail (owner, 2026-12-12):** SMTP through Gmail with an App Password, after rotating the JWT secrets in the API's local `.env`.
  - Forgot password: the email arrived and the new password worked.
  - Opening the same reset link again: shown as invalid or expired.
  - Settings "Email me a reset link": the email arrived.
  - Sign-up verification (switch on) with a `+test1` alias: clicking the emailed link landed on the dashboard, signed in.
  - Signing in to an unverified `+test2` alias: showed "verify your email" with a resend button.
  - These two test accounts (and their organizations) remain in the database.
- **Email domain check (skipped, owner decision, 2026-12-12):** no Gmail-only or domain rule at signup. Verification already stops fake accounts from being activated, and a Gmail-only rule would block company addresses, which are the target customers.
- **Note found while migrating:** the Neon database also has migration `20261006090000_add_rule_deleted_at` (`Rule.deletedAt`), applied from teammate commit `aaa41f6` on `team-dev`, which `develop` does not have yet. It is harmless to `develop`'s code; the history lines up again when `team-dev` is merged.

### Row-level security for tenant isolation (2026-12-12)
Owner decision: RLS live on the real database before the presentation. Design and reasons: D33. Rollback: [RLS_ROLLBACK.md](RLS_ROLLBACK.md).

- **Baseline audit first:** every database query in the API, ai-service, RAG and evaluation tools was checked for an organization filter.
  - One real gap: a rule could be moved to another organization through `PATCH /rules/:id`, because the body wasn't validated. Fixed with `UpdateRuleDto` and tests (K18).
  - The other findings are listed under K1 and K2, or are trusted by design (D7).
- **Cross-tenant suite** (`pnpm --filter api test:cross-tenant`, Neon test branch only; it refuses the main host):
  - **What it covers:** two organizations, signed up through the API. Org A tries to read and change org B's servers, metrics, rules, alerts, incidents, members, invitations and assistant data through every endpoint.
  - **API tests:** 16. **Database policy tests:** 8, raw SQL as the restricted role:
    - with no organization set, every table looks empty;
    - writes into another organization are refused;
    - RLS can't be switched off by that role;
    - the setting ends with its transaction.
  - **ai-service:** 3 assistant isolation tests.
  - **Mutation checks:** removing an organization filter makes the suite fail.
- **Order of work:**
  1. Baseline on the branch before RLS: 16/16 API and 3/3 assistant.
  2. Migrations `20261212200000_add_tenant_and_link_indexes` (8 indexes) and `20261212200100_enable_row_level_security`, on the branch first.
  3. As the owner with RLS installed: 16/16, which proves the rollback path.
  4. As the restricted role: 16/16 + 8/8 + 3/3.
  5. API unit tests: 55/55.
- **Speed:**

  | Page | Owner (median) | RLS (median) | RLS slowest of 7 rounds |
  |---|---|---|---|
  | Dashboard | 2.09 s | 2.74 s | 3.37 s |
  | Incidents | 0.86 s | 1.56 s | 2.09 s |
  | Server detail | 1.98 s | 2.67 s | 3.04 s |
  | Servers | 0.43 s | 1.10 s | 1.27 s |
  | Assistant (1 question) | 3.67 s | 4.57 s | 5.06 s |

  - Measured on the branch with the demo organization's data (5 servers, about 200k metrics, 110 incidents), from the laptop.
  - Database time is unchanged; the difference is network round trips.
  - Rolled back to the owner, the cross-tenant suite took 46 s, the same as before RLS. With the organization setting on every query it took 67 s.
- **Owner click-through on the branch:** all pages worked and showed the owner's data. Speed felt acceptable (about 2.9–3.5 s).
- **Main (2026-12-12, owner approval, after the Neon backup branch `backup-before-rls`):**
  - **Migrations:** `migrate deploy` applied both; `migrate status` is up to date.
  - **Role and policies:** the role has no BYPASSRLS, isn't a superuser, is a member of nothing and owns no tables. RLS is on for 11 tables with the planned grants, and the 8 indexes are present.
  - **Switch:** the owner set the role's password and switched `DATABASE_URL`, `SYSTEM_DATABASE_URL` and `RAG_DATABASE_URL`. The API logs `Row-level security: ON`.
- **Read-only checks on main after the switch:**
  - The app connects as `infrasentinel_app`; the trusted connection as `neondb_owner`.
  - With no organization set, all 9 tenant tables count 0. `EmailToken`, `Event` and `_prisma_migrations`: permission denied.
  - With the demo organization set and no WHERE clause, every count matches the owner's count for that organization only (for example 1 of 13 organizations, 5 of 14 users, 6 of 10 invitations).
  - The next query on the same pool sees no setting and 0 servers.
  - The owner's browser check showed their data on the dashboard, server detail, incidents and assistant.
- **Lesson from the switch:** on the first restart both `DATABASE_URL` lines were active, and the last one (the owner) won, so the log said OFF. Only one line may be active; the rollback card warns about this.
- **Unchanged:** K1 (`apiKey` in the metrics response) and K2 (events without an organization reach every organization's rules). The rule engine runs on the trusted connection, so RLS doesn't change K2.

### develop merged into team-dev (2026-12-12)
`develop` (row-level security, email verification and password reset, Stage 2 evaluation, the UI upgrade) was merged into the team's branch `team-dev` (SIEM fixes, request validation, the integration tests and CI, `docs/sqa/`). Done in a separate checkout; `develop` was not changed. Merge commit `aa771ed`, test changes `39730de`.

- **Owner decisions:** where the two sides clashed, `develop` won.
  - **Web:** exactly `develop`'s app. team-dev's redesign stays in git history.
  - **Password reset:** `develop`'s design (EmailToken table). team-dev's version and its tests were removed.
  - **ML:** `develop`'s pipeline and threshold (P95 × 1.0, D20). team-dev's P99 change (DEF-54), its ML tests and its synthetic evaluation harness were removed; `docs/sqa/ML_VALIDATION.md` now says its numbers describe that earlier pipeline.
  - **Deleting a rule or a server keeps the history:** a rule gets `deletedAt` and is hidden and never evaluated; a server's alerts lose their server link but stay. The `deletedAt` column was already on the main database (migration `20261006090000_add_rule_deleted_at`), so the merge needs **no migration**.
- **Kept from team-dev, moved onto the tenant connection (RLS):** every database access in a signed-in request, including the rule soft-delete filters, the owner-role check (reads the caller's current role from the database) and server changes. The rule engine, agent ingestion and the event log stay on the trusted connection, as before (D33).
- **Fixed by team-dev's code:** K1, K2 and K12 (see known issues). Also:
  - request bodies validated for rule toggle, member role, incident status and server name;
  - rules must have the fields their type needs and a known event type;
  - a server is shown OFFLINE after 60 s without data;
  - an unknown agent key returns 401.
- **K12 and the evaluation (D27):** the live engine's "for N s" check changed, so the live engine no longer matches the Stage 2 simulator (engine v1). The dev evaluation is unaffected, because it reads saved data. **Owner decision (2026-12-12):** keep the fix live. After the presentation and before the sealed test, update the simulator and the real-alert cross-check to "engine v2" (the K12 fix, auto-resolve and the restart pause) and re-run the cross-check (DEVELOPMENT_PLAN.md).
- **Tests after the merge (separate checkout, 2026-12-12):**
  - API unit tests: 87/87.
  - API integration tests on a throwaway PGlite database: 351/351. Two anomaly tests needed their test server ONLINE, because `develop` skips offline servers; one test was added for that.
  - On the `rls-test` branch as the restricted role: cross-tenant and RLS policy suites 24/24, assistant isolation 3/3.
  - AI service pytest: 261 passed, 4 skipped (3 need the `rls-test` settings file; 1 needs the git-ignored `eval/frozen_models`), 2 expected failures (known defects DEF-25 and DEF-27 in the assistant).
  - Agent pytest: 28 passed, 3 expected failures (known defects). Web lint and build, API lint and build, ruff: pass.
- **Already failing on team-dev before the merge:** the route-policy unit test (fixed by listing `develop`'s auth routes with their reasons) and the report-only CI job "Dependency audit".
- **Follow-up (later, own commit):** sign out existing sessions after a password change. `develop` already refuses refresh tokens issued before `passwordChangedAt`; access tokens should get the same check.

### Main database emptied by the integration tests, and restored (2026-12-13/14)
- **What happened (DEF-55):** from about 23:37 UTC on 2026-12-13, running the API integration suite on the laptop truncated every table on the main database and refilled it with test data. `PrismaService` connects with `SYSTEM_DATABASE_URL`, which the test setup never set, so Prisma took it from `apps/api/.env` (main). The test "hang" seen earlier was this suite working over the network to main.
- **Recovery (owner):** Neon point-in-time restore of main to 23:00 UTC; Neon kept the emptied state as a backup branch. Checked read-only afterwards: every organization's users, servers, incidents, alerts and rules match the evaluation branch; the demo organization has 14,306 events (14,293 on the branch at 12:59 UTC). The agents had stopped at 19:30 UTC, so no metrics were lost.
- **Fix:** `d7acc3d` on `rag-r1`, copied to `develop` as `a8b803f` and pushed (CI green): tests never load `apps/api/.env`, every database variable must be local, `resetDatabase()` empties only a database holding the run's marker, and a host check runs before every test command. The AI service tests no longer load their `.env` either (`8c0c084`). Strict database rules are in CLAUDE.md.

### Assistant hardening, R1 (2026-12-14, branch `rag-r1`)
- **Commits:**
  - `0ba3064` pooled connections, one-statement retrieval (D34)
  - `0899153` timeout, token cap, retrieval-only fallback (D35; DEF-27, K20)
  - `8fb6056` untrusted evidence, plain declines (D36; DEF-25)
  - `1fff7b4` masking of emails and secrets (D36)
  - `7ec50bb` API: question length and rate limits, timeouts, reindex for owners and admins (DEF-26 in part)
  - `5f5f24d` batched reindex
  - `57022f3` one structured log line per question
  - `9152695` Assistant page shows the fallback notice and hides reindex from other roles
  - `884e14d` regression check adapted to the pooled retrieval, ground truth read-only
  - `25ad4bd` one retry on a Groq rate limit when the wait fits in the time limit (K21)
  - `be330b0` API: anomaly score calls time out after 5 s (DEF-26)
  - `9f5a6c0` regression result files git-ignored (they hold live data; the repo is public)
  - `c04d74e` evaluation harness refuses key F and any key equal to the live `GROQ_API_KEY`
  - `407adf2` prompt: OPEN and INVESTIGATING both count as open; only incidents inside the period asked about; live server status and heartbeats are not visible
- **Tests:** after `407adf2`, AI service 429 passed, 3 skipped. Before that: AI service 418 passed, 3 skipped (frozen-equivalence tests, by design), with the `rls-test` class run separately: 5/5 on the branch as the restricted role. API unit 93/93, API integration 364/364 (local PGlite), web type check and lint pass.
- **Measurements:**
  - Retrieval on the evaluation branch returned exactly the frozen copy's incidents, in order, for all 46 dev turns.
  - Retrieval median 0.66–0.98 s over three rounds of the 46 dev questions (connect plus three queries: 2.9 s). In the regression check on main: 0.74–0.77 s median.
  - About 3,100–3,600 tokens per answered question.
- **Regression check on main (2026-12-14, restricted role, read-only, 2 × 7 rounds of the 6 demo questions):** **inconclusive.** Only 21 of 84 answers came from the model; the rest were the fallback, because the live key is also evaluation key A and its daily token allowance was mostly used by the R0 runs (K21). Of the 21 model answers, the automatic checks passed for `lstm_today` 4/4, `high_cpu_today` 2/2, `ssh_bruteforce` 2/2, `server01_morning` 1/4, `open_now` 0/3 (the INVESTIGATING incident is left out) and `no_heartbeat` 0/6 (the agents and the API were off, so three servers still showed ONLINE, and the assistant only named servers with incidents instead of saying it can't see heartbeats). The result files hold live data and stay local (git-ignored).
- **Rerun with key F (2026-12-14 06:11–06:21 UTC, 3 rounds, 30 s pace, same read-only terms):** 18/18 model answers, 0 fallbacks. Automatic checks: `server01_morning` 3/3, `open_now` 2/3, `high_cpu_today` 3/3, `lstm_today` 3/3, `no_heartbeat` 0/3, `ssh_bruteforce` 3/3. Latency median / max: total 3.7 / 12.6 s, retrieval 1.1 / 3.2 s, model 2.1 / 11.0 s, embedding 12 / 28 ms. Owner: Q1, Q3, Q4, Q6 pass. Q2 to pass once the prompt fix is confirmed. Q5 invalid: the API had stalled from about 06:06 (InfraServer01–03 showed ONLINE with `lastHeartbeat` frozen), so the ground truth was wrong.
- **Rerun of Q1, Q2, Q5 after `407adf2` (2026-12-14 06:42–06:47 UTC, 3 rounds, 30 s pace, same terms):** the API was up and InfraServer01–03 had fresh heartbeats just before (6–14 s old) and just after (5–17 s old). 9/9 model answers, 0 fallbacks. Automatic checks: `server01_morning` 3/3, `open_now` 3/3 (INVESTIGATING included every time), `no_heartbeat` 3/3 (InfraServer04 and Hashim-Laptop). Latency median / max: total 2.9 / 3.5 s, retrieval 0.50 / 1.04 s, model 2.3 / 3.3 s, embedding 11 / 21 ms. None of the three `no_heartbeat` answers said that live server status is not visible.
- **Owner's verdicts (2026-12-14):** Q1 pass, Q2 pass, Q3 pass, Q4 pass, Q5 pass on facts, Q6 pass. Q1 had an incident this morning, so the "only incidents inside the period asked about" rule (an empty period with earlier incidents) was not exercised. `rag-r1` approved for merge into `develop`.
- **Known limitation:** the assistant doesn't state it can't see live server status; fixed by the server-status tool in R3. No more prompt changes for this in R1.

### Knowledge store, R2 (2026-12-14, branch `rag-r2`)
- **Status:** done, tested on `rls-test`, and on main since 2026-12-14 (the owner made the backup branch, ran the migration over the direct host, set `KNOWLEDGE_STORE=1` and pressed Reindex). The runbooks are indexed only after the team approves them (D37).
- **Commits:**
  - `1805825` `KnowledgeDocument` table with row-level security; the restricted role may read `Event`
  - `dd11fcd` isolation tests for knowledge documents and events as the restricted role
  - `b4fb03f` redacted documents for incidents, rules and runbooks
  - `baadcc8` batched indexer: hashes, unchanged documents skipped, orphans removed
  - `5175ca4` written next to the current index when `KNOWLEDGE_STORE=1`
  - `2eedbbf` six draft runbooks and `index_runbooks.py`
  - `4efe171` re-index on a status change, fire-and-forget with a 10 s timeout (DEF-18 fixed)
  - `06c1d95` `test_rag_tenant_isolation.py` runs only with `RLS_BRANCH_TESTS=1`, plus a knowledge-store case
  - `eb404db` HNSW index dropped from the migration
  - `7eb6881` vectors sent as short float32 text
  - `c0fb82e` runbooks corrected to the real rules and auto-resolve
  - `b0856dd` the incident index skips unchanged incidents
  - `7e42393` local retry for a PGlite connection drop in one isolation test
  - `e30233a` docs (D37, this section, DEF-18)
  - `5c20afe` `.gitattributes`: migration SQL kept as LF
- **Tests:** API unit 103/103, API integration 371/371 (local PGlite, 3 runs in a row), AI service 455 passed and 8 skipped (3 frozen-model checks, 5 branch tests without the opt-in), ruff, eslint and tsc clean. On `rls-test` as the restricted role: cross-tenant and RLS policy suites 31/31, assistant isolation 7/7, both before and after the rollback test.
- **Found and fixed during R2:**
  - Before `06c1d95`, `test_rag_tenant_isolation.py` ran against `rls-test` on every plain `pytest` whenever `apps/api/.env.rls-test` existed. Today's earlier full runs therefore wrote (and cleaned up) test organizations on `rls-test`, an allowed target, without a host check for that file. Now it needs the opt-in, and host checks list that file's hosts whenever a run uses it.
  - A knowledge isolation test failed about once in 10 expected errors on PGlite ("Server has closed the connection" in place of the RLS error); fixed by `7e42393`.
- **Migration test on `rls-test`** (reset from main by the owner; Prisma over the direct host, from a folder with no `.env`):
  - `migrate deploy` 9 s;
  - the rollback file, run with the owner's approval, removed the table, the Event grant and the migration record, and left `IncidentEmbedding` untouched;
  - re-applied without HNSW. Local PGlite: no Prisma drift.
- **Backfill on `rls-test`** (13 organizations, 130 incidents, 14 live rules → 144 documents):
  - All 144 documents built. Each one's organization matches its source; no secret-like text. As the restricted role each organization sees only its own documents, and 0 with no organization set.
  - Time, largest organization: 89 s at first. Cause: upload at about 34 KB/s from the laptop. Now about 33 s for the first fill (old index already filled, as on main), and 4.3 s when nothing changed.
  - About 2.4 s per organization in round trips (about 10 per organization, about 0.22 s each).
- **HNSW test:** exact scan under 1 ms. HNSW without `iterative_scan` lost results on filtered searches (recall 0.66), so it was dropped (D37).
- **Line endings:** the 16 checksums recorded on `rls-test` (main's 15 plus the new one) were checked. 15 were recorded from LF files and `20261006090000_add_rule_deleted_at` from a CRLF file. Prisma 6.16 `migrate status` is "up to date" with either form. `5c20afe` keeps migration SQL as LF, so 15 of the 16 checksums match on any fresh clone; the CRLF one is harmless.
- **Read-only checks on main (2026-12-14, after the owner's migration and Reindex; restricted role `infrasentinel_app`, read-only transactions, `KNOWLEDGE_STORE=0` in the check scripts):**
  - The role has no BYPASSRLS. With no organization set, 0 knowledge documents are visible.
  - Demo organization: **146 documents** = 133 incidents + 13 live rules, one per incident and per live rule; 0 missing, 0 from another organization, 0 whose source is gone, 0 whose incident status differs from the incident now, 0 with secret-like text. All version 1, `all-MiniLM-L6-v2`, 384 dimensions.
  - **Shared runbooks: 0** (none indexed yet, as intended).
  - Not checked: other organizations' documents (the restricted role only sees an organization whose id it is given). The canary organization exists only on the evaluation branch.
- **Regression check on main (2026-12-14, 6 demo questions, 3 rounds, 30 s pace, UTC, key F, same read-only terms):**
  - Run 1 (10:41 UTC): automatic checks 18/18; its result file and most answers were lost when printing crashed (see below).
  - Run 2 (10:52 UTC): `server01_morning` 3/3, `open_now` 3/3, `high_cpu_today` 3/3, `lstm_today` 3/3, `no_heartbeat` 3/3, **`ssh_bruteforce` 2/3**. The flagged answer (round 2) was lost to the same printing crash, so why it was flagged is unknown.
  - SSH-only rerun (11:02 UTC): `ssh_bruteforce` 3/3. Round 3 hit Groq's per-minute limit and the retrieval-only fallback answered, as designed.
  - Latency: runs 1 and 2 total median 2.4 s (max 6.2 s and 3.8 s), model 1.0–5.4 s. SSH rerun: total median 1.9 s, retrieval median 0.22 s (R1 on main: 0.50–0.77 s), embedding 18 ms.
  - All five servers were OFFLINE (agents stopped at about 08:58 UTC), so `no_heartbeat` was only tested with every server down.
  - **Owner's verdicts:** all 6 questions pass. The known limitation stands: the `no_heartbeat` answer still doesn't say live server status is not visible (R3).
  - **Printing crash:** `regression.py` printed answers to the Windows console in cp1252 and wrote its result file only after printing; a narrow no-break space (U+202F) in an answer crashed it. `-X utf8` worked around it for the rerun.
- **Next:** runbook indexing after the team's OK; then R3 (tools, including events as evidence items with their ids).

### Sealed test of the assistant, R8 (2026-12-25/26, `team-dev`)

- **Result: not adopted under the protocol.** C4.2 met 4 of the 7 criteria and missed numerical accuracy (24/32 = 75 %, needed 90 %), declining answerable questions (7/56 = 12.5 %, at most 10 %) and citation support (173/199 = 86.9 %, needed 90 %). These three figures are AI-assisted grading.
- **The grading did not follow the protocol:** Hashim and Farhan used AI tools and their gradings were not independent. The grades are kept and disclosed; a human regrade on a new sealed set is future work.
- **Without any grader (C4.2 against C2):** 0 leaks each; number screen 24/32 against 15/32 (rough signal; C1, without data, gets 11/32); Recall@5 0.582 against 0.268; MRR 0.731 against 0.303; median time 1.68 s against 3.83 s on the test branch.
- **Live:** v2 stays live by the owner's decision, a recorded deviation (D47).
- **Runs:** C4.2, C1 and C2, once each on 2026-12-25, 61 of 61 turns, no stops, at `d579b53` (tag `r8-freeze`).
- **Commits:** `2474128` to `d579b53` (test tools and freeze), `f11b876` test runs, `f0d4698` grades and key, `b2546d2` report and protocol note.
- **Report:** `apps/ai-service/eval_rag/results/REPORT_TEST.md`.

### Conversation memory, R5 (2026-12-16, `team-dev`)
- **Date note (2026-12-17):** this section and the R6 and R4 sections below are dated 2026-12-16, but git shows they were committed on 2026-12-15, as was the Ledger merge into `team-dev`. The text is kept as written; the git date is the record.
- **Status:** done. The migration is on `rls-test` (2026-12-20) and on main (2026-12-21), both below.
- **Commits:** `8c7c85e` the two tables with row-level security and a rollback; `3baea58` saving every question, follow-ups with history and scope, and list/open/delete for the user's own conversations; `3ac9838` follow-up rules in the router, history in the prompt as not evidence, C4 memory in the harness; `b3164c2` the conversation list on the assistant page (D39).
- **Tests (PGlite only):** row-level security of the new tables 6/6 (organization isolation, no organization set, no cross-organization message, role check, messages not editable, user deletion); HTTP tests 5/5 (follow-up context, another user of the same organization and another organization get 404 before any model call, delete, bad ids, sign-in); API rag unit tests 20/20; router follow-up tests, the follow-up end to end on PGlite (scope reused, foreign server id dropped, history escaped and outside the evidence), the service's request validation and C4's memory and resume in the harness. `tsc`, eslint, ruff and `next build` pass.
- **On `rls-test` (2026-12-20):**
  - Migration `20261216120000_add_assistant_conversations` applied by the owner with `scripts/migrate-branch.ts` (direct host `ep-hidden-forest-aiiql0g7`, `neondb_owner`; the status listed only this migration).
  - Conversation cases added to `test/cross-tenant.e2e-spec.ts` (`b676ce0`): each question is saved under the asking organization and user; another organization and another user of the same organization get 404 on open, continue and delete (a refused follow-up never reaches the AI service); a follow-up gets only the user's own history and scope, and history, scope or organization sent in the body are ignored; as the restricted role, each organization sees only its own rows (none with no organization set), can't create, change or delete another's conversation, can't attach a message to another's conversation, and can't edit messages.
  - `npm run test:cross-tenant` on `rls-test`: 38/38 (the first run was 37/38 because the new test expected 201 from accept-invitation, which returns 200; the test was corrected).
  - Rollback tested: the owner ran the rollback SQL with `prisma db execute`; a read-only check found both tables and the migration record gone (16 other migrations untouched, the launcher listing it as pending). The owner re-deployed it; status "up to date"; the suite passed 38/38 again.
- **R5 dev result (owner's decision, 2026-12-20):** 3 of the 6 follow-up turns fully correct on dev with C4.2 (C4.1: 1 of 6), from `eval_rag/results/grading-dev-c42-20261219/grades.csv`. Known weaknesses: follow-02/2 (leads with 13.0 minutes) and follow-04/2 (the follow-up searched only failed logins, so the successful login was not in the evidence). No further answer-quality changes in R5.
- **On main (2026-12-21, by the owner only, RAG_HANDOVER.md §2.2 step 4):**
  - Backup first: Neon branch `backup-before-conversations-20261221` (parent: production, current data).
  - Direct owner URL, host `ep-misty-heart-aiczm5vm` (no pooler), database `/neondb`. `prisma migrate status` showed only `20261216120000_add_assistant_conversations` pending; `migrate deploy` applied it; status then said up to date; the URL was removed from the terminal.
  - The owner's check in the app, all OK: ask, follow-up, reload and open; another user of the same organization and a user of another organization don't see it; delete works.
  - Claude Code ran nothing on main.

### Assistant page and local model option, R6 (2026-12-16, `team-dev`)
- **Status (2026-12-21):** code finished on `team-dev` (below). Still open, by the owner: the click-through of the page, and the v2 regression check on main followed by the live switch to `ASSISTANT_PIPELINE=v2` (v1 stays the rollback). The local model is out of scope (D43).
- **Status (2026-12-24):** done. The owner's click-through passed, the v2 regression check on main passed (owner's verdict) and live runs v2 since 2026-12-24 (below). The latency on main was investigated on 2026-12-24 and two small fixes were made (below).
- **Commits:** `e1b5b5f` and `4be1b56` citations as chips that open the cited incident or server (rules open the Rules page), a groundedness note and an evidence list; `6575958` `LLM_PROVIDER=groq|ollama|none`, with the Ollama URL limited to this machine or a private network and no fallback to Groq; `70ecbfc` the searched scope, the model that answered (local or external) and a distinct "nothing found" answer on the page. Answers from the current assistant (v1) look as before.
- **Tests:** provider tests (request shape, failures become the evidence-only answer, URL rule, environment choice); API rag tests 17/17, `tsc`, eslint; web `tsc`, eslint and `next build` pass. The page was not checked in a browser here: that needs the API and AI service running against a database.
- **Local model removed (2026-12-17, D43):** the owner took Ollama out of the assistant's scope. `LLM_PROVIDER`, the Ollama provider, the switched-off provider and the smaller local evidence budget were removed; Groq is the only model again. The page still shows which model wrote an answer. The change from `1011ae0` that stops a matching rule from hiding "nothing found" stays.
- **Finished (2026-12-21, owner's R6 decisions after the R6 inventory):**
  - **Timezone:** the page sends the browser's timezone with each question (`493b7f2`); the API accepts it as an optional field checked with `IsTimeZone`, so an unknown name gets 400 before the AI service is asked (`b0d1dd6`); the AI service reads periods such as "today" in it, and uses `ASSISTANT_TIMEZONE` (default Asia/Karachi) when it is missing or not a known zone (`d838d61`). v1 ignores it.
  - **"Not recorded" and "can't see" answers:** the v2 pipeline marks answers that are not from the evidence with `answerKind` (declined, not_recorded, clarify, not_visible, insufficient; `e42dc32`), and the page gives each its own bubble and a short label (`004d289`). The answer text is unchanged.
  - **Header:** "Answers from your organization's own monitoring records. It only reads data and can't change anything." (`9a82468`).
  - **C4.2 unchanged:** the evaluation calls `pipeline.answer` itself with each question's own timezone, never `answer_live`, and records only its own fields; a test checks that a C4.2 result has the same fields as before and never `answerKind`. The code hash differs from the dev gate's run (`87386ac`); R8 records its own frozen code.
  - **Tests (2026-12-21, local, one after another, host check first):** web eslint, `tsc`, tests 15/15, `next build`; API lint, `tsc`, unit 115/115, integration 398/398 (PGlite); ai-service 847 passed, 9 skipped, ruff clean. `npm run test:cross-tenant` on `rls-test`: 38/38.
- **Future work (owner's decision, 2026-12-21: not done in R6):** a panel for calculated items with their parameters, icons for each source type, a collapsible "retrieval details" panel, and loading text that names the stage.
- **Known limitation (owner's decision, 2026-12-21):** a reopened conversation shows its answers with their citations and scope, but not the evidence list, the groundedness note or the answer-kind style: those are not saved, and saving them would need a new migration.
- **Known local test issue:** the API integration run on PGlite sometimes exits 1 after every test has passed: a race at shutdown in `pglite-socket` (`TypeError ... '_IsTransactionBlock'` in `handleClose`, a socket closing after PGlite has closed). It happens with the suite running alone too. Local only: CI uses a Postgres container. Left as it is (owner's decision, 2026-12-21).
- **Owner's click-through (2026-12-23, v2 running locally): all 11 checks OK.** Counts and citation chips, chip links, follow-up, estimate labelling, "not recorded", declined, clarify, Roman Urdu, PKT times, phone layout, and a reopened conversation shown without its evidence (the known limitation above).
- **v2 regression check on main (2026-12-23, 19:46–20:11 UTC; 00:46–01:11 PKT on 24 Dec), run by the owner:**
  - Read-only, restricted role `infrasentinel_app` (main's pooler host), the live key F, VMs and agents running. `eval_rag/regression.py` with the 6 demo questions: v2 3 rounds (Asia/Karachi), v1 1 round (UTC), 30 s pace.
  - Organization "Test Org" (152 incidents). The first id tried belonged to an empty duplicate organization with the same name; the check was run again with the right one.
  - Result files stay local and git-ignored (`eval_rag/results/regression-v2-*.json`, `regression-v1-*.json`); they hold live data and are not committed.
  - **Owner's verdict: v2 passes.** 17 of 18 v2 answers fully correct. Round 2 of the SSH brute-force question was correct (count and statuses right) but less detailed: it left out the dates of the two resolved incidents. Counted as a pass with that note. v1: 6/6.
  - **Checker problems found:** the automatic checks flagged correct answers because the model wrote a narrow no-break space (U+202F) between date and time and non-breaking hyphens (U+2011) in dates and server names, and because the heartbeat answer named both servers without writing the number. Fixed in `dde30fa`: the check maps Unicode hyphens and no-break spaces to plain ones, and a server list that names every expected server counts as giving the number. Re-scored locally with the fix: v2 17/18, the one flag being the less-detailed answer above; v1 6/6. Tests: `test_eval_rag.py` 144 passed, 3 skipped (3 new tests failed first); ruff clean.
  - **Latency (median, max):** v2 total 6.1 s (11.6 s), of which retrieval 3.2 s (8.1 s) and model 1.6 s; v1 total 2.9 s, retrieval 1.1 s. On the dev fixture v2 took 2.2 s. Retrieval in v2 is one SQL statement (all the planned tools and the search together). Round 3 was faster (v2 median 3.2 s), but times varied within every round, so it is not only warm-up. v1's retrieval was also slower than on 14 Dec (1.1 s against 0.22 s), so main itself was slower that evening. Under investigation, read-only (timings per part of the statement, row counts; the owner checks main's Neon compute size and CPU).
  - **For the report:** latency measured from a laptop in Pakistan includes about 0.24 s per database round trip to us-east-1 (`SELECT 1` median 243 ms), which a deployment in the same region wouldn't have.
  - **Read-only probe (2026-12-24, 08:24 UTC, run by the owner; restricted role, read-only statements, no model calls):** `SELECT 1` median 230 ms. The database work is about 1 ms: `EXPLAIN (ANALYZE, BUFFERS)` gave 1.06 ms execution for the knowledge search and 0.45 ms for the incidents part, and the search's 10 KB result left 6 ms after server time and one round trip. Whole statements took 0.25–0.72 s (medians), every run a whole number of ~0.23 s round trips. So latency measured from Pakistan is round trips, not database work. The 6.1 s median of the evening before was transient; its cause was not determined (the compute had been running for 3 hours, and `SELECT 1` was about the same, 243 ms). One probe statement that evening waited 74 s on its connection; that was not database work, since the 5 s statement timeout would have cancelled it.
  - **Statistics:** the plans use the indexes on Alert, Metric and Event and sequential scans on the small tables, with row estimates matching the rows returned. `pg_stats` shows no columns to the restricted role because PostgreSQL hides statistics of row-level-security tables from it; the statistics are not missing. No ANALYZE needed.
  - **Latency fixes (2026-12-24, owner's decisions):**
    - `af2fc8b` AI service pool: connect timeout 5 s, TCP keepalives and `tcp_user_timeout` 15 s (Linux only; Windows ignores it and the keepalive count), so a stalled connection fails within seconds instead of waiting with no limit. Test: a local socket that never answers fails in under 6 s; without the limits the same call was still waiting after 8 s.
    - `6095e77`, `140b92e` API: a follow-up's two conversation reads run in one transaction, and the save runs in one transaction with the clean-up of old conversations (`TenantPrismaService.transactionForOrg`, one organization setting per transaction). Estimated from the code, not measured: about 3 fewer round trips per question with a conversation (about 0.7 s from Pakistan). A new conversation and its clean-up now succeed or fail together; the answer is still returned if saving fails. Rolled back to the owner role (row-level security off), the queries run directly, as before.
    - **Not done (owner's decisions):** the background catalog refresh (not worth the complexity before R8) and any change to the knowledge search (nothing to fix). Retrieval and evidence are unchanged, so C4.2 is untouched.
    - **Tests (local, one after another, host check first):** ai-service 852 passed, 9 skipped, ruff clean; API unit 118/118, eslint, `tsc`; API integration on PGlite 401/401 in six runs in a row, after one earlier run had 1 failed test in `conversation-rls.int-spec.ts` whose output was not captured (the PGlite connection flake that file already retries for elsewhere is suspected, not confirmed); `test:cross-tenant` on rls-test 38/38.
- **Live switch to v2 (2026-12-24, by the owner):** `ASSISTANT_PIPELINE=v2` in `apps/ai-service/.env`, ai-service restarted; its log shows `"pipeline": "v2"`. **Rollback:** set that line to `ASSISTANT_PIPELINE=v1` (or remove it; v1 is the default) and restart the ai-service.

### Hybrid search and cited answers, R4 (2026-12-16, `team-dev`)
- **Status:** code complete, not yet measured. The v2 pipeline now searches the knowledge store by meaning, words and exact identifiers in one query, keeps the evidence under a size budget, answers without the model when nothing was found, and checks the answer's `[E#]` citations (D38). v1 stays the default.
- **Commits:** `1488de3` hybrid search; `5f2ce00` evidence budget; `e4b804d` citation checker and cited prompt; `713fd3d` answer without the model when nothing was found; `f73b5ea` used in the v2 pipeline (C4-R3 keeps R3's search); `0394317` API reply type; `b230a3c` C4 in the harness, the `index` command for the child branch, and a fix: run as a script, the harness could not import the assistant package (it would have stopped every C4-R3 run).
- **Tests:** run on this laptop through a local stand-in for psycopg2 built on pg8000 (pure Python; outside the repo, test use only), because Smart App Control blocks psycopg2's DLL. It runs the real database tests on PGlite. Before R4 the whole ai-service suite passed with it: 674 passed, 10 skipped. New tests: search (IP match, stemming, period, server and as_of filters, organization isolation, shared runbooks), budget, citation checker, the nothing-found path, the v2 pipeline end to end on PGlite (one statement, invented citation removed, canary isolation, injection kept inside the evidence), C4 and `index` in the harness. API: the reply-type test, `tsc` and eslint pass. CI on push is the independent check.
- **Not done yet:** filling the child branch's knowledge store and C4's dev runs (RAG_HANDOVER.md §10.3); calibrating the nothing-found floor (provisional 0.65) from that run; R4's acceptance (C4 at least 0.10 above C2 on Recall@5 and MRR, numbers at least 90 %, median at most 4.57 s, 6/6 regression).

### Router and exact tools, R3 (2026-12-15/16, `team-dev`)
- **Status:** code complete. The runs that need a database (isolation test on `rls-test`, the child branch's migration, C4-R3 on dev, the router comparison, the regression check on main) are still to do; the steps are in [RAG_HANDOVER.md §10](RAG_HANDOVER.md). The new pipeline stays off by default (`ASSISTANT_PIPELINE=v1`).
- **Commits (Saad, merged at handover in `6eb3791`):** time phrases, the fixed-rule router with Roman Urdu, read-only tools, evidence items with record ids, the pipeline behind `ASSISTANT_PIPELINE`, the tools' isolation test.
- **Commits (Hashim, 2026-12-15/16):** `14ce961` child branch settings file ignored by git; `7c1dedd` main's pooler host refused by the evaluation guard; `61a321c` C4-R3 reads the child branch, and tests refuse both evaluation branches; `a0b4753` migration launcher that refuses main; `4e04727` C4-R3 in the harness (dev only), calculated items not ranked; `5ba509a` LLM-router comparison; `029618a` regression check for v2, restricted role and `--org-id` required; `47488cb` PROTOCOL.md amendment of 2026-12-15.
- **Found and fixed:**
  - `.env.rag-eval-r3` was not git-ignored in a public repo (fixed before the file existed).
  - The evaluation guard compared exact hosts, so main's pooler host passed when its direct host was protected; it now compares Neon endpoint ids like the other guards.
  - `regression.py` looked up the demo organization on main as the owner, and the live assistant falls back to the owner URL when `RAG_DATABASE_URL` is missing; the check now refuses both.
- **Tests:** API unit 103/103 and integration 371/371 on PGlite, the launcher's 14 tests, `tsc` and eslint clean. ai-service: 602 passed and 10 skipped with psycopg2 replaced by a stand-in that refuses connections, because Smart App Control on this laptop blocks psycopg2's DLL; the 72 database tests (8 files) still need a run on another laptop or CI. Ruff clean.

### Frozen models protected (2026-12-10)
- **Protected copy:** the evaluated models now live in `apps/ai-service/eval/frozen_models/` (git-ignored, read-only, every file listed with its sha256 in `eval/frozen_models.json`). The evaluation tools read only that folder and refuse it if any file differs (D28). `artifacts/` (the live models) can now change without affecting the evaluation.
- **Proof:** a dev rerun from the copy gave a byte-identical report (`267d61e6…`). After the tools were pointed at the copy, the dev report and the cross-check differ only in the code hashes of the edited files.
- **Backup (done, owner, 2026-12-11):** `eval/frozen_models/` copied to `C:\InfraSentinel-backup` and Google Drive, like the snapshot; it is not in git.

**Note:** `clock_check.py --api-url` takes the bare URL, for example `--api-url http://192.168.247.1:3001`, not `API_URL=http://...`. With the prefix, the API probe fails ("unknown url type"), but the metric/heartbeat verdict still works.

**Which clock stamps `Metric.timestamp`?** The API host's clock (Prisma fills `now()`), not Neon's.
- The API runs on the laptop, and the laptop is about 2.4–2.5 s behind Neon.
- If Neon stamped the row, `Metric − heartbeat` would be about 2.7 s. It is 0.23 s.
- So labels (API time) and metrics share the laptop clock, and drift of the laptop against real time does not affect alignment.

## Ledger web redesign: reverted on team-dev (2026-12-18)

The Ledger redesign (branch `claude/ui-redesign-4c49be`, D40) was merged into `team-dev` in `6e3208a` (git: 2026-12-15) without the owner's approval. The merge was reverted on 2026-12-18. The work is kept unchanged on branch `ui-ledger-redesign` (`198924f`, pushed to origin) for a separate review; its full record (what was done, verified and left open) stays in that branch's PROGRESS.md.

## Working directly on develop (owner's decision, 2026-12-27)

- `team-dev` was merged into `develop` in `6170a8b` (the assistant, its evaluation and the security fixes) and `36c3172` (the full-window assistant page).
- The owner now works directly on `develop`. The teammates work on `team-dev`, which reaches `develop` only through a merge the owner confirms, after green CI.
- Bigger or risky changes (migrations, redesigns) use a short-lived branch, merged after green CI with the owner's confirmation and then deleted. The full rules are in CLAUDE.md, section 4.

## Next.js upgrade and leaked secrets check (2026-12-29)

Preparation for release 1.0.0, on the short-lived branch `upgrade-nextjs`.

- **Next.js 16.2.10 → 16.4.6** (`6ccc493`, DEF-38): fixes five critical advisories, including code execution without sign-in on Windows-hosted servers. No code change was needed.
  - Web lint: 0 errors, 2 warnings from a rule that is new in this version (full page reloads in `reset-password/page.tsx` and `api-client.ts`). `tsc` clean, 17 tests passed, build passed.
  - Production audit: critical 7 → 2, high 67 → 57. The rest is a separate round after the release (see [SECURITY_TESTING.md](sqa/SECURITY_TESTING.md)).
- **Leaked secrets in Git history** (DEF-01, DEF-02): the old owner password of the main database, the old JWT secrets and an old agent API key all differ from the values in the current `.env` files. No other real secret was found.
  - Old Neon backup branches deleted or their owner password reset by the owner on 29-12-2026.

## Merging team-dev into develop (owner's decision, 2026-12-20; done)

- `team-dev` is merged into `develop` once, after all the assistant (RAG) work is finished: R5 (conversation tables), R6 (reviewed and completed) and R8 (the sealed test run). It is one merge, reviewed before it is made, and the owner confirms it.
- Until then, `team-dev` is pushed after each phase, with CI green on the pushed commit.
- Right after R5, the owner gets an R6 inventory: what Hashim's R6 work on `team-dev` includes, what the handover plan said it should include, and its test status.

## Next steps

See [DEVELOPMENT_PLAN.md](DEVELOPMENT_PLAN.md). Recommended order: Stage 1 security/correctness fixes (K1–K5), then Stage 2 ML evaluation, then new attack types.
