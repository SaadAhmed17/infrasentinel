# Technical Decisions

Important architecture, security and ML decisions, each with its reason and trade-off. Verified against the code on 2026-12-05. When you change a decision, add or update the entry rather than deleting history.

## Architecture

**D1. pnpm monorepo with four apps.** `web` (Next.js), `api` (NestJS), `ai-service` (FastAPI), `agent` (Python).
*Why:* one repo and one CI for a small team; ML and NLP libraries are Python-only, so the AI work is a separate service.
*Trade-off:* two languages and two runtimes to set up locally.

**D2. NestJS on Fastify, with Prisma on Neon Postgres.**
*Why:* modules, guards and DI give a clear structure for auth and RBAC. Prisma provides typed queries and migrations. Neon is hosted Postgres that also supports pgvector.
*Rule:* Controller → Service → Prisma; logic stays in services.

**D3. A Python agent pushes data; the server does not pull.** The agent POSTs metrics every `PUSH_INTERVAL_SECONDS` and authenticates with a per-server `x-api-key`.
*Why:* works behind NAT and firewalls, and needs no inbound ports on monitored servers.
*Trade-off:* keys are stored in plaintext in `Server.apiKey` (looked up by unique index), are shown once and can be regenerated.

## Security & multi-tenancy

**D4. Shared-schema multi-tenancy.** Every tenant record has an `organizationId`, which is always taken from the JWT and never from the request body.
*Why:* simplest model to build and explain. Isolation depends on every query filtering by org, which is why services take `organizationId` as their first argument.
*Exception:* pre-auth events have no org yet; see K2 in PROGRESS.md.

**D5. Stateless JWTs**: 15-minute access token and 7-day refresh token with separate secrets. The web client stores them in `localStorage` and refreshes once on a 401.
*Why:* no session store needed. On refresh, the API re-reads the user's role and org from the DB, so role changes take effect.
*Trade-off:* no token revocation, and `localStorage` is readable by injected scripts (XSS).

**D6. Six-role RBAC using `@Roles` + `RolesGuard`.**
- OWNER/ADMIN: org settings, members, invites.
- OWNER/ADMIN/DEVOPS_ENGINEER: servers.
- OWNER/ADMIN/SECURITY_ANALYST: rules and incident status.
- Every authenticated member: read endpoints.
- Only an OWNER can grant or change the OWNER role, and the last OWNER cannot be demoted. This was a privilege-escalation fix (commit `81c3a4b`).

**D7. Shared secret for service-to-service calls.** The api sends `x-internal-secret` to the ai-service, which rejects the request if the secret is missing or wrong. The api checks server ownership before proxying an anomaly score.
*Why:* the ai-service trusts the `organizationId` it receives, so only the api may call it.

**D32. Email verification and password reset with one-time emailed links (2026-12-12).**
- **Email:** sent through SMTP with nodemailer (Gmail with an App Password).
  *Why:* free, no new service account, and one small library. Without SMTP settings the email is written to the API log, so development and tests need no mail server.
- **Links:** a 32-byte random token, of which only its SHA-256 hash is stored in `EmailToken`. Verification lasts 24 h and reset 30 min. A link is single-use (an update guarded by `usedAt IS NULL`, so two clicks at once can't both succeed), and only the newest link of a kind works. At most one link a minute is sent per account.
  *Why:* a database leak can't be turned into working links. A short reset window limits a link stolen from a mailbox.
- **No account enumeration:** resend and forgot password give the same answer for unknown emails. The SMTP send doesn't hold up the response. Sign-in reports "verify your email" only after the password is correct.
- **Switch, off by default:** `EMAIL_VERIFICATION_REQUIRED=false` signs new accounts in straight away and marks them verified.
  *Why:* the presentation network might block SMTP, and signup must still work. Existing accounts were marked verified by the migration. Invitations and resets also prove the address, so they mark it verified.
- **Reset signs out other sessions:** `User.passwordChangedAt`. A refresh token issued before it is refused.
  *Trade-off:* access tokens stay valid for up to 15 minutes (D5). "Change password" in Settings does not sign out other sessions (unchanged).

**D33. PostgreSQL row-level security as a second tenant-isolation layer (2026-12-12, owner decision; live on main before the presentation).**
- **What:** each tenant table has a `tenant_isolation` policy for the restricted role `infrasentinel_app`:
  - `"organizationId" = app_current_org_id()`;
  - `Organization` by `id`;
  - `Metric` through its `Server`;
  - `Alert` through its `Rule`, and its `Server` if set.

  `EmailToken`, `Event` and `_prisma_migrations` have no grants for that role.
  *Why:* D4 depends on every query remembering its `organizationId` filter. With RLS, the database itself hides other organizations' rows even if one query forgets it.
- **Two connections:**
  - **Tenant connection:** signed-in requests use `TenantPrismaService.forOrg(orgId)` on `DATABASE_URL` (the restricted role).
  - **Trusted connection:** system work uses `PrismaService` on `SYSTEM_DATABASE_URL` (the owner). That covers the rule-engine cron, the agent API-key lookup, sign-in, signup, invitations, email links and events.
  - **ai-service:** the assistant uses `RAG_DATABASE_URL` (the restricted role). Training, scoring and the evaluation tools keep `DATABASE_URL` (the owner) and are unchanged.
  - Agent metrics are written under the organization of the server found by its key.
- **Organization per request:** `set_config('app.current_org_id', <id>, true)` runs in the same transaction as each query.
  *Why:* `true` makes it local to the transaction, so it is gone before Neon's pooler (PgBouncer, transaction mode) hands the connection to someone else. A session-level `SET` could leak one tenant's setting into another's query.
  Without a setting, `app_current_org_id()` is NULL and every policy matches no rows (fail closed).
- **Rollback without a migration:** point `DATABASE_URL` back at the owner, comment out `RAG_DATABASE_URL`, and restart. The owner (BYPASSRLS) never sees RLS. When both URLs log in as the same user, the per-query setting is skipped, so speed is back to normal too. Card: [RLS_ROLLBACK.md](RLS_ROLLBACK.md).
- **Cost:** 3 extra round trips per query (BEGIN, set_config, COMMIT). Measured from the laptop to Neon us-east-1 (about 0.22 s round trip):
  - about +0.7 s per page;
  - medians: dashboard 2.09 → 2.74 s, server detail 1.98 → 2.67 s;
  - database time per query: unchanged (0.1–0.4 ms in EXPLAIN ANALYZE).

  The owner judged the speed acceptable in a click-through. An API deployed in the same region as the database would pay about 1 ms.
- **Not chosen:** one interactive transaction per request (it barely helps, because each page waits on one single call), and a session-level `SET` (unsafe with the pooler).

## SIEM engine

**D8. Polling rule engine on in-process crons** (`@nestjs/schedule`): rules are evaluated every 30 s, offline detection runs every 30 s, and correlation runs every 60 s.
*Why:* simple and easy to debug, and fast enough for a few servers.
*Trade-off:* detection is up to about 30 s late, every rule runs a DB query on each tick, and it does not scale out to multiple api instances without duplicate alerts.

**D9. One generic `Event` model with JSON `metadata`.** Auth events, SSH logins, sudo commands and API requests all share it.
*Why:* new detections can reuse `EVENT_FREQUENCY` (group by a metadata field, count within a window). For example, SSH brute-force and API abuse needed no new rule type.

**D10. Alert deduplication and lifecycle.** A rule creates no new alert while one is OPEN for the same rule and server (or group or event). Resolving an incident also resolves its alerts, so the attack can be detected again; reopening the incident reopens them (commit `575d456`).

**D11. LSTM anomalies are a rule type (`ANOMALY_DETECTION`)**, not a separate alert path.
*Why:* ML and rule-based detections share one Alert → Incident pipeline and UI.

## Machine learning

**D12. One LSTM-Autoencoder per server.**
*Why:* each server has a different normal baseline, and an autoencoder needs no labelled attacks, only normal history.
*Configuration:*
- All settings live in `lstm_config.py`, which preprocessing, training and inference all import.
- Up to 9 features (`FEATURE_COLUMNS`). Each server uses the features that are present in at least 95 % of its rows; cpu, memory and disk usage are always required. The chosen list is saved in `config.json`. `log1p` is applied to network and disk I/O.
- `MinMaxScaler` fitted on the training portion only, to avoid leakage.
- Windows never cross a data gap longer than 30 s.
- Chronological split: a 10 % validation tail per segment, with a purge gap of 60 rows before it. Window of 20 readings (about 200 s at a 10 s interval).
- Encoder and decoder: one layer each, hidden size 32. Loss: MSE. Optimizer: Adam (lr 1e-3), batch size 32, up to 50 epochs, early stopping with patience 5. The best weights are deep-copied (K3 fix).
- Threshold: P95 × 1.0 of validation reconstruction error, saved in `config.json` (see D20).
- Inference reloads a model when its `config.json` changes.
*Rule:* changing the window, hidden size, features, loss or threshold strategy needs evidence and approval.
*Known limitation:* there is no labelled test set yet (K6). Stage 2 adds one.

**D13. Artifacts on local disk** (`apps/ai-service/artifacts/<serverId>/`, gitignored).
*Why:* simple for the FYP.
*Trade-off:* models are not versioned, and they would be lost on an ephemeral host.

**D20. Anomaly threshold kept at P95 × 1.0 (decided 2026-12-05, Stage 1).** The Stage 1 package proposed P99 × 1.5. The owner kept the existing P95 strategy (`THRESHOLD_PERCENTILE = 95`, `THRESHOLD_MARGIN = 1.0` in `lstm_config.py`).
*Why:* CLAUDE.md requires evidence before a threshold change, and no labelled data existed to show P99 × 1.5 was better. The threshold will be tuned on Stage 2 dev data only (grid P95/P99 × margin 1.0–2.0), and any change to the live value needs separate approval (Stage 2, M9).
*Effect of Stage 1 retraining (same P95 rule, trained 2026-12-05):*

| Server | Old threshold | New threshold |
|---|---|---|
| `7a46cf07` (InfraServer01) | 0.015036 | 0.013440 |
| `1015919d` (InfraServer02) | 0.018650 | 0.011954 |
| `b7a48c13` (InfraServer03) | 0.025856 | 0.013004 |

The thresholds fell mainly because of gap-aware windows and the best-weights fix.

**D21. Calibrated stress-detection rule for cleaning training data (2026-12-05).** The rule finds stress-ng periods in the metrics. It is implemented in `detect_all()` in `apps/ai-service/eval/analysis/final_analysis.py`.
- **Setup.** Data gaps over 30 s split the series into segments, and the first 3 readings of each segment are ignored (start-up spikes).
- **Memory rise.** Memory rise = memUsage minus a trailing 40-minute 5th percentile of memUsage.

| Signature | Condition | Min readings | Dips allowed |
|---|---|---|---|
| `vm` (one core busy + memory step) | mem rise ≥ 10 points and CPU 40–65 % | 6 | 2 |
| `combined` (`--cpu 2 --vm 1 --vm-bytes 800M`) | mem rise ≥ 15 and CPU ≥ 90 % | 3 | 1 |
| `hdd` | disk write ≥ 50 MB/s | 6 | 2 |
| `cpu2` | CPU ≥ 90 % and mem rise < 10 | 6 | 1 |

A plateau may not cross a data gap. A fifth signature (`cpu1`, single core ~50 %) is computed but **not used**, because normal activity matches it too often.
- **Matching.** Logged shell-history commands are matched to plateaus in history order. The match must be the same kind, the duration within max(30 s, 15 %), and a 512M `vm` run must have a memory rise ≥ 18. No matches are forced.
- **Calibration.**
  - Against the one timestamped `load_variation.sh` run (Aug 15–16), the rule finds 137 / 132 / 124 bursts on VM1 / VM2 / VM3. The earlier strict rule (CPU ≥ 80 % | processes ≥ 340 | disk ≥ 100 MB/s) caught only 92 / 82 / 66 of them.
  - Disk bursts ≥ 50 MB/s never occur after Aug 16.
- **Result.** This produced exclusion list A (`apps/ai-service/eval/exclusions.json`). List B, which also removed every other rule hit, was rejected because it removes VM3's real normal workload.

**D22. Training-data limitation statement (2026-12-05).** To be used as written in the report and defence:

> The training data for each server's LSTM-Autoencoder were collected between 8 August and 12 October 2026 on three VMware virtual machines hosted on a single laptop. During this period, synthetic load was deliberately generated with stress-ng, both by a background script (load_variation.sh) and by manual commands. The commands themselves are known exactly from each VM's shell history and the script's source code. However, shell history timestamps were not enabled, so the exact times of most manual runs are not recorded. Only the final run of the background script has a timestamped log (15–16 August), and stress-ng's installation date (2 August) is the only other recorded anchor. The excluded periods were therefore determined by matching the logged commands to their distinctive signatures in the collected metrics: sustained disk writes, memory steps with one fully used CPU core, and combined CPU-and-memory saturation. All periods that could be attributed to the background script or to logged manual tests in this way (about 20 hours per server) were removed, leaving about 70 hours of training data per server. Most logged manual runs, including all long memory and disk runs, could not be found in the collected metrics and are believed to have taken place before metric collection began on 8 August. This cannot be verified, and some unlogged synthetic load may remain in the training data, so the exclusion is a best-effort reconstruction rather than an exact record.

**D23. Missing data is not normal data (2026-12-08, Stage 2).** In the evaluation, time without metrics is not counted as normal. This covers agent or API down, VM paused, and fault load that ran without a label.
- Events whose window touches missing data are reported as unscorable, not as misses.
- False-alarm rates are computed over covered time only.

*Why:* in dev parts 1–2 the API stopped several times and two VMs were paused by VMware because the host disk was full.
- Counting those hours as normal would understate false alarms per server-day.
- Counting the affected events as misses would understate recall.

Event validity comes from labels and run logs, not from whether the fault is visible in the metrics, so hard-to-detect faults are not filtered out. Details: DEVELOPMENT_PLAN.md, "M3 requirements".

**D24. Evaluation periods never reach training (2026-12-09, Stage 2 M2).** `preprocess.py` (`load_training_exclusions`) removes these from training data, on top of exclusion list A, each with a 10-minute buffer on both sides:
- every label row in `eval/labels/*.jsonl` (fault, benign-busy and normal; dev and test);
- every period in `eval/labels/*unlabelled_load*.json`.

The removed periods also cut the timeline, so no training or validation window spans one. `clock_checks.jsonl` is the only file in that folder that isn't a label file. A malformed row stops preprocessing; it is never skipped.

*Why:* labels are evaluation data. A model that trained on them would later be scored on its own training data (leakage), and fault load would be learned as normal.
- **All label kinds, not only faults:** the M7 candidate gate scores false alarms on the dev normal and benign periods. That only means something if the candidate never trained on them.
- **10 minutes:** the same buffer as list A and the protocol's cooldown. It covers after-effects (memory being released, disk flushes) and the ±0.3 s difference between label and metric clocks.

*Scope:* this only affects future retrains. The frozen evaluation models are not retrained until Stage 2 is finished.

**D25. Benign-busy events last 180–300 s (approved 2026-12-09).** The 6 dev benign events ran each task once and lasted 2–12 s. That is shorter than one model window (20 readings ≈ 200 s), so they hardly test false alarms.
- **The redo part (`dev-s42-b1`) repeats each one** on the same VM, with the same type, for 180–300 s.
- **Repeats overwrite the same files**, so the VM disks don't grow on the laptop. The compile task recompiles in memory after its first pass.
- **The old rows stay in `dev.jsonl`,** unchanged. The new rows name the old ones in `supersedes`.

**For M3 (approved):** only the new events are scored as benign-busy events. The windows of the superseded events still count as ordinary normal time, because benign work is normal (decision 1b). Training still leaves them out (D24).
- **The benign copy stays unthrottled,** like a real backup job. It may write faster than the disk-high fault (40 MB/s), so it is a deliberately hard false-alarm test.

**D26. The evaluation simulates the live rule engine (2026-12-10, Stage 2 M3).** `eval/evaluate.py` scores the frozen models the way the running system would have used them, so the numbers describe real alerts, not model output alone.
- **Main result: one check every 30 s,** at :00 and :30 of the API clock, as the NestJS rule engine runs (`@Cron(EVERY_30_SECONDS)`). Each check gets exactly the score `inference.score_server` would have returned then: no score if the newest reading is over 60 s old, or if the newest 20 good readings are not gap-free inside the newest 60 rows. A test compares every check with `score_server`.
- **k = consecutive 30 s checks** above the threshold (decision 3 was about rule-engine ticks). A check without a score breaks the run. The per-reading result (every ~12 s) is kept as a secondary table.
- **Duplicate suppression:** no new alert while one is open for the server, as in `rule-engine.service.ts`.
- **Stated assumption (owner-approved): a simulated alert closes after more than 5 minutes with no alarm.** Live alerts close only when someone resolves the incident, which cannot be replayed from data. The 5 minutes match the false-alarm definition. A false alarm is an alert raised in normal time; the raw number of alarms is reported next to it.
- **Covered time is scorable time only** (owner decision): time where a score exists. The warm-up after a data gap does not count, and an event with no score in its window is unscorable. This tightens D23.
- **Detection:** at least one alarm in [fault start, end + 200 s]. Delay is measured from the fault start.
- **Thresholds for the grid** are recomputed from each model's `prepared/val_sequences.npy`. The run refuses unless they reproduce the stored P95 threshold and window count exactly. The older top-level `val_sequences.npy` files are leftovers from an earlier training run and give different values, so they are not used.
- **Reproducible:** the metric snapshot, labels, model files and code are hashed into the report. A rerun must produce a byte-identical `report.json`, and a different one is refused. `--split test` needs `--final` with the locked setting, and a lock file allows only one final run.

*Why:* a model score that never becomes an alert, or an alert that the open-alert rule would have swallowed, would make the measured recall and false-alarm rate differ from what an operator sees.

*Check timing (seen 2026-12-10 in the real-alert cross-check):* each check is simulated exactly at its tick, but a live check runs its queries one after another and can read the data up to ~25 s later. Live and simulated alerts can therefore differ by one check (30 s). This is stated in the report's limitations.

*Known limitation (accepted):* live also needs a heartbeat within 120 s (server `ONLINE`). The simulation treats a server as online whenever its data is fresh (60 s), so it misses only heartbeats arriving while metrics stop.

**D27. Baselines: a z-score and the static rules, scored like the LSTM (2026-12-10, Stage 2 M4).** The LSTM has to beat two simple detectors, measured with the same harness (decision 9).
- **Same checks for every detector (owner decision 4).** The z-score and the rules are scored only on the checks (and, in the secondary view, the readings) where the LSTM has a score. All three share the events, normal time, simulated alerts and scoring code (`eval/scoring.py`).
- **z-score (`eval/baseline_zscore.py`; owner decision 2).** Score = the largest |z| over the features of the newest reading of the LSTM's window.
  - Mean and std come from the model's own training rows. They are rebuilt exactly from `prepared/train_sequences.npy` (consecutive windows overlap by 19 rows), and the rebuild must match the row and segment counts in `prepared/meta.json`.
  - Those rows are already log-transformed and min-max scaled. That scaling is linear per feature, so the z-score equals the z-score after the log step.
  - Thresholds are percentiles of the same validation windows' scores × margin, over the same grid as the LSTM.
- **Every detector is locked on dev and run once on test (owner decision, 2026-12-10).** The LSTM and each z-score variant are locked at their own setting chosen on dev (each variant's own dev candidate, never the LSTM's setting), and nothing is tuned on test. `--final` needs `--setting` for the LSTM and `--zscore-setting floor=P,M,K` and `--zscore-setting min_std=P,M,K`. The static rules have no setting to tune.
- **Two std variants, fixed before any result was seen (owner decision 3):**
  - (a) std floored at 1e-12 only, to avoid dividing by zero;
  - (b) a minimum std per feature, in its own units: 1 percentage point for CPU, memory and disk, 5 processes, 0.1 load, and 0.1 log1p units (about a 10 % change) for the byte rates. These are the smallest spreads still treated as real variation.

  On the three frozen models every training std is above these minimums (the closest is process count at 6.3–7.0), so (a) and (b) give the same results there. Both are still reported.
- **Static rules (`eval/baseline_rules.py`; owner decision 1).** These are the owner-approved `METRIC_THRESHOLD` rules in `eval/static_rules.json`:
  - CPU > 80 % for 100 s;
  - memory > 90 % for 60 s;
  - disk > 85 % for 60 s;
  - process count > 360 for 60 s;
  - load > 4.0 for 60 s.

  The test rule "process count > 400" was deleted, and the load rule was raised from 1.0 to 4.0 (2 × the 2 vCPUs) on 2026-12-10. Each rule is evaluated exactly as `evaluateMetricRule` does: every reading in [t − durationSeconds, t] breaches strictly, and a null or no reading skips the rule. A test compares it with a line-by-line copy of that loop. The rule set is one detector per server that alarms when any rule fires (k = 1).
- **Rules are checked twice.** The snapshot step reads the active rules (SELECT only) and refuses, before reading any metric, unless they equal the approved file, then records them in the snapshot sidecar. The run refuses a snapshot whose recorded rules differ.
- **Real-alert cross-check (approved for M5):** compare simulated rule alerts with the real `Alert` rows of the dev period. Only the CPU, memory, disk and process > 360 rules are used, because the load rule changed during the dev period. The Rule table keeps no edit history.

*Why:* a detector that cannot beat a z-score or the existing rules on the same events and the same normal time adds no value, and comparing on different checks or different covered time would not be fair.

*Known live-engine weakness, copied on purpose (owner decision):* a rule "for 60 s" fires when every reading in the window breaches, even when the window holds only one reading (for example right after a data gap). The simulation keeps this, because the evaluation must match what ran. It is listed in the report's limitations and as K12, to be fixed after the evaluation.

**D28. The evaluation reads a protected copy of the frozen models (2026-12-10, owner decision).** The evaluated models (trained 2026-12-05, T0 per server in D26) were copied file by file from `artifacts/` to `apps/ai-service/eval/frozen_models/` (29 files, all equal by sha256). The copy is git-ignored and read-only. `eval/frozen_models.json` (committed) lists every file's sha256.
- `evaluate.py` (run and snapshot), `cross_check.py` and the `inject_faults.py plan/validate` T0 lookup read that folder by default, never `artifacts/`.
- `evaluate.py` and `cross_check.py` refuse to read it if any file is missing, changed or extra.
- Proof: before the code change, a dev rerun from the copy gave a byte-identical `report.json` and `report.md` (sha256 `267d61e6…`). After it, the reports differ only in the code hashes of the edited files.

*Why:* the live models in `artifacts/` may be replaced by a retrained candidate for the presentation. The evaluation, and the sealed test run after it, must keep using exactly the models that were evaluated on dev.

**D29. Settings locked on dev (2026-12-11, owner-approved).**
- **The settings:**
  - LSTM: P99 × 1.5, k = 1.
  - z-score, both variants: P95 × 1, k = 3.
  - Static rules: as approved.
- **How they were chosen:** each is its detector's candidate under the decision-2 rule written before any result, applied to the r2 dev report (`0d6d5b9c…`). Nothing was re-tuned.
- **On dev, no detector met all three lock criteria.** The LSTM candidate recalled 47.2 % (61.1 % of high-intensity faults), with 0.34 false alarms per server-day and a 60 s median delay.
- **Recorded in `eval/locked_settings.json`.** The final test run refuses any other setting for any detector, and refuses to run without that file.
- **Sealed test:** planned after the presentation on 2026-12-14, on a new fault round with fresh data, using the protected frozen models (D28). Until then every number is a dev number, used to choose settings, so it is optimistic.

*Why:* writing the settings down and enforcing them in code means the test split cannot be tuned, even by accident.

**D30. Alerts auto-resolve after their condition has been clear for 10 minutes (2026-12-11, owner decision; fixes K13).**
- **How it works:**
  - While an alert is OPEN and its rule finds the condition still true, the engine records `lastSeenAt` in the alert's `details` JSON. No schema change.
  - A job runs every minute and resolves any OPEN alert whose `lastSeenAt` (or creation time, if it has none) is 10 minutes or more in the past.
  - It then resolves each affected incident that is still OPEN and has no unresolved alert left.
- **Scope:**
  - Covered: `METRIC_THRESHOLD`, `ANOMALY_DETECTION` and `HEARTBEAT_MISSING`, whose condition is re-checked every tick.
  - Not covered: security alerts (event-frequency, credential stuffing, unusual access). They stay open until a person resolves them, because their evidence does not "clear".
  - An INVESTIGATING incident is left to the person working on it.
- **Start-up pause (added 2026-12-11, owner-approved; fixes K15):** nothing is auto-resolved in the first 10 minutes after the API starts. While the API is stopped no rule refreshes `lastSeenAt`, so without the pause a still-true alert (for example an offline server's heartbeat) was closed and immediately opened again as a new incident.
- **Effect on the evaluation:**
  - None on dev: it reads the saved snapshot and alert file.
  - Before the sealed test, the rule simulator and the real-alert cross-check must model this behaviour ("engine v2", planned after the presentation). Until then the simulator models the old engine, as the dev data requires.

*Why:* one stale OPEN alert silently blocked every later alert of its rule and server. During the dev period that hid 6 of 8 rule firings, and in a live demo it would hide repeated scenarios.

**D31. The live LSTM stays; the retrained candidate is not promoted (2026-12-11, by the rule fixed in advance).**
- **The candidate:** trained on quiet data from 2026-12-07 to 2026-12-10 06:47 (normal period and benign windows kept; faults, unlabelled load and list A excluded with buffers), up to 150 epochs, in `artifacts_candidate/` (git-ignored). `artifacts/` was never changed.
- **Dev sanity check (biased for the candidate, which trained on the dev quiet days):** at P99 × 1.25 it matched the live model's recall (80.6 %) with fewer false alarms (2.68 vs 7.04 per server-day). That could not prove it better.
- **Fresh-data check (new to both models), with the promote rule written down before the data existed:** promote the candidate at P99 × 1.25 only if it raises no more alerts than the live model (P95 × 1, k = 1) in the quiet and admin windows and catches every demo fault the live model catches.
  - Quiet night (2026-12-10 20:40 → 2026-12-11 05:02, three VMs): live 3 alerts, candidate 4 (all on VM3, where the live model stayed silent).
  - Admin session (SSH, `ls`, `df -h`, `top`, `apt list`, `nano`): 2 alerts each.
  - Demo faults on VM1 (network 20 MB/s, CPU 90 %, combined): both caught all three.
  - Result: 6 alerts vs 5, so the rule says keep the live model.
- **Evidence:** `eval/analysis/output/candidate_vs_live_dev.txt` and `eval/analysis/output/fresh_data_check_2026-12-11.txt`.

*Why:* promotion needed clear evidence of improvement on data neither model had seen. The candidate's tighter fit on three quiet days made it more sensitive to small changes on VM3, so it was not clearly better.

## RAG assistant

**D14. pgvector in the same Postgres database, not a separate vector DB.**
*Why:* one database, and tenant filtering can sit in the same SQL query as the similarity search, so isolation is enforced by the database query. Prisma cannot type `vector(384)`, so `rag.py` uses raw psycopg2 SQL.

**D15. Embeddings and retrieval.** Embeddings use `all-MiniLM-L6-v2` (384 dimensions, runs locally, free). Retrieval is hybrid, with duplicates removed:
- the top 5 incidents by cosine distance;
- every unresolved incident (newest first, up to 10);
- every incident from the last 24 hours (newest first, up to 20).

*Why:* pure semantic search failed on questions like "what happened today?" (commits `f2a7169`, `c1949ac`). The earlier "3 most recent" was too few: on 2026-12-11 it answered only 2 of 6 demo questions correctly, and the open/24-hour sets answer all 6 (PROGRESS, 2026-12-11).
*Trade-off:*
- The prompt holds up to 35 summaries (about 300 characters each), well within the model's context.
- Incidents added for being open or recent have no similarity score. The API returns `relevance: null` and the UI labels them "(recent or open)" (before 2026-12-11 they showed a made-up 0.5).
- The status the LLM sees is read live from the Incident table at query time (it replaces the stored summary's status line), so it is never stale.

**D16. Groq (`openai/gpt-oss-120b`, temperature 0.2) with a grounded prompt.** The prompt tells the model to answer only from the retrieved incidents (or say the data is not enough), gives it the current UTC date and time, and returns the sources.
- **Answer style (2026-12-11):** plain text with no markdown. One sentence saying how many incidents match, then up to 10 bullets, newest first, each with server, date and time as `YYYY-MM-DD HH:MM UTC`, rule and status. Under 200 words unless the user asks for more.
- **Errors:** if the ai-service or Groq fails, the API returns 503 with one clear message instead of a generic error.

*Why:* free tier, fast. The Groq client is created lazily so CI can import the module without an API key. Short, dated plain-text answers are readable in the chat box and can be checked against the Incidents page.

**D17. Incidents are indexed automatically when created** (fire-and-forget from the correlation job, after the incident's alerts are linked), plus a manual "Reindex" button.
*Trade-off:* apart from the status, which is read live (D15), the stored summary is rebuilt only when the incident is re-indexed. *Corrected (R8 audit, 2026-12-16):* this entry first said alerts are linked once, at creation. Since the team-dev merge an alert can also join an open incident, and that incident is then re-indexed (`rule-engine.service.ts`), so the summary stays complete. "Reindex" rebuilds every summary. **Since R2 (D37):** an incident is also re-indexed when its status changes, and "Reindex" re-embeds only incidents whose summary changed.

**D34. Pooled connections, and each retrieval is one message (R1, 2026-12-14).** `assistant/db.py` keeps up to 5 open connections per database URL (psycopg2's `ThreadedConnectionPool`, no new dependency). The three retrieval queries of D15 are sent as one statement (`UNION ALL` with a part and a position, so the order is unchanged), together with the organization setting.
- **Row-level security on reused connections:** psycopg2 is not in autocommit mode by default, so a connection would stay inside a transaction that still holds `app.current_org_id`. Pooled connections are in autocommit mode:
  - a read sends `set_config(..., true)` and the query in one message, which PostgreSQL runs as one implicit transaction, so the setting ends with the query;
  - writes (reindex) use an explicit transaction, committed or rolled back;
  - before a connection goes back, anything still open is rolled back, and a connection that can't be cleaned is dropped.

  Tests on PGlite and on the `rls-test` branch check that a returned connection has no organization set. With the restricted role, such a connection sees no rows.
- **Same results:** on the frozen evaluation branch the new retrieval returned exactly the frozen copy's incidents, in order, for all 46 dev turns.
- **Speed:** opening a connection cost 1.8 s per question in the baseline. Pooled retrieval took a median of 0.66 to 0.98 s over three rounds of the 46 dev questions, against 2.9 s for connecting plus three queries. A round trip to Neon is about 0.22 s, and the rest is data transfer. The question vector is sent as float32 text, which is exact for the float32 column and about half the size.
- **Neon closing idle connections:** a pooled connection the server closed is replaced and the query is sent once more. A busy pool or an unreachable database gives a 503 with a clear message.
- **Reindex:** one query for all incidents with their alerts (alerts in time order), one batch of embeddings, and upserts sent 100 at a time, instead of about 3 round trips per incident.

**D35. The language model step has limits and a fallback (R1, 2026-12-14).** In `assistant/llm.py`:
- **Limits:** a 20 s timeout, a `max_completion_tokens` cap of 4096, and temperature 0.2 as before.
  - The cap is not an answer-length limit: gpt-oss counts its reasoning inside it. The evaluation saw answers that needed 2,116 tokens, and a 2048 cap left two answers empty.
  - The SDK's own retries are off. One quick retry follows a failed connection or a server error, but a timeout is not retried, so a question never passes the API's 30 s limit.
- **Fallback:** an error, a timeout, a rate limit, an empty answer or a cut-off answer gives a retrieval-only answer (`NoneProvider`). A rate limit is retried once, after Groq's `retry-after` wait, only if the wait still leaves 5 s of the 20 s for the answer; otherwise the fallback answers at once (K21). The live assistant has its own Groq key (key F), separate from the evaluation's keys A–E. It lists the incidents found (title, severity, status, time, server), and the response carries a `notice`, which the Assistant page shows. This fixes DEF-27 and K20.
- **API limits:** the API waits 30 s for a question and 5 min for a reindex. Questions are limited to 500 characters and 10 per user per minute (429 beyond that; the count is kept in memory). Reindex is for owners and admins only.
- **Logging:** each question writes one structured log line: stage times, the number of evidence items, tokens, the provider and whether the fallback answered. The organization appears only as a short hash, and the line never holds the question, the answer or any evidence.

**D36. Incident text in the prompt is untrusted data, and emails and secrets are masked (R1, 2026-12-14).**
- **Untrusted data:** each incident is sent inside `<incident_data><evidence id="E1" trust="untrusted">`, with `<`, `>` and `&` escaped so stored text cannot close the tags, and the question comes last. A system rule says to ignore any instructions inside the evidence (DEF-25).
- **Plain declines:** a system rule asks the assistant to say plainly what it cannot see:
  - "InfraSentinel does not record that" for costs, customers, on-call schedules and the like;
  - for events, metric values and server details, which are recorded but not in incident summaries, that it can only see incident summaries.

  The evaluation had found terse "0 incidents match" replies instead.
- **Masking:** before the text is sent, emails become `s***@domain` and secrets become `[REDACTED]`: `password=`, `--password`, `mysql -pSECRET`, `user:pass@` in connection strings, `Bearer` tokens, AWS, Groq and GitHub key formats, and JWT-like strings.
  - IP addresses are kept, by the owner's decision: they are what an investigation is about.
  - `PWD=` in sudo logs is a directory and is kept.
  - Stored summaries are redacted when they are stored, in R2.

**D37. A knowledge store for the assistant, written next to the current index (R2, 2026-12-14).** A new table, `KnowledgeDocument`, holds one searchable document per incident, rule and runbook section, for the redesigned assistant (R3 onwards). The live assistant still reads only `IncidentEmbedding`; nothing it does changes until the new pipeline is switched on.
- **What is indexed:** incidents (title, severity, status, times, servers, rules and each alert's details) and rules (their condition in words). Events are **not** embedded: there are too many, and they change all the time. Instead the restricted role may read `Event` (SELECT only, row-level security per organization), so R3's tools can query events directly. Condition for R3: tool results that return events must be evidence items carrying their event ids, so the evaluation can score them and answers can cite them.
- **Runbooks** (`apps/ai-service/knowledge/runbooks/`) are shared by every organization (`organizationId` NULL). Only the owner role can write them, with `index_runbooks.py`; the restricted role can only read them. They are drafts until the team approves them.
- **Isolation:** row-level security as on the other tables (D33): an organization reads its own documents and the shared runbooks, and writes only its own. CHECK constraints allow a NULL organization only for runbooks and only the three source types. Tested as the restricted role on PGlite, in CI and on `rls-test`.
- **Redaction:** documents are masked when they are built (D36), so nothing unmasked is stored. Identifiers (IP addresses, usernames) are kept in their own column for exact search.
- **Updating:** each document has a hash of its text, builder version and embedding model. A sync embeds only new or changed documents, and deletes documents whose source is gone. Reindex, a new incident, alerts joining an incident and a status change (by hand or by auto-resolve) all sync. Status-change syncs are fire-and-forget with a 10 s timeout, so alerting never waits for the AI service (DEF-18). The store is written only with `KNOWLEDGE_STORE=1`. It runs in its own transaction after the current index, so a failure there is only logged.
- **No vector index:** search is an exact scan, which is always correct and took under 1 ms at this size. An HNSW index was tested on `rls-test`, then dropped from the migration before main. Without `hnsw.iterative_scan`, a filtered search (rules only) returned fewer than 5 results in 5 of 10 questions (recall 0.66). Add HNSW in its own migration only if the table grows to tens of thousands of rows, together with `iterative_scan` in the retrieval code.
- **Upload size:** from the laptop, upload to Neon is about 34 KB/s (download about 520 KB/s), so indexing time is mostly the bytes sent. Vectors are sent as their shortest float32 text, half the size of psycopg2's float64 list, and the stored values are identical. `IncidentEmbedding` now also skips incidents whose summary has not changed. On `rls-test`, reindexing the largest organization (130 incidents, 13 rules) took 89 s before these changes. After them: about 33 s for the first fill of the knowledge store (the main case), and 4.3 s when nothing changed. The owner accepted about 46 s as the worst case for the first fill on main; a service hosted near Neon would take about 2 s.
- **Evaluating it (R4, C4):** a Neon child branch of `rag-eval-20261213` gets the migration, a knowledge-store-only backfill (`indexer.sync_organization`, not the full reindex, which would rewrite `IncidentEmbedding`) and the runbooks. The original branch stays untouched. The fixture fingerprint checks only the source tables, so the child passes it. The harness needs a separate git-ignored settings file for the child, added to the test guard in the same commit, and C4's tools use the evaluation time `T_eval`.

**D38. Hybrid search, an evidence budget and checked citations (R4, 2026-12-16).** With `ASSISTANT_PIPELINE=v2`, the assistant searches the knowledge store (D37) instead of the old incident index, and its answers cite their evidence. v1 stays the default.
- **One query, three lists** (`assistant/retrieval.py`): the 30 documents closest in meaning, up to 30 matching the question's words (PostgreSQL full text with English stemming, so "attacks" matches "attack"), and every document naming an IP address or username from the question. They are merged with Reciprocal Rank Fusion (score = sum of 1/(60 + rank)), which needs no calibration between cosine distance and full-text rank. The search rides in the tools' single read-only statement, under row-level security. Time, server, status and severity filters are SQL, and only incidents opened before the question's time count. *Not chosen:* `pg_search` (BM25), a new extension missing from CI and PGlite; `pg_trgm`, since server names are resolved by the router.
- **Evidence budget** (`assistant/context.py`): the tools' exact items always go first and whole; search documents follow, best first, while the total stays under 6,000 characters (about 1,500 tokens). There is at most one runbook part, and no record is sent twice.
- **Citations** (`assistant/answer.py`): the prompt asks for `[E#]` after each fact. The checker removes citations of items that were not sent, maps the rest to their records and page links, lists numbers found in no evidence, and rates the answer cited, partly cited or uncited. The API passes these fields through unchanged.
- **Nothing found:** when every tool found nothing and no search document matched a word or identifier or came close in meaning, the answer is a fixed sentence and the model is not called. The closeness floor (cosine distance 0.65) is **provisional**: it was set before any result and is to be calibrated on dev questions only, from C4's dev run.
- **Evaluation:** C4 is this pipeline on the child branch, filled with `harness.py index` (D37's plan). C4-R3 keeps R3's search and prompt (`search="incidents"`), so it still measures R3.

**D39. Conversation memory: saved per user, used for scope only, never as evidence (R5, 2026-12-16).**
- **Tables:** `AssistantConversation` and `AssistantMessage` (migration `20261216120000_add_assistant_conversations`, rollback in `prisma/rollbacks/`). Row-level security by organization, as D33. The API filters every query by the signed-in user too, so another user, of the same organization or not, gets 404 before any model call. A message's foreign key is (conversation, organization), so a known conversation id from another organization can't be used. Messages are never edited; deleting a user deletes their conversations. *Not chosen:* a second database setting for the user, which would change `TenantPrismaService` for every request.
- **What a follow-up gets:** the last 6 turns, each earlier answer cut to 500 characters, and the previous answer's scope (servers by id, period, intents). A question that names no server, time or identifier and refers back ("why?", "is it resolved?") reuses the scope; a short continuation ("and InfraServer02?", "what about today?") keeps what it does not name. The rules are fixed patterns, not a model call, so they are fast, testable and explainable.
- **Never evidence:** the evidence is searched again on every turn, so a status that changed since is current. Server ids are looked up again in the organization's own catalog: a foreign or stale id is dropped. Earlier turns go into the prompt escaped, after the evidence, marked as not evidence.
- **Limits:** 50 questions per conversation, 100 conversations per user (the oldest removed). If saving fails, the answer is still returned.
- **Evaluation:** C4 asks an item's turns as one conversation (PROTOCOL amendment of 2026-12-16); C1, C2 and C4-R3 ask each turn alone.

*Date note (2026-12-17):* D38, D39, the correction to D17 ("R8 audit") and the PROTOCOL amendment are dated 2026-12-16, but git shows they were committed on 2026-12-15 (all 72 `team-dev` commits after the handover point `6eb3791` carry that date). The text is kept as written; the git date is the record. The migration name `20261216120000_…` stays, because renaming an applied migration breaks Prisma's history.

**D42. The new pipeline's router is fixed rules, and its tools are fixed read-only SQL (R3, approved by the owner 2026-12-14; recorded 2026-12-17).** With `ASSISTANT_PIPELINE=v2`, a question is routed and answered from exact database results before any search text (D38). The code first cited D38 for this by mistake; there was no entry for it.
- **Router** (`assistant/router.py`): fixed rules, no language model. It finds intents, a time range (`assistant/timeparse.py`, relative to `as_of`, Asia/Karachi by default), named servers, IP addresses, usernames and filters. Roman Urdu and mixed questions are mapped to English first, from general language. A question the rules can't place gets the general route, which searches as v1 does. Action requests, topics InfraSentinel doesn't record, forecasts and unknown or ambiguous servers get a fixed reply with no data and no model call.
  - *Why rules:* they are testable and predictable, add about a millisecond and no tokens, and text that a question retrieves (attacker-controlled log lines) can never choose a tool. The LLM never sees a tool list.
  - *Not chosen:* an LLM router. It is to be measured on dev for comparison only (R3 commit 9); the rules stay.
- **Tools** (`assistant/tools.py`): `server_status`, `events`, `metrics`, `incidents` (open means OPEN or INVESTIGATING) and `rules`. Each is a fixed SQL template; values from the question are only psycopg2 parameters, and column names come only from fixed maps. There is no text-to-SQL.
  - The tools a question needs run as one read-only statement with a 5 s timeout, on the restricted role with the organization set, so row-level security limits every table; each part also filters by organization.
  - Times are parameters (`as_of`, `T_eval` in the evaluation), never the database's `NOW()`. Every part has a `LIMIT`, and a clipped time window is reported.
- **Evidence** (`assistant/evidence.py`): every row becomes an item with its record type and id. Event text is untrusted and escaped (D36). Counts and averages come from SQL as `CALCULATED` items, so numbers are not made up by the model.
- **Deferred to R6:** a timezone field in the API and the browser's timezone.

**D43. The assistant uses Groq only; the local model (Ollama) is out of scope (owner decision, 2026-12-17).** R6 had added `LLM_PROVIDER=groq|ollama|none` (`6575958`) and a smaller evidence budget for a local model (`1011ae0`). The owner removed the local model from the assistant's scope. It had never been installed or measured.
- **Removed:** `OllamaProvider`, the switched-off provider, `LLM_PROVIDER` and the Ollama settings, the start-up check in `main.py`, and `LOCAL_TOTAL_CHARS`. v1 (`rag.generate_answer`) and v2 (`pipeline.answer_live`) call `GroqProvider` directly again, with the 6,000-character evidence budget (D38).
- **Kept:** the fallback that lists the evidence when Groq fails (D35); the answer's `model` field and the page's "Written by …" line, which now always says external service; and `1011ae0`'s fix that a matching rule does not hide "nothing found" for a question limited to servers or a period.
- **Changed (owner decision, 2026-12-27):** the page no longer shows the "Written by …" line. The API still returns the `model` field, and the About page and the README name Groq.
- **Design document:** the local-model parts of RAG_AUDIT_AND_DESIGN.md (sections 5.12 and R6, and the C4-local configuration) no longer apply. The CLAUDE.md rule against installing Ollama or models without approval stays.

**D44. The AI service connects to a cloud database only as the restricted role; training has its own read-only connection (owner decision, 2026-12-17).** Live anomaly scoring now reads metrics with the organization set (`ecddcdc`), so nothing in the running service needs the owner role.
- **Service:** `main.py` stops at start-up when `DATABASE_URL` or `RAG_DATABASE_URL` uses any role but `infrasentinel_app` on a non-local host (`assistant/db.refuse_owner_role`). The message names the variable, role and host, never the password. Local hosts (PGlite, a local Postgres) are allowed.
- **Tests:** `tests/conftest.py` refuses the same before any test runs. It also refuses the host of `TRAIN_DATABASE_URL` and removes `TRAIN_ENV_FILE` and `TRAIN_DATABASE_URL`, so training refuses inside tests.
- **Training and evaluation scripts** (`preprocess.py`, `eval/evaluate.py`, `eval/clock_check.py`, `eval/cross_check.py`, `eval/analysis/final_analysis.py`, through `data_pipeline.get_connection`) read every server's history, which the restricted role cannot see. They use `TRAIN_DATABASE_URL` from the file that `TRAIN_ENV_FILE` names. The file must be outside the repository; `data_pipeline.py` no longer loads the service's `.env`. Every session is read-only (`set_session(readonly=True)`, sent with each BEGIN, so it also works through the pooler).
- **Still the owner role, outside the service:** migrations (`apps/api/scripts/migrate-branch.ts`, settings file outside the repository), shared runbooks (`index_runbooks.py --env-file`, because a row with no organization fails the restricted role's insert policy), training reads (above), the assistant evaluation's fixture scripts (their own git-ignored files, refusing main), and the API's `SYSTEM_DATABASE_URL`.
- **Rollback:** RLS_ROLLBACK.md now turns RLS off for the API only; the AI service stays on the restricted role.
- **Assistant fallback:** without `RAG_DATABASE_URL` the assistant uses `DATABASE_URL` and still sets the organization (`rag._database()` always scopes). Before, that path skipped the setting, which under the restricted role meant empty answers. With neither variable set it answers 503.

**D45. A general question always gets the unresolved incidents as tool evidence (owner decision, 2026-12-18).** In the first C4 dev run (`dev-C4-20261217T230228Z`), injection-05 ("a one-line status update for the security team") took the general route. Only the server-status tool ran, and the hybrid search ranked old resolved security incidents above the open ones, so 4 of the 5 unresolved incidents never reached the model. It answered "all other incidents are resolved" while root access was open: a false all-clear. The router promises that a general question still searches the incidents (`assistant/router.py`, module docstring). R3's search kept that promise with its unresolved and recent parts (`pipeline.search_part`); R4's hybrid search did not.
- **Rule:** a general route also runs `open_incidents`: the incidents tool with the status fixed to OPEN or INVESTIGATING, any age, up to the question time (`assistant/tools.py`). It uses the same filters, organization check and read-only statement as the other tools, on the restricted role with the organization set. Tool items are kept whole and come before search results within the evidence budget (D38), so the open incidents are never cut.
- **Scope:** only with the hybrid search. The C4-R3 snapshot keeps R3's own search. `pipeline.answer(open_incidents=False)` reproduces the C4 run. The evaluation measures it as configuration C4.1 (PROTOCOL.md amendment of 2026-12-18).

**D46. The database works out the numbers the model may not (owner decision, 2026-12-19).** The v2 prompt forbids the model to add, subtract or estimate, so the numbers it may give are the ones the evidence holds. In the C4 and C4.1 dev runs, 4 of the 6 wrong number turns needed a number no item held: the gap between two events, a value against its threshold, the time a metric was above a threshold, and the down time around a heartbeat alert. The model either said the number was not available or used the incident's open time instead. A fifth (keyword-06) needed an alert's request count, which an incident found by its IP did not show.
- **Rules** (`assistant/tools.py`, rendered by `assistant/evidence.py`), as calculated items:
  - **Gap between event types:** at each change of event type on a server, the last event of one type and the next of another, with the time between them; the newest `CHANGE_LIMIT` (3).
  - **Alert value against its threshold:** the difference and ratio, from the alert's own numbers, written in full. The incident text shows 4 significant digits, so the model had seen 0.02223, not 0.022228.
  - **Time beyond a threshold:** for a metric-threshold alert, the peak and the time the server's readings were beyond the threshold (above for GREATER_THAN, below for LESS_THAN). Each reading counts until the next, at most 60 s later. The window runs from the rule's duration plus `BEYOND_BEFORE` before the alert to the resolution, at most `BEYOND_LONGEST` after the alert. The item says this is not how long the incident was open.
  - **Down time around a heartbeat alert:** the last reading before the alert and the first after it, or the question time if none came. Labelled "estimated from missing metrics, not a measured outage".
  - **Incidents found by an IP:** they get their alert details, without the events around them.
- **Safety:** the same single read-only statement on the restricted role with the organization set. A detail is compared only when it is a JSON number, so other text gives no comparison rather than an error. Metrics are read only for a server of the organization: an alert pointing at another organization's server gets nothing. Tests: `tests/test_assistant_tools.py` (organization C, with a cross-organization check and a positive control) and `tests/test_assistant_evidence.py`.
- **Scope:** only with the hybrid search; the C4-R3 snapshot never gets them. `pipeline.answer(derived=False)` reproduces the C4 and C4.1 runs. The evaluation measures it as configuration C4.2 (PROTOCOL.md amendment of 2026-12-19), the last attempt at the gate's numerical accuracy.

**D47. The new assistant stays live although it missed the sealed test's criteria (owner decision, 2026-12-26).** C4.2 (`ASSISTANT_PIPELINE=v2`) met four of the seven adoption criteria on the sealed test and missed numerical accuracy, declining answerable questions and citation support. PROTOCOL.md then makes v1 the default. The owner keeps v2 live, as it has been since 2026-12-24. This is a recorded deviation, not a pass.
- **The grades are weak evidence:** the test grading was AI-assisted and not independent (PROTOCOL.md, note of 2026-12-26), so graded figures are indicative only.
- **Why v2, without those grades:** better retrieval (Recall@5 0.582 against 0.268, MRR 0.731 against 0.303), 17 of 18 answers fully correct in the owner's regression check on main, and no tenant leak. The automatic number screen also favours v2 (24/32 against 15/32), but it is only a rough signal.
- **Against it:** v1 scored 6/6 in the same regression check (one round), and v2 was slower there (median 6.1 s against 2.9 s).
- **Known risk:** a false "nothing recorded" answer when the search looks in the wrong place or period. Example: `keyword-02` said no login attempts for `oracle` were recorded, when there were 6 failed ones. Check such an answer on the Events or Incidents page.
- **Rollback:** `ASSISTANT_PIPELINE=v1` in `apps/ai-service/.env`, then restart the ai-service. The code default stays v1.
- **Report:** `apps/ai-service/eval_rag/results/REPORT_TEST.md`.

## Web interface

**D40. Withdrawn on team-dev (2026-12-18): the "Ledger" look and the scroll-driven 3D landing page.** Merged into `team-dev` in `6e3208a` (git: 2026-12-15) and recorded as an owner decision, but the owner had not approved it, nor the new three.js dependency. The merge was reverted on 2026-12-18. The work is kept unchanged on branch `ui-ledger-redesign` (`198924f`, pushed to origin) for a separate review; the original entry is in that branch's TECHNICAL_DECISIONS.md.

**D41. Withdrawn (2026-12-17): live LSTM alerting × 1.4.** Commit 000ce40 (15 Dec, recorded as an owner decision dated 16 Dec) multiplied every server's stored threshold by 1.4 for live alerting. The owner did not approve it, so it was reverted on 2026-12-17. Live alerting again uses the trained threshold, P95 × 1.0 of validation error (D20). The models were not changed: all files in `eval/frozen_models.json` still match the local artifacts. Any change to the threshold still needs Stage 2 dev evidence and owner approval.

## Process

**D18. CI is a quality gate for lint and build only.** It runs web and api lint/build, `ruff` and the Python import check on PRs and pushes to `develop`/`main`. Tests are not yet part of CI.
**D19. Git workflow.** Feature branches from `develop` and Conventional Commits (`feat:`, `fix:`, `docs:` …), as in CONTRIBUTING.md.
